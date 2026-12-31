"""基于 // @shot 锚点的代码片段解析与安全替换器（Patcher）。

用于按时间片段或 shot_id 精准抽取、替换 index.html 中的局部镜头代码块，
保证前后其他镜头字节级完全不受影响。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from .ai_coder import build_segment_patch_prompt, format_shot_anchor_block
from .runner import load_timeline, run_check, run_tts
from .schemas import LintIssue, SegmentPatchRequest
from .store import CodeVideoStore


_ANCHOR_BLOCK_RE = re.compile(
    r"(?P<indent>[ \t]*)//\s*@shot:start\s+id=(?P<id>[a-zA-Z0-9_-]+)[ \t]*\n"
    r"(?P<body>[\s\S]*?)"
    r"[ \t]*//\s*@shot:end\s+id=(?P=id)[ \t]*",
    re.MULTILINE,
)


def list_shot_anchors(html_text: str) -> list[str]:
    """扫描 index.html 中所有成对出现的 @shot 锚点 ID（按出现顺序去重）。"""
    seen: set[str] = set()
    result: list[str] = []
    for m in _ANCHOR_BLOCK_RE.finditer(html_text or ""):
        sid = m.group("id")
        if sid not in seen:
            seen.add(sid)
            result.append(sid)
    return result


def extract_shot_block(html_text: str, shot_id: str) -> str:
    """提取指定 shot_id 的完整锚点代码块，找不到时抛出 KeyError。"""
    target = shot_id.strip()
    for m in _ANCHOR_BLOCK_RE.finditer(html_text or ""):
        if m.group("id") == target:
            return m.group(0)
    raise KeyError(f"在 index.html 中未找到镜头锚点：{target}")


def resolve_shot_ids_by_time(
    timeline_data: dict[str, Any],
    start_sec: float,
    end_sec: float | None = None,
) -> list[str]:
    """根据时间点或时间区间 [start_sec, end_sec] 反查覆盖的镜头 ID 列表。"""
    lines = timeline_data.get("lines") or []
    t_start = max(0.0, float(start_sec))
    t_end = t_start if end_sec is None else max(t_start, float(end_sec))

    matched: list[str] = []
    for item in lines:
        ls = float(item.get("start", 0.0))
        le = float(item.get("end", 0.0))
        # 区间有交集即视为命中
        if le >= t_start and ls <= t_end:
            sid = str(item.get("id", "")).strip()
            if sid and sid not in matched:
                matched.append(sid)
    return matched


def _strip_code_fence_and_anchors(raw_code: str, shot_id: str) -> str:
    """清理 AI 可能附带的 ```js 围栏或重复锚点注释，提取纯净代码体。"""
    text = (raw_code or "").strip()
    fence = re.search(r"```(?:js|javascript|html)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()

    # 若 AI 返回的内容已自带 @shot 锚点，剥离外层锚点防止重复嵌套
    inner = _ANCHOR_BLOCK_RE.search(text)
    if inner and inner.group("id") == shot_id:
        return inner.group("body").strip("\n")
    return text.strip("\n")


def _check_basic_brackets(code_body: str) -> None:
    """对局部 JS 代码块做轻量括号平衡检查，拦截明显的截断代码。"""
    pairs = {"(": ")", "[": "]", "{": "}"}
    closing = {")", "]", "}"}
    stack: list[str] = []
    in_str: str | None = None
    escaped = False

    for ch in code_body:
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
        elif ch in pairs:
            stack.append(pairs[ch])
        elif ch in closing:
            if not stack or stack[-1] != ch:
                raise ValueError(f"局部代码存在不匹配的闭合符号 '{ch}'，已拒绝替换以保护整片代码")
            stack.pop()

    if stack:
        raise ValueError(f"局部代码存在未闭合符号（缺少 {''.join(reversed(stack))}），已拒绝替换")


def replace_shot_block(html_text: str, shot_id: str, new_code_body: str) -> str:
    """无损替换 index.html 中指定 shot_id 的锚点代码块，前后其他镜头字节级不变。"""
    target = shot_id.strip()
    clean_body = _strip_code_fence_and_anchors(new_code_body, target)
    _check_basic_brackets(clean_body)

    replaced = False

    def _repl(match: re.Match[str]) -> str:
        nonlocal replaced
        if match.group("id") != target:
            return match.group(0)
        replaced = True
        indent = match.group("indent") or ""
        wrapped = format_shot_anchor_block(target, clean_body)
        if not indent:
            return wrapped
        return "\n".join(f"{indent}{line}" if line.strip() else "" for line in wrapped.splitlines())

    new_html = _ANCHOR_BLOCK_RE.sub(_repl, html_text)
    if not replaced:
        raise KeyError(f"替换失败：在 index.html 中未找到镜头锚点 {target}")
    return new_html


def update_script_line_text(
    project_dir: Path,
    shot_id: str,
    new_dialogue: str,
    *,
    rerun_tts: bool = True,
) -> tuple[bool, dict[str, Any]]:
    """更新 script.json 中指定镜头的台词，同步补充 brief.md 溯源并可选增量重跑 TTS。

    返回 (是否发生变更, 最新 timeline_data)。
    """
    pdir = project_dir.resolve()
    sj_path = pdir / "script.json"
    if not sj_path.is_file():
        raise FileNotFoundError(f"项目目录缺少 script.json：{pdir}")

    data = json.loads(sj_path.read_text(encoding="utf-8"))
    lines = data.get("lines") or []
    target = shot_id.strip()
    clean_text = new_dialogue.strip()

    changed = False
    found = False
    for item in lines:
        if str(item.get("id", "")).strip() == target:
            found = True
            old_text = str(item.get("text", "")).strip()
            if old_text != clean_text:
                item["text"] = clean_text
                if clean_text:
                    item.pop("silence", None)
                changed = True
            break

    if not found:
        raise KeyError(f"在 script.json 中未找到镜头 ID：{target}")

    if changed:
        sj_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        brief_path = pdir / "brief.md"
        if brief_path.is_file() and clean_text:
            brief_text = brief_path.read_text(encoding="utf-8")
            if clean_text not in brief_text:
                brief_path.write_text(
                    brief_text.rstrip() + f"\n- [{target} 更新文案] {clean_text}\n",
                    encoding="utf-8",
                )
        if rerun_tts:
            res, tl = run_tts(pdir)
            if not res.ok:
                raise RuntimeError(f"增量配音合成失败：{res.stderr or res.stdout}")
            return True, tl

    return changed, load_timeline(pdir)


def execute_segment_patch_loop(
    store: CodeVideoStore,
    project_id: str,
    req: SegmentPatchRequest,
    llm_caller: Callable[[str, str], str],
    *,
    check_fn: Callable[[Path], tuple[Any, list[LintIssue]]] | None = None,
    rerun_tts: bool = True,
) -> dict[str, Any]:
    """执行“自动快照 → 台词联动 → AI 局部重写 → 自动 --check → 失败自愈”完整微循环。"""
    project = store.get_project(project_id)
    pdir = store.project_dir(project_id)
    timeline = load_timeline(pdir)

    shot_id = req.shot_id.strip()
    if not shot_id and req.start_sec is not None:
        matched = resolve_shot_ids_by_time(timeline, req.start_sec, req.end_sec)
        if not matched:
            raise ValueError(f"在时间区间 {req.start_sec}s–{req.end_sec}s 内未找到对应镜头")
        shot_id = matched[0]

    # 1. 修改前强制打快照，确保随时可无损回滚
    snap_note = f"修复 {shot_id}：{(req.instruction or '更新台词/素材')[:36]}"
    snapshot = store.create_snapshot(project_id, note=snap_note)

    # 2. 若修改了台词，先同步更新 script.json + brief.md + 增量 TTS
    if req.new_dialogue is not None:
        _, timeline = update_script_line_text(pdir, shot_id, req.new_dialogue, rerun_tts=rerun_tts)
        if timeline.get("duration"):
            store.update_project(project_id, duration_sec=float(timeline["duration"]))

    # 3. 过滤出本镜可用基础图片
    all_assets = store.list_assets(project_id)
    if req.bound_asset_ids is not None:
        bound_set = set(req.bound_asset_ids)
        shot_assets = [a for a in all_assets if a.asset_id in bound_set]
    else:
        shot_assets = [a for a in all_assets if (not a.bound_shot_ids or shot_id in a.bound_shot_ids)]

    checker = check_fn or (lambda d: run_check(d))
    lint_errors: list[str] = []
    last_issues: list[LintIssue] = []
    attempts = 0
    max_attempts = 1 + max(0, int(req.max_retries))

    for attempt in range(1, max_attempts + 1):
        attempts = attempt
        html_text = store.read_project_file(project_id, "index.html")
        current_block = extract_shot_block(html_text, shot_id)

        sys_prompt, user_prompt = build_segment_patch_prompt(
            style_id=project.style_id,
            shot_id=shot_id,
            current_shot_code=current_block,
            timeline_data=timeline,
            instruction=req.instruction,
            assets=shot_assets,
            lint_errors=lint_errors or None,
        )
        raw_reply = llm_caller(sys_prompt, user_prompt)
        try:
            patched_html = replace_shot_block(html_text, shot_id, raw_reply)
        except ValueError as exc:
            lint_errors = [f"代码语法保护拦截：{exc}"]
            continue

        store.write_project_file(project_id, "index.html", patched_html)

        if not req.auto_check:
            return {
                "ok": True,
                "shot_id": shot_id,
                "snapshot_id": snapshot.snapshot_id,
                "attempts": attempts,
                "lint_issues": [],
                "remaining_errors": 0,
                "timeline_duration": float(timeline.get("duration", 0.0)),
            }

        _, issues = checker(pdir)
        last_issues = issues
        blocking = [
            f"{i.time_label} {i.message}"
            for i in issues
            if i.level == "error" and (not i.shot_id or i.shot_id == shot_id)
        ]
        if not blocking:
            return {
                "ok": True,
                "shot_id": shot_id,
                "snapshot_id": snapshot.snapshot_id,
                "attempts": attempts,
                "lint_issues": [i.model_dump() for i in issues],
                "remaining_errors": 0,
                "timeline_duration": float(timeline.get("duration", 0.0)),
            }
        lint_errors = blocking

    return {
        "ok": False,
        "shot_id": shot_id,
        "snapshot_id": snapshot.snapshot_id,
        "attempts": attempts,
        "lint_issues": [i.model_dump() for i in last_issues],
        "remaining_errors": len(lint_errors),
        "errors": lint_errors,
        "timeline_duration": float(timeline.get("duration", 0.0)),
    }
