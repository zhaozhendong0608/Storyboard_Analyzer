from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from .ingestor import sanitize_filename
from .schemas import StoryboardReport, format_ms


_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)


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


def parse_report_from_text(raw_text: str) -> StoryboardReport:
    """Clean and validate raw JSON text from Google AI Studio into StoryboardReport."""
    cleaned = extract_json_payload(raw_text)
    return StoryboardReport.model_validate_json(cleaned)


def render_obsidian_markdown(report: StoryboardReport) -> str:
    """Render a validated StoryboardReport into an Obsidian-friendly Markdown document."""
    meta = report.metadata
    today = date.today().isoformat()
    avg_sec = meta.avg_shot_duration_ms / 1000.0
    hook_sec = report.pacing_metrics.hook_avg_shot_ms / 1000.0
    body_sec = report.pacing_metrics.body_avg_shot_ms / 1000.0
    coverage_pct = report.timeline_coverage() * 100.0

    lines: list[str] = [
        "---",
        f'title: "{meta.title} - 分镜深度拆解报告"',
        f'source: "{meta.source}"',
        f"analyzed_at: {today}",
        f"style_focus: {report.style_focus}",
        f"schema_version: {report.schema_version}",
        "tags:",
        "  - storyboard-breakdown",
        "  - visual-language",
        "  - editing-rules",
        "---",
        "",
        f"# {meta.title} - 视频分镜深度拆解报告",
        "",
        "## 一、视频元数据摘要",
        f"* **视频标题**：{meta.title}",
        f"* **视频全长**：{format_ms(meta.duration_ms)} (`{meta.duration_ms} ms`)",
        f"* **镜头统计**：共计 {meta.total_shots} 个镜头，平均切镜频率 {avg_sec:.1f} 秒/镜（时序覆盖率 {coverage_pct:.1f}%）",
        f"* **视听基调**：{meta.audiovisual_tone}",
        "",
        "## 二、多幕叙事结构图谱",
    ]

    for act in report.narrative_structure:
        lines.append(
            f"* **{act.act_name}**（{format_ms(act.start_ms)} - {format_ms(act.end_ms)}）：{act.summary}"
        )

    lines.extend(
        [
            "",
            "## 三、节奏呼吸感与张力指标",
            f"* **黄金钩子切镜频次（前 30 秒）**：平均 {hook_sec:.1f} 秒/镜",
            f"* **主体论述切镜频次**：平均 {body_sec:.1f} 秒/镜",
            f"* **节奏洞察**：{report.pacing_metrics.pacing_notes}",
            "",
            "## 四、逐场分镜拆解明细",
            "| # | 时间轴 | 景别 | 运镜与画面内容 | 屏幕文字 | 台词与听觉特征 | 转场 | 剪辑意图 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )

    def _esc(val: str | None) -> str:
        if not val:
            return "-"
        return val.replace("|", "\\|").replace("\n", " ").strip()

    for shot in report.shots:
        time_range = f"{format_ms(shot.start_ms)} - {format_ms(shot.end_ms)}"
        visual = f"[{shot.camera_movement}] {shot.visual_description}"
        lines.append(
            f"| {shot.shot_id} | {time_range} | {shot.shot_size} | {_esc(visual)} | "
            f"{_esc(shot.on_screen_text)} | {_esc(shot.dialogue_and_audio)} | "
            f"{_esc(shot.transition_in)} | {_esc(shot.editing_intent)} |"
        )

    lines.extend(["", "## 五、可复用 AI 剪辑规则提炼"])
    for idx, rule in enumerate(report.reusable_rules, start=1):
        lines.append(f"{idx}. **{rule.rule_name}**（触发：{rule.trigger_condition}）：{rule.action_description}")
        if rule.preset_params:
            params_str = json.dumps(rule.preset_params, ensure_ascii=False)
            lines.append(f"   * 启发式参数模板：`{params_str}`")

    lines.append("")
    return "\n".join(lines)


def export_report(report: StoryboardReport, output_dir: Path) -> tuple[Path, Path]:
    """Write both Obsidian Markdown (.md) and canonical JSON (.json) deliverables."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = sanitize_filename(report.metadata.title)
    md_path = output_dir / f"{stem}.md"
    json_path = output_dir / f"{stem}.json"

    md_path.write_text(render_obsidian_markdown(report), encoding="utf-8")
    json_path.write_text(
        report.model_dump_json(indent=2),
        encoding="utf-8",
    )
    return md_path, json_path
