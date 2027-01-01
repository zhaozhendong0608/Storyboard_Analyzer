"""全站通用后台任务状态管理与持久化中心。

职责边界：
- 提供线程安全的任务状态表、取消事件（`threading.Event`）与原子落盘 `tasks.json`；
- 服务重启加载时自动将未完成任务标记为 `interrupted`，支持前端一键重试；
- 提供可选有界线程池提交接口，避免多视频/渲染任务并发打爆本机内存；
- 严禁依赖 `web/` 或具体业务模块。
"""

from __future__ import annotations

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("framemind.core.tasks")


def _now_iso() -> str:
    """返回本地 ISO 时间戳（精确到秒）。"""
    return datetime.now().isoformat(timespec="seconds")


class TaskManager:
    """线程安全的后台任务状态机与磁盘持久化管理器。"""

    def __init__(
        self,
        tasks_file_provider: Callable[[], Path],
        *,
        max_persisted: int = 50,
        max_workers: int = 3,
    ) -> None:
        self._tasks_file_provider = tasks_file_provider
        self.max_persisted = max_persisted
        self.tasks: dict[str, dict[str, Any]] = {}
        self.cancel_events: dict[str, threading.Event] = {}
        self.lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=max(1, max_workers), thread_name_prefix="fm-task")

    def tasks_file(self) -> Path:
        """获取当前任务持久化文件路径。"""
        return self._tasks_file_provider()

    def save_locked(self) -> None:
        """原子持久化任务表到磁盘（调用方须已持有 `self.lock`）。"""
        try:
            tf = self.tasks_file()
            tf.parent.mkdir(parents=True, exist_ok=True)
            items = sorted(
                self.tasks.items(),
                key=lambda kv: str(kv[1].get("updated_at") or kv[1].get("created_at") or ""),
                reverse=True,
            )[: self.max_persisted]
            trimmed = dict(items)
            tmp = tf.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(trimmed, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(tf)
        except OSError as exc:
            logger.warning("写入任务持久化文件失败：%s", exc)

    def load_persisted(self) -> None:
        """启动时加载磁盘任务，并将上次运行中未结束的任务标记为中断。"""
        tf = self.tasks_file()
        if not tf.is_file():
            return
        try:
            raw = json.loads(tf.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
        except Exception as exc:
            logger.warning("读取任务持久化文件失败：%s", exc)
            return
        changed = False
        with self.lock:
            self.tasks.clear()
            for tid, data in raw.items():
                if not isinstance(data, dict):
                    continue
                if data.get("status") in ("queued", "running"):
                    data["status"] = "interrupted"
                    data["message"] = "服务重启导致任务中断，可点击重试"
                    data["updated_at"] = _now_iso()
                    changed = True
                self.tasks[str(tid)] = data
            if changed:
                self.save_locked()

    def create_task(self, task_id: str, message: str, params: dict[str, Any]) -> dict[str, Any]:
        """创建新任务并立即落盘。"""
        now = _now_iso()
        record: dict[str, Any] = {
            "task_id": task_id,
            "status": "queued",
            "step": 0,
            "message": message,
            "created_at": now,
            "updated_at": now,
            "params": params,
        }
        with self.lock:
            self.tasks[task_id] = record
            self.cancel_events[task_id] = threading.Event()
            self.save_locked()
        return dict(record)

    def is_cancelled(self, task_id: str) -> bool:
        """判断指定任务是否已被请求取消。"""
        ev = self.cancel_events.get(task_id)
        if ev is not None and ev.is_set():
            return True
        with self.lock:
            t = self.tasks.get(task_id)
            return bool(t and t.get("status") == "cancelled")

    def update_task(self, task_id: str, **kwargs: Any) -> None:
        """线程安全更新任务字段并落盘。"""
        with self.lock:
            if task_id in self.tasks:
                self.tasks[task_id].update(kwargs)
                self.tasks[task_id]["updated_at"] = _now_iso()
                self.save_locked()

    def submit(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """通过有界线程池提交后台任务，防止并发失控。"""
        self._executor.submit(fn, *args, **kwargs)
