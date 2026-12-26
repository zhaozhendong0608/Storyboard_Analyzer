from __future__ import annotations

import json
import re
import shutil
from datetime import date
from pathlib import Path

from .ingestor import sanitize_filename
from .schemas import HeuristicEditingRule, ShotItem, StoryboardReport, format_ms


_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)

SHOT_SIZE_LABELS: dict[str, str] = {
    "ECU": "大特写 (ECU)",
    "CU": "特写 (CU)",
    "MCU": "中近景 (MCU)",
    "MS": "中景 (MS)",
    "MLS": "中全景 (MLS)",
    "LS": "全景 (LS)",
    "ELS": "远景 (ELS)",
    "GFX": "图形动效 (GFX)",
    "UNKNOWN": "未知 (UNKNOWN)",
}


def extract_json_payload(raw_text: str) -> str:
    """Strip markdown code fences or surrounding prose to recover the JSON object."""
    text = raw_text.strip()
    match = _CODE_FENCE_RE.search(text)
    if match:
        return match.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def _repair_truncated_json(text: str) -> str:
    """Best-effort repair when an LLM hits max output tokens mid-way through `shots`."""
    # Find the last complete shot object ending with `}` before truncation
    last_brace = text.rfind("}")
    if last_brace == -1:
        return text
    candidate = text[: last_brace + 1].rstrip().rstrip(",")
    # Try closing `shots` array and top-level object with empty reusable_rules if missing
    if '"reusable_rules"' not in candidate:
        return candidate + '], "reusable_rules": []}'
    # Otherwise close any unclosed brackets/braces in reverse order
    stack: list[str] = []
    in_str = False
    escape = False
    for ch in candidate:
        if escape:
            escape = False
            continue
        if ch == "\\" and in_str:
            escape = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and stack and stack[-1] == ch:
            stack.pop()
    return candidate + "".join(reversed(stack))


def _fix_common_json_typos(text: str) -> str:
    """修复大模型生成长 JSON 时偶发的常见语法瑕疵（如漏掉字符串开头双引号、尾随逗号）。"""
    # 1. 修复漏掉开头双引号的字符串值，例如："visual_description": 一只灵猫...",
    fixed = re.sub(
        r'("[^"\n]+"\s*:\s*)(?!["\[\{\d\-]|true\b|false\b|null\b)([^\n"]+?"\s*(?:,|\n|\}|\]))',
        r'\1"\2',
        text,
    )
    # 2. 清理对象或数组末尾多余的逗号
    fixed = re.sub(r",(\s*[}\]])", r"\1", fixed)
    return fixed


def parse_report_from_text(raw_text: str) -> StoryboardReport:
    """Clean and validate raw JSON text from Google AI Studio into StoryboardReport."""
    cleaned = extract_json_payload(raw_text)
    try:
        return StoryboardReport.model_validate_json(cleaned)
    except Exception:
        fixed = _fix_common_json_typos(cleaned)
        try:
            return StoryboardReport.model_validate_json(fixed)
        except Exception:
            repaired = _repair_truncated_json(fixed)
            return StoryboardReport.model_validate_json(repaired)


def build_continuation_prompt(report: StoryboardReport) -> str:
    """Generate a ready-to-paste prompt for Google AI Studio to continue a truncated breakdown."""
    if report.shots:
        last_shot = max(report.shots, key=lambda s: s.shot_id)
        last_id = last_shot.shot_id
        last_end_ms = last_shot.end_ms
    else:
        last_id = 0
        last_end_ms = 0

    next_id = last_id + 1
    dur_ms = report.metadata.duration_ms
    return (
        f"你上一轮输出在镜头 #{last_id}（{format_ms(last_end_ms)} / {last_end_ms} ms）处被截断了，"
        f"视频总时长为 {format_ms(dur_ms)}（{dur_ms} ms）。\n\n"
        f"请紧接着从镜头 #{next_id} 开始继续拆解剩余镜头，直到视频结束。\n"
        f"要求：\n"
        f"1. 不要重复输出 metadata、narrative_structure 以及已完成的前 {last_id} 个镜头；\n"
        f"2. 严格沿用 System Instructions 中的 ShotItem 与 HeuristicEditingRule 字段定义；\n"
        f'3. 仅输出一个 JSON 对象，格式为：{{"shots": [...], "reusable_rules": [...]}}（若尚未到结尾，reusable_rules 可为空数组 []）。'
    )


def _parse_continuation_chunk(
    raw_text: str,
) -> tuple[list[ShotItem], list[HeuristicEditingRule]]:
    """Parse a continuation JSON snippet (supports full report, {shots, reusable_rules}, or bare array)."""
    text = raw_text.strip()
    cleaned = extract_json_payload(text)
    if not cleaned.startswith("{") and "[" in text and "]" in text:
        start = text.find("[")
        end = text.rfind("]")
        cleaned = '{"shots": ' + text[start : end + 1] + ', "reusable_rules": []}'

    try:
        data = json.loads(cleaned)
    except Exception:
        repaired = _repair_truncated_json(cleaned)
        data = json.loads(repaired)

    if isinstance(data, list):
        raw_shots = data
        raw_rules: list[dict] = []
    elif isinstance(data, dict):
        raw_shots = data.get("shots") or []
        raw_rules = data.get("reusable_rules") or []
    else:
        raise ValueError("无法识别续写 JSON 结构")

    shots = [ShotItem.model_validate(item) for item in raw_shots]
    rules = [HeuristicEditingRule.model_validate(item) for item in raw_rules]
    if not shots and not rules:
        raise ValueError("续写内容中未解析到任何有效镜头或规则")
    return shots, rules


def merge_report_continuation(
    base: StoryboardReport, continuation_raw: str
) -> StoryboardReport:
    """Merge a continuation JSON chunk into an existing StoryboardReport, deduplicating by shot_id."""
    new_shots, new_rules = _parse_continuation_chunk(continuation_raw)

    shots_by_id: dict[int, ShotItem] = {s.shot_id: s for s in base.shots}
    for s in new_shots:
        shots_by_id[s.shot_id] = s
    merged_shots = [shots_by_id[k] for k in sorted(shots_by_id.keys())]

    seen_rules: set[str] = {r.rule_name for r in base.reusable_rules}
    merged_rules = list(base.reusable_rules)
    for r in new_rules:
        if r.rule_name not in seen_rules:
            merged_rules.append(r)
            seen_rules.add(r.rule_name)

    total_shots = len(merged_shots)
    if total_shots > 0:
        if base.metadata.duration_ms > 0:
            avg_ms = int(round(base.metadata.duration_ms / total_shots))
        else:
            avg_ms = int(round(sum(s.end_ms - s.start_ms for s in merged_shots) / total_shots))
    else:
        avg_ms = 0

    updated_meta = base.metadata.model_copy(
        update={"total_shots": total_shots, "avg_shot_duration_ms": avg_ms}
    )
    return base.model_copy(
        update={
            "metadata": updated_meta,
            "shots": merged_shots,
            "reusable_rules": merged_rules,
        }
    )


def render_obsidian_markdown(
    report: StoryboardReport,
    thumbnail_map: dict[int, str] | None = None,
) -> str:
    """Render a validated StoryboardReport into an Obsidian-friendly Markdown document."""
    meta = report.metadata
    today = date.today().isoformat()
    avg_sec = meta.avg_shot_duration_ms / 1000.0
    hook_sec = report.pacing_metrics.hook_avg_shot_ms / 1000.0
    body_sec = report.pacing_metrics.body_avg_shot_ms / 1000.0
    coverage_pct = report.timeline_coverage() * 100.0

    yaml_tags = ["storyboard-breakdown", "visual-language", "editing-rules"]
    for t in meta.tags:
        clean_t = t.strip().lstrip("#")
        if clean_t and clean_t not in yaml_tags:
            yaml_tags.append(clean_t)

    lines: list[str] = [
        "---",
        f'title: "{meta.title} - 分镜深度拆解报告"',
        f'source: "{meta.source}"',
        f"analyzed_at: {today}",
        f"style_focus: {report.style_focus}",
        f"schema_version: {report.schema_version}",
    ]
    if meta.creator.strip():
        lines.append(f'creator: "{meta.creator.strip()}"')
    lines.append("tags:")
    for t in yaml_tags:
        lines.append(f"  - {t}")
    lines.extend(
        [
            "---",
            "",
            f"# {meta.title} - 视频分镜深度拆解报告",
            "",
            "## 一、视频元数据摘要",
            f"* **视频标题**：{meta.title}",
        ]
    )
    if meta.creator.strip():
        lines.append(f"* **归属博主**：{meta.creator.strip()}")
    if meta.tags:
        tag_str = " ".join(f"`#{t.strip().lstrip('#')}`" for t in meta.tags if t.strip())
        if tag_str:
            lines.append(f"* **合集标签**：{tag_str}")
    lines.extend(
        [
            f"* **视频全长**：{format_ms(meta.duration_ms)} (`{meta.duration_ms} ms`)",
            f"* **镜头统计**：共计 {meta.total_shots} 个镜头，平均切镜频率 {avg_sec:.1f} 秒/镜（时序覆盖率 {coverage_pct:.1f}%）",
            f"* **视听基调**：{meta.audiovisual_tone}",
            "",
            "## 二、多幕叙事结构图谱",
        ]
    )

    for act in report.narrative_structure:
        lines.append(
            f"* **{act.act_name}**（{format_ms(act.start_ms)} - {format_ms(act.end_ms)}）：{act.summary}"
        )

    has_thumbs = bool(thumbnail_map)
    lines.extend(
        [
            "",
            "## 三、节奏呼吸感与张力指标",
            f"* **黄金钩子切镜频次（前 30 秒）**：平均 {hook_sec:.1f} 秒/镜",
            f"* **主体论述切镜频次**：平均 {body_sec:.1f} 秒/镜",
            f"* **节奏洞察**：{report.pacing_metrics.pacing_notes}",
            "",
            "## 四、逐场分镜拆解明细",
            "| 镜头 | 画面与运镜 | 声音与转场 | 剪辑意图 |",
            "| :--- | :--- | :--- | :--- |",
        ]
    )

    def _esc(val: str | None) -> str:
        if not val:
            return "-"
        return val.replace("|", "\\|").replace("\n", " ").strip()

    for shot in report.shots:
        time_range = f"`{format_ms(shot.start_ms)} - {format_ms(shot.end_ms)}`"
        shot_size_label = SHOT_SIZE_LABELS.get(shot.shot_size, shot.shot_size)

        # Col 1: Shot ID + Thumbnail + Timecode
        col_shot_parts = [f"**#{shot.shot_id}**"]
        if has_thumbs:
            rel_thumb = (thumbnail_map or {}).get(shot.shot_id)
            if rel_thumb:
                col_shot_parts.append(f"![[{rel_thumb}\\|200]]")
        col_shot_parts.append(time_range)
        col_shot = "<br>".join(col_shot_parts)

        # Col 2: Shot Size + Movement + Visual + Optional On-Screen Text
        col_visual_parts = [
            f"**{shot_size_label}** · `{_esc(shot.camera_movement)}`",
            _esc(shot.visual_description),
        ]
        if shot.on_screen_text and shot.on_screen_text.strip():
            col_visual_parts.append(f"**文字**：{_esc(shot.on_screen_text)}")
        col_visual = "<br>".join(col_visual_parts)

        # Col 3: Audio + Transition (highlight non-Cut transitions)
        col_audio_parts = [_esc(shot.dialogue_and_audio)]
        if shot.transition_in and shot.transition_in.strip():
            col_audio_parts.append(f"**转场**：`{_esc(shot.transition_in)}`")
        col_audio = "<br>".join(col_audio_parts)

        # Col 4: Editing Intent
        col_intent = _esc(shot.editing_intent)

        lines.append(f"| {col_shot} | {col_visual} | {col_audio} | {col_intent} |")

    lines.extend(["", "## 五、可复用 AI 剪辑规则提炼"])
    for idx, rule in enumerate(report.reusable_rules, start=1):
        lines.append(f"{idx}. **{rule.rule_name}**（触发：{rule.trigger_condition}）：{rule.action_description}")
        if rule.preset_params:
            params_str = json.dumps(rule.preset_params, ensure_ascii=False)
            lines.append(f"   * 启发式参数模板：`{params_str}`")

    lines.append("")
    return "\n".join(lines)


def export_report(
    report: StoryboardReport,
    output_dir: Path,
    shots_source_dir: Path | None = None,
    file_stem: str | None = None,
    assets_root: Path | None = None,
    write_json: bool = True,
) -> tuple[Path, Path]:
    """Write Obsidian Markdown (.md), canonical JSON (.json), and optional shot thumbnails."""
    output_dir.mkdir(parents=True, exist_ok=True)
    title_stem = sanitize_filename(report.metadata.title)
    stem = sanitize_filename(file_stem) if file_stem else title_stem
    md_path = output_dir / f"{stem}.md"
    json_path = output_dir / f"{stem}.json"

    thumbnail_map: dict[int, str] = {}
    if shots_source_dir and shots_source_dir.is_dir():
        assets_base = assets_root if assets_root is not None else output_dir
        assets_rel_dir = f"assets/{title_stem}_shots"
        assets_dir = assets_base / "assets" / f"{title_stem}_shots"
        for shot in report.shots:
            src_img = shots_source_dir / f"shot_{shot.shot_id:03d}.jpg"
            if src_img.is_file():
                assets_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_img, assets_dir / src_img.name)
                thumbnail_map[shot.shot_id] = f"{assets_rel_dir}/{src_img.name}"

    md_path.write_text(
        render_obsidian_markdown(report, thumbnail_map=thumbnail_map or None),
        encoding="utf-8",
    )
    if write_json:
        json_path.write_text(
            report.model_dump_json(indent=2),
            encoding="utf-8",
        )
    return md_path, json_path
