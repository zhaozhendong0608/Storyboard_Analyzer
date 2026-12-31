"""代码视频项目本地持久化存储管理模块（基础 CRUD）。

在 output/_code_videos/<project_id>/ 下统一管理项目元信息 project.json
以及 brief.md、script.json、index.html、score.js、sound.js 等核心工程文件。
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .env_check import PROJECT_ROOT
from .schemas import BaseImageAsset, CodeVideoProject, ProjectSnapshot, ProjectSourceType


DEFAULT_STORAGE_ROOT = PROJECT_ROOT / "output" / "_code_videos"
_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
# 允许直接读写的核心文本工程文件白名单
EDITABLE_PROJECT_FILES = frozenset({
    "brief.md",
    "storyboard.md",
    "script.json",
    "index.html",
    "score.js",
    "sound.js",
    "characters.js",
})


def _now_iso() -> str:
    """返回当前 UTC ISO 时间字符串。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slugify_project_id(title: str) -> str:
    """根据项目标题生成安全可读的唯一项目 ID。"""
    ascii_part = re.sub(r"[^a-zA-Z0-9]+", "_", title.strip()).strip("_").lower()[:24]
    prefix = ascii_part or "cv"
    suffix = uuid.uuid4().hex[:8]
    return f"{prefix}_{suffix}"


class CodeVideoStore:
    """代码视频项目本地文件系统仓库。"""

    def __init__(self, root_dir: Path | None = None) -> None:
        self.root_dir = (root_dir or DEFAULT_STORAGE_ROOT).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _validate_project_id(self, project_id: str) -> str:
        """校验 project_id 合法性，防止路径穿越。"""
        pid = project_id.strip()
        if not _SAFE_ID_RE.match(pid):
            raise ValueError(f"非法的项目 ID：{project_id!r}")
        return pid

    def project_dir(self, project_id: str) -> Path:
        """获取指定项目的根目录路径。"""
        pid = self._validate_project_id(project_id)
        path = (self.root_dir / pid).resolve()
        if path.parent != self.root_dir:
            raise ValueError(f"项目路径越界：{project_id!r}")
        return path

    def exists(self, project_id: str) -> bool:
        """判断项目是否存在。"""
        try:
            pdir = self.project_dir(project_id)
        except ValueError:
            return False
        return (pdir / "project.json").is_file()

    def create_project(
        self,
        *,
        title: str,
        style_id: str = "whiteboard",
        workflow_mode: str = "explainer",
        lang: str = "zh-CN",
        source_type: ProjectSourceType = "blank",
        voice: str = "zh-CN-XiaoxiaoNeural",
        bgm: str | bool = "bright",
        project_id: str | None = None,
    ) -> CodeVideoProject:
        """创建新项目目录并写入初始 project.json。"""
        clean_title = title.strip() or "未命名代码视频"
        pid = self._validate_project_id(project_id) if project_id else _slugify_project_id(clean_title)
        pdir = self.project_dir(pid)
        if (pdir / "project.json").exists():
            raise ValueError(f"项目已存在：{pid}")

        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "assets" / "src").mkdir(parents=True, exist_ok=True)

        now = _now_iso()
        clean_wf = "promo" if str(workflow_mode).strip().lower() == "promo" else "explainer"
        project = CodeVideoProject(
            project_id=pid,
            title=clean_title,
            style_id=style_id.strip() or "whiteboard",
            workflow_mode=clean_wf,
            lang=lang.strip() or "zh-CN",
            source_type=source_type,
            voice=voice.strip() or "zh-CN-XiaoxiaoNeural",
            bgm=bgm,
            duration_sec=0.0,
            created_at=now,
            updated_at=now,
        )
        self._write_meta(project)
        return project

    def _write_meta(self, project: CodeVideoProject) -> None:
        """将项目元信息原子写入 project.json。"""
        pdir = self.project_dir(project.project_id)
        meta_path = pdir / "project.json"
        meta_path.write_text(
            json.dumps(project.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_project(self, project_id: str) -> CodeVideoProject:
        """读取单个项目元信息，不存在时抛出 FileNotFoundError。"""
        pdir = self.project_dir(project_id)
        meta_path = pdir / "project.json"
        if not meta_path.is_file():
            raise FileNotFoundError(f"找不到代码视频项目：{project_id}")
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
        return CodeVideoProject.model_validate(raw)

    def list_projects(self) -> list[CodeVideoProject]:
        """列出全部项目，按最近更新时间倒序排列。"""
        projects: list[CodeVideoProject] = []
        if not self.root_dir.exists():
            return projects
        for entry in self.root_dir.iterdir():
            meta_path = entry / "project.json"
            if not entry.is_dir() or not meta_path.is_file():
                continue
            try:
                raw = json.loads(meta_path.read_text(encoding="utf-8"))
                projects.append(CodeVideoProject.model_validate(raw))
            except Exception:
                continue
        projects.sort(key=lambda p: p.updated_at or p.created_at, reverse=True)
        return projects

    def update_project(self, project_id: str, **updates: Any) -> CodeVideoProject:
        """更新项目元信息字段并刷新 updated_at。"""
        project = self.get_project(project_id)
        data = project.model_dump()
        allowed = {"title", "style_id", "lang", "source_type", "voice", "bgm", "duration_sec"}
        for key, value in updates.items():
            if key in allowed and value is not None:
                data[key] = value
        data["updated_at"] = _now_iso()
        updated = CodeVideoProject.model_validate(data)
        self._write_meta(updated)
        return updated

    def delete_project(self, project_id: str) -> bool:
        """彻底删除项目目录，返回是否执行了删除。"""
        pdir = self.project_dir(project_id)
        if not pdir.exists():
            return False
        shutil.rmtree(pdir)
        return True

    def read_project_file(self, project_id: str, filename: str) -> str:
        """读取项目内的核心文本工程文件（如 brief.md / script.json / index.html）。"""
        if filename not in EDITABLE_PROJECT_FILES:
            raise ValueError(f"不支持读取的工程文件：{filename}")
        fpath = self.project_dir(project_id) / filename
        if not fpath.is_file():
            return ""
        return fpath.read_text(encoding="utf-8")

    def write_project_file(self, project_id: str, filename: str, content: str) -> Path:
        """写入项目内的核心文本工程文件并更新项目时间戳。"""
        if filename not in EDITABLE_PROJECT_FILES:
            raise ValueError(f"不支持写入的工程文件：{filename}")
        pdir = self.project_dir(project_id)
        if not (pdir / "project.json").is_file():
            raise FileNotFoundError(f"找不到代码视频项目：{project_id}")
        fpath = pdir / filename
        fpath.write_text(content, encoding="utf-8")
        self.update_project(project_id)
        return fpath

    # ------------------------------------------------------------------
    # 版本快照与一键回滚
    # ------------------------------------------------------------------

    def _snapshots_dir(self, project_id: str) -> Path:
        """返回项目的 snapshots 目录路径。"""
        return self.project_dir(project_id) / "snapshots"

    def create_snapshot(self, project_id: str, note: str = "") -> ProjectSnapshot:
        """备份当前核心工程文件到 snapshots/<snapshot_id>/，用于 AI 修复前保护。"""
        pdir = self.project_dir(project_id)
        if not (pdir / "project.json").is_file():
            raise FileNotFoundError(f"找不到代码视频项目：{project_id}")

        sroot = self._snapshots_dir(project_id)
        sroot.mkdir(parents=True, exist_ok=True)
        existing_count = sum(1 for d in sroot.iterdir() if d.is_dir())
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        snap_id = f"v{existing_count + 1:03d}_{ts}_{uuid.uuid4().hex[:4]}"
        snap_dir = sroot / snap_id
        snap_dir.mkdir(parents=True, exist_ok=True)

        copied_files: list[str] = []
        for fname in sorted(EDITABLE_PROJECT_FILES):
            src = pdir / fname
            if src.is_file():
                shutil.copy2(src, snap_dir / fname)
                copied_files.append(fname)

        snapshot = ProjectSnapshot(
            snapshot_id=snap_id,
            note=note.strip() or "自动版本快照",
            created_at=_now_iso(),
            files=copied_files,
        )
        (snap_dir / "meta.json").write_text(
            json.dumps(snapshot.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return snapshot

    def list_snapshots(self, project_id: str) -> list[ProjectSnapshot]:
        """列出指定项目的全部历史版本快照（按创建时间倒序）。"""
        sroot = self._snapshots_dir(project_id)
        if not sroot.exists():
            return []
        items: list[ProjectSnapshot] = []
        for entry in sroot.iterdir():
            meta_file = entry / "meta.json"
            if not entry.is_dir() or not meta_file.is_file():
                continue
            try:
                raw = json.loads(meta_file.read_text(encoding="utf-8"))
                items.append(ProjectSnapshot.model_validate(raw))
            except Exception:
                continue
        items.sort(key=lambda s: (s.created_at, s.snapshot_id), reverse=True)
        return items

    def restore_snapshot(self, project_id: str, snapshot_id: str) -> ProjectSnapshot:
        """将项目核心工程文件无损回滚到指定历史快照。"""
        pdir = self.project_dir(project_id)
        if not (pdir / "project.json").is_file():
            raise FileNotFoundError(f"找不到代码视频项目：{project_id}")
        sid = self._validate_project_id(snapshot_id)
        snap_dir = (self._snapshots_dir(project_id) / sid).resolve()
        meta_file = snap_dir / "meta.json"
        if not meta_file.is_file():
            raise FileNotFoundError(f"找不到版本快照：{snapshot_id}")

        snapshot = ProjectSnapshot.model_validate(
            json.loads(meta_file.read_text(encoding="utf-8"))
        )
        for fname in snapshot.files:
            if fname not in EDITABLE_PROJECT_FILES:
                continue
            src = snap_dir / fname
            if src.is_file():
                shutil.copy2(src, pdir / fname)

        self.update_project(project_id)
        return snapshot

    # ------------------------------------------------------------------
    # 基础图片资产管理与“图-镜绑定”
    # ------------------------------------------------------------------

    def _assets_meta_path(self, project_id: str) -> Path:
        """返回项目基础图片元数据文件路径。"""
        return self.project_dir(project_id) / "assets_meta.json"

    def _write_assets_meta(self, project_id: str, assets: list[BaseImageAsset]) -> None:
        """持久化基础图片元数据列表。"""
        meta_path = self._assets_meta_path(project_id)
        meta_path.write_text(
            json.dumps([a.model_dump() for a in assets], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def list_assets(self, project_id: str) -> list[BaseImageAsset]:
        """列出项目已导入的全部基础图片资产。"""
        meta_path = self._assets_meta_path(project_id)
        if not meta_path.is_file():
            return []
        try:
            raw = json.loads(meta_path.read_text(encoding="utf-8"))
            return [BaseImageAsset.model_validate(item) for item in raw]
        except Exception:
            return []

    def add_asset(
        self,
        project_id: str,
        *,
        filename: str,
        raw_bytes: bytes,
        caption: str = "",
        bound_shot_ids: list[str] | None = None,
    ) -> BaseImageAsset:
        """保存用户上传的基础图片到 assets/src/ 并写入 assets_meta.json。"""
        pdir = self.project_dir(project_id)
        if not (pdir / "project.json").is_file():
            raise FileNotFoundError(f"找不到代码视频项目：{project_id}")

        orig = Path(filename).name
        stem = re.sub(r"[^a-zA-Z0-9_\-\u4e00-\u9fff]+", "_", Path(orig).stem).strip("_") or "image"
        suffix = Path(orig).suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            raise ValueError(f"不支持的图片格式：{suffix or '未知'}（仅支持 png/jpg/jpeg/webp/gif）")

        src_dir = pdir / "assets" / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        safe_name = f"{stem}_{uuid.uuid4().hex[:6]}{suffix}"
        target = src_dir / safe_name
        target.write_bytes(raw_bytes)

        width, height = 0, 0
        try:
            from PIL import Image
            with Image.open(target) as im:
                width, height = im.size
        except Exception:
            pass

        asset = BaseImageAsset(
            asset_id=f"img_{uuid.uuid4().hex[:8]}",
            filename=safe_name,
            rel_path=f"assets/src/{safe_name}",
            caption=caption.strip(),
            bound_shot_ids=[s.strip() for s in (bound_shot_ids or []) if s.strip()],
            width=width,
            height=height,
            created_at=_now_iso(),
        )
        assets = self.list_assets(project_id)
        assets.insert(0, asset)
        self._write_assets_meta(project_id, assets)
        self.update_project(project_id)
        return asset

    def update_asset(
        self,
        project_id: str,
        asset_id: str,
        *,
        caption: str | None = None,
        bound_shot_ids: list[str] | None = None,
    ) -> BaseImageAsset:
        """更新基础图片的说明文字或绑定的镜头 ID 列表。"""
        assets = self.list_assets(project_id)
        updated_item: BaseImageAsset | None = None
        for idx, item in enumerate(assets):
            if item.asset_id == asset_id:
                data = item.model_dump()
                if caption is not None:
                    data["caption"] = caption.strip()
                if bound_shot_ids is not None:
                    data["bound_shot_ids"] = [s.strip() for s in bound_shot_ids if s.strip()]
                updated_item = BaseImageAsset.model_validate(data)
                assets[idx] = updated_item
                break
        if updated_item is None:
            raise FileNotFoundError(f"找不到基础图片资产：{asset_id}")
        self._write_assets_meta(project_id, assets)
        self.update_project(project_id)
        return updated_item

    def delete_asset(self, project_id: str, asset_id: str) -> bool:
        """删除指定基础图片文件及其元数据记录。"""
        pdir = self.project_dir(project_id)
        assets = self.list_assets(project_id)
        kept: list[BaseImageAsset] = []
        removed: BaseImageAsset | None = None
        for item in assets:
            if item.asset_id == asset_id:
                removed = item
            else:
                kept.append(item)
        if removed is None:
            return False
        fpath = (pdir / removed.rel_path).resolve()
        if fpath.is_file():
            fpath.unlink(missing_ok=True)
        self._write_assets_meta(project_id, kept)
        self.update_project(project_id)
        return True
