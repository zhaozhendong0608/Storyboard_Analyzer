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
from .schemas import CheckResult, LintIssue, SegmentPatchRequest
from .store import CodeVideoStore
from .validator import validate_project_candidate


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
    """根据时间点或时间区间反查覆盖的镜头 ID 列表（单点使用左闭右开 [start, end)，切点归后镜）。"""
    lines = timeline_data.get("lines") or []
    t_start = max(0.0, float(start_sec))
    is_point = end_sec is None or abs(float(end_sec) - t_start) < 1e-9
    t_end = t_start if is_point else max(t_start, float(end_sec))

    matched: list[str] = []
    for idx, item in enumerate(lines):
        ls = float(item.get("start", 0.0))
        le = float(item.get("end", 0.0))
        if is_point:
            hit = (ls <= t_start < le) or (idx == len(lines) - 1 and abs(t_start - le) < 1e-9)
        else:
            hit = le > t_start and ls < t_end
        if hit:
            sid = str(item.get("id", "")).strip()
            if sid and sid not in matched:
                matched.append(sid)
    return matched


def resolve_slot_ids_by_time(
    edit_plan: Any,
    start_sec: float,
    end_sec: float | None = None,
) -> list[str]:
    """根据时间点或时间区间反查 EditPlan 命中的视觉槽 slot_id（使用整数毫秒左闭右开 [start_ms, end_ms)）。"""
    slots = edit_plan.slots if hasattr(edit_plan, "slots") else (edit_plan.get("slots") or [])
    t_start_ms = max(0, int(round(float(start_sec) * 1000)))
    is_point = end_sec is None or abs(float(end_sec) - float(start_sec)) < 1e-9
    t_end_ms = t_start_ms if is_point else max(t_start_ms, int(round(float(end_sec) * 1000)))

    matched: list[str] = []
    for idx, s in enumerate(slots):
        st = int(s.start_ms if hasattr(s, "start_ms") else s["start_ms"])
        ed = int(s.end_ms if hasattr(s, "end_ms") else s["end_ms"])
        sid = str(s.slot_id if hasattr(s, "slot_id") else s["slot_id"])
        if is_point:
            hit = (st <= t_start_ms < ed) or (idx == len(slots) - 1 and t_start_ms == ed)
        else:
            hit = ed > t_start_ms and st < t_end_ms
        if hit and sid not in matched:
            matched.append(sid)
    return matched


def _check_locked_fields(store: CodeVideoStore, project_id: str, shot_id: str, req: SegmentPatchRequest) -> None:
    """检查 source_plan.json 中该镜头的锁定字段，禁止越权修改已锁定内容。"""
    sp_raw = store.read_project_file(project_id, "source_plan.json")
    if not sp_raw.strip():
        return
    try:
        sp = json.loads(sp_raw)
    except Exception:
        return
    for item in sp.get("shots") or []:
        if str(item.get("line_id") or "") == shot_id:
            locked = {str(f).strip().lower() for f in (item.get("locked_fields") or [])}
            if req.new_dialogue is not None and "dialogue" in locked:
                raise ValueError(f"镜头 {shot_id} 的台词（dialogue）已被人工锁定，请先解锁后再修改")
            if req.instruction.strip() and "visual" in locked:
                raise ValueError(f"镜头 {shot_id} 的画面（visual）已被人工锁定，请先解锁后再修改")
            if req.bound_asset_ids is not None and "asset" in locked:
                raise ValueError(f"镜头 {shot_id} 的素材（asset）已被人工锁定，请先解锁后再修改")
            break


def patch_slot_asset_only(
    store: CodeVideoStore,
    project_id: str,
    slot_id: str,
    asset_id: str,
) -> dict[str, Any]:
    """仅替换单个视觉槽的图片绑定（不重跑 TTS、不改动其他视觉槽与音频文件）。"""
    pdir = store.project_dir(project_id)
    assets = store.list_assets(project_id)
    target_asset = next((a for a in assets if a.asset_id == asset_id), None)
    if target_asset is None:
        raise FileNotFoundError(f"找不到素材：{asset_id}")

    rd_path = pdir / "render_directives.json"
    if not rd_path.is_file():
        raise FileNotFoundError("项目缺少 render_directives.json，无法执行单槽换图")

    snap = store.create_snapshot(project_id, note=f"单镜换图前备份（{slot_id} -> {asset_id}）")
    rd = json.loads(rd_path.read_text(encoding="utf-8"))
    found = False
    for d in rd.get("directives") or []:
        if str(d.get("slot_id") or "") == slot_id:
            prev_prov = str(d.get("provenance") or "")
            d["provenance"] = f"{prev_prov}|asset:{asset_id}" if prev_prov else f"asset:{asset_id}"
            found = True
            break
    if not found:
        raise KeyError(f"在 render_directives.json 中未找到视觉槽：{slot_id}")

    rd_path.write_text(json.dumps(rd, ensure_ascii=False, indent=2), encoding="utf-8")
    if slot_id not in target_asset.bound_shot_ids:
        store.update_asset(project_id, asset_id, bound_shot_ids=[*target_asset.bound_shot_ids, slot_id])

    return {
        "ok": True,
        "snapshot_id": snap.snapshot_id,
        "affected_slots": [slot_id],
        "asset_id": asset_id,
    }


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
    if req.expected_revision is not None and project.revision != req.expected_revision:
        raise ValueError(
            f"版本冲突：期望修订号 {req.expected_revision}，当前项目修订号为 {project.revision}"
        )
    pdir = store.project_dir(project_id)
    timeline = load_timeline(pdir)

    shot_id = req.shot_id.strip()
    if not shot_id and req.start_sec is not None:
        matched = resolve_shot_ids_by_time(timeline, req.start_sec, req.end_sec)
        if not matched:
            raise ValueError(f"在时间区间 {req.start_sec}s–{req.end_sec}s 内未找到对应镜头")
        if len(matched) > 1:
            raise ValueError(f"时间区间命中多个镜头（{', '.join(matched)}），请明确指定目标 shot_id 或缩小区间")
        shot_id = matched[0]

    _check_locked_fields(store, project_id, shot_id, req)

    # 1. 修改前强制打快照并记录原始 index.html，确保失败时可保留上个可用版
    original_html = store.read_project_file(project_id, "index.html")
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

    lint_errors: list[str] = []
    last_check: CheckResult | None = None
    last_failed_html: str = ""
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

        last_failed_html = patched_html
        store.write_project_file(project_id, "index.html", patched_html)

        if not req.auto_check:
            return {
                "ok": True,
                "status": "draft",
                "shot_id": shot_id,
                "snapshot_id": snapshot.snapshot_id,
                "attempts": attempts,
                "aspect": req.aspect,
                "lint_issues": [],
                "remaining_errors": 0,
                "timeline_duration": float(timeline.get("duration", 0.0)),
            }

        chk = validate_project_candidate(
            pdir,
            aspect=req.aspect,
            offline=req.offline,
            workflow_mode=project.workflow_mode,
            check_fn=check_fn,
            require_timeline=False,
        )
        last_check = chk
        if chk.ok:
            all_issues = chk.errors + chk.warnings
            return {
                "ok": True,
                "status": chk.status,
                "shot_id": shot_id,
                "snapshot_id": snapshot.snapshot_id,
                "attempts": attempts,
                "aspect": chk.aspect,
                "check_result": chk.model_dump(),
                "lint_issues": [i.model_dump() for i in all_issues],
                "remaining_errors": 0,
                "timeline_duration": float(timeline.get("duration", 0.0)),
            }

        lint_errors = list(chk.blocking_reasons)
        # 环境故障禁止继续重试大模型
        if chk.retry_category == "environment":
            break

    # 失败时保存诊断草稿并回滚主 index.html 到上个可用版
    if last_failed_html:
        diag_dir = pdir / ".diagnostics"
        diag_dir.mkdir(parents=True, exist_ok=True)
        (diag_dir / "last_failed_index.html").write_text(last_failed_html, encoding="utf-8")
    if original_html:
        store.write_project_file(project_id, "index.html", original_html)

    all_last_issues = (last_check.errors + last_check.warnings) if last_check else []
    return {
        "ok": False,
        "status": "failed",
        "shot_id": shot_id,
        "snapshot_id": snapshot.snapshot_id,
        "attempts": attempts,
        "aspect": req.aspect,
        "check_result": last_check.model_dump() if last_check else None,
        "lint_issues": [i.model_dump() for i in all_last_issues],
        "remaining_errors": len(lint_errors),
        "errors": lint_errors,
        "timeline_duration": float(timeline.get("duration", 0.0)),
    }
