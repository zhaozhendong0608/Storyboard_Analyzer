from __future__ import annotations

import io
import json
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from .schemas import (
    GeneratedScriptPlan,
    ScriptGenerationRequest,
    PlannedShot,
    ShotSize,
    StoryboardReport,
    StyleFingerprint,
)

PROMPT_TEMPLATE_PATH = Path(__file__).parent / "prompts" / "script_studio.md"
CUSTOM_STUDIO_PROMPT_FILE = Path("./.framemind_script_studio_prompt.md").resolve()


def load_script_studio_prompt_template() -> tuple[str, bool]:
    """读取实拍分镜手册主提示词，优先使用用户自定义覆盖版本。返回 (文本内容, 是否自定义)。"""
    if CUSTOM_STUDIO_PROMPT_FILE.exists():
        text = CUSTOM_STUDIO_PROMPT_FILE.read_text(encoding="utf-8").strip()
        if text:
            return text, True
    return PROMPT_TEMPLATE_PATH.read_text(encoding="utf-8"), False


def aggregate_style_fingerprint(
    reports: list[StoryboardReport],
    creator_name: str,
    style_bible_markdown: str,
) -> StyleFingerprint:
    """Aggregate quantitative pacing & shot-size fingerprint from reference reports."""
    if not reports:
        return StyleFingerprint(
            creator_name=creator_name.strip() or "自定义风格",
            style_bible_markdown=style_bible_markdown.strip()
            or "节奏紧凑、前 15 秒强钩子、景别丰富、注重声音桥与环境音细节。",
            avg_shot_duration_ms=3000,
            hook_avg_shot_ms=1800,
            shot_size_distribution={"CU": 0.30, "MS": 0.40, "LS": 0.20, "ELS": 0.10},
        )

    avg_durations = [
        r.metadata.avg_shot_duration_ms
        for r in reports
        if r.metadata.avg_shot_duration_ms > 0
    ]
    hook_durations = [
        r.pacing_metrics.hook_avg_shot_ms
        for r in reports
        if r.pacing_metrics.hook_avg_shot_ms > 0
    ]
    avg_ms = int(sum(avg_durations) / len(avg_durations)) if avg_durations else 3000
    hook_ms = int(sum(hook_durations) / len(hook_durations)) if hook_durations else 1800

    size_counter: Counter[ShotSize] = Counter()
    total_shots = 0
    for r in reports:
        for s in r.shots:
            size_counter[s.shot_size] += 1
            total_shots += 1

    dist: dict[ShotSize, float] = {}
    if total_shots > 0:
        for sz, count in size_counter.most_common():
            dist[sz] = round(count / total_shots, 3)

    inferred_creator = creator_name.strip()
    if not inferred_creator:
        creators = [r.metadata.creator.strip() for r in reports if r.metadata.creator.strip()]
        inferred_creator = creators[0] if creators else "参考博主"

    bible = style_bible_markdown.strip()
    if not bible:
        # Fallback: synthesize key rules from the selected reports
        rules_lines: list[str] = []
        for r in reports[:5]:
            rules_lines.append(f"- 《{r.metadata.title}》视听基调：{r.metadata.audiovisual_tone}")
            rules_lines.append(f"  节奏笔记：{r.pacing_metrics.pacing_notes}")
            for rule in r.reusable_rules[:3]:
                rules_lines.append(
                    f"  可复用规则「{rule.rule_name}」：{rule.trigger_condition} → {rule.action_description}"
                )
        bible = "\n".join(rules_lines)

    return StyleFingerprint(
        creator_name=inferred_creator,
        style_bible_markdown=bible,
        avg_shot_duration_ms=max(500, avg_ms),
        hook_avg_shot_ms=max(300, hook_ms),
        shot_size_distribution=dist,
    )


def build_script_studio_prompt(req: ScriptGenerationRequest) -> tuple[str, str]:
    """Build (system_prompt, user_prompt) for constrained director-grade script generation."""
    template, _ = load_script_studio_prompt_template()

    hook_sec = round(req.style.hook_avg_shot_ms / 1000.0, 2)
    body_sec = round(req.style.avg_shot_duration_ms / 1000.0, 2)
    # Cap budget_shot_count to a practical shooting range (12..60)
    raw_budget = int(round(req.target_duration_sec / max(1.5, body_sec)))
    budget_shots = max(8, min(55, raw_budget))

    dist_str = (
        ", ".join(f"{k}: {int(v * 100)}%" for k, v in req.style.shot_size_distribution.items())
        if req.style.shot_size_distribution
        else "远/中/特均衡交替"
    )

    total_weight = sum(loc.duration_weight for loc in req.locations) or 1.0
    loc_lines = [
        "| location_id | 地点名称 | 计划时段 | 预分配时长 | 必拍元素/备注 |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for loc in req.locations:
        alloc_sec = round(req.target_duration_sec * (loc.duration_weight / total_weight))
        loc_lines.append(
            f"| `{loc.location_id}` | {loc.name} | {loc.time_of_day} | 约 {alloc_sec} 秒 | {loc.must_shoot_notes or '无'} |"
        )

    replacements = {
        "{{creator_name}}": req.style.creator_name,
        "{{hook_avg_shot_sec}}": str(hook_sec),
        "{{body_avg_shot_sec}}": str(body_sec),
        "{{budget_shot_count}}": str(budget_shots),
        "{{shot_size_distribution}}": dist_str,
        "{{style_bible_markdown}}": req.style.style_bible_markdown,
        "{{topic}}": req.topic,
        "{{target_duration_sec}}": str(req.target_duration_sec),
        "{{weather_forecast}}": req.production.weather_forecast,
        "{{crew_mode}}": req.production.crew_mode,
        "{{gear}}": ", ".join(req.production.gear),
        "{{on_camera_talking}}": "是" if req.production.on_camera_talking else "否（纯旁白/空镜）",
        "{{forbidden_elements}}": "、".join(req.production.forbidden_elements)
        if req.production.forbidden_elements
        else "无额外禁止项",
        "{{locations_table}}": "\n".join(loc_lines),
    }
    filled = template
    for k, v in replacements.items():
        filled = filled.replace(k, v)

    schema_json = json.dumps(
        GeneratedScriptPlan.model_json_schema(), ensure_ascii=False, indent=2
    )
    user_prompt = (
        f"请严格依据上述「参考博主风格底座」与「现实硬约束」，为主题《{req.topic}》生成完整的导演级实拍分镜方案。\n\n"
        f"请仅输出一个合法 JSON 对象，严格遵守以下 JSON Schema：\n```json\n{schema_json}\n```"
    )
    return filled, user_prompt


def _extract_json_block(raw_text: str) -> str:
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence:
        return fence.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def _repair_truncated_script_json(cleaned: str) -> tuple[dict[str, Any], bool]:
    """Parse script JSON; if truncated mid-stream, salvage all complete shots."""
    try:
        return json.loads(cleaned), False
    except json.JSONDecodeError:
        pass

    # Find the `"shots"` array start and scan for complete top-level `{...}` shot objects
    shots_match = re.search(r'"shots"\s*:\s*\[', cleaned)
    if not shots_match:
        raise ValueError("JSON 截断且未找到 shots 数组，无法自动修复")

    arr_start = shots_match.end()
    in_str = False
    esc = False
    depth = 0
    last_complete_obj_end = -1

    for idx in range(arr_start, len(cleaned)):
        ch = cleaned[idx]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0:
                    last_complete_obj_end = idx
        elif ch == "]" and depth == 0:
            break

    if last_complete_obj_end == -1:
        raise ValueError("JSON 截断过早，未能抢救到完整镜头")

    repaired_text = cleaned[: last_complete_obj_end + 1] + "]}"
    data: dict[str, Any] = json.loads(repaired_text)
    data.setdefault("post_production_notes", [])
    data.setdefault("location_guides", [])
    return data, True


def parse_and_validate_script_plan(
    raw_text: str, req: ScriptGenerationRequest
) -> tuple[GeneratedScriptPlan, list[str]]:
    """Parse LLM JSON output into GeneratedScriptPlan and run hard-constraint checks."""
    cleaned = _extract_json_block(raw_text)
    data, was_repaired = _repair_truncated_script_json(cleaned)
    plan = GeneratedScriptPlan.model_validate(data)
    warnings = plan.validate_against_request(req)
    if was_repaired:
        warnings.insert(
            0,
            f"模型输出触及单次长度上限发生截断，已自动抢救前 {len(plan.shots)} 个完整镜头（建议缩短目标时长或精简单镜描述后重新生成完整版）。",
        )
    return plan, warnings


def build_script_continuation_prompt(
    req: ScriptGenerationRequest, current_plan: GeneratedScriptPlan
) -> tuple[str, str]:
    """Build a compact continuation prompt to extend shots until target_duration_sec is met."""
    current_sec = sum(s.estimated_duration_sec for s in current_plan.shots)
    remaining_sec = max(10.0, req.target_duration_sec - current_sec)
    next_id = len(current_plan.shots) + 1

    # Track per-location accumulated duration so continuation balances all locations
    loc_sec: dict[str, float] = {loc.location_id: 0.0 for loc in req.locations}
    for s in current_plan.shots:
        if s.location_id in loc_sec:
            loc_sec[s.location_id] += s.estimated_duration_sec
    total_w = sum(loc.duration_weight for loc in req.locations) or 1.0
    loc_progress_lines = []
    for loc in req.locations:
        target_loc_sec = req.target_duration_sec * (loc.duration_weight / total_w)
        loc_progress_lines.append(
            f"- {loc.location_id}（{loc.name}）：已拍 {loc_sec[loc.location_id]:.0f}s / 目标约 {target_loc_sec:.0f}s（{loc.must_shoot_notes or '无特殊备注'}）"
        )

    tail_shots = current_plan.shots[-2:] if current_plan.shots else []
    tail_summary = json.dumps(
        [s.model_dump(mode="json") for s in tail_shots],
        ensure_ascii=False,
        indent=2,
    )

    system_prompt = (
        "你是专业短视频分镜导演。你正在接力续写一份未完成的实拍分镜脚本。\n"
        "严格输出合法 JSON 对象，格式仅为 {\"shots\": [ ... ]}，不要输出任何额外说明或 Markdown。\n"
        "为避免超长截断，每个字段请保持精炼 actionable（每字段 10~25 字），优先保证镜头数量与总时长达标。"
    )
    user_prompt = (
        f"主题：{req.topic}\n"
        f"参考博主风格：{req.style.creator_name}\n"
        f"当前进度：已完成 {len(current_plan.shots)} 镜，累计 {current_sec:.1f}s / 目标 {req.target_duration_sec}s，"
        f"还需续写约 {remaining_sec:.0f}s 的镜头。\n\n"
        f"地点白名单与时长进度（严禁使用白名单之外的 location_id，仅允许列表中的 ID 或 TRANSIT）：\n"
        + "\n".join(loc_progress_lines)
        + f"\n\n最近 2 个镜头（请从 shot_id = {next_id} 开始自然衔接）：\n{tail_summary}\n\n"
        f"请输出 {{\"shots\": [...]}}，从 shot_id={next_id} 开始继续补齐剩余约 {remaining_sec:.0f}s 的镜头（每个镜头字段结构与上文完全一致）。"
    )
    return system_prompt, user_prompt


def merge_script_continuation(
    plan: GeneratedScriptPlan, raw_text: str
) -> tuple[GeneratedScriptPlan, int]:
    """Parse continuation JSON and append valid new shots to plan."""
    cleaned = _extract_json_block(raw_text)
    data, _ = _repair_truncated_script_json(cleaned)
    raw_shots = data.get("shots") or []
    added = 0
    for item in raw_shots:
        try:
            shot = PlannedShot.model_validate(item)
            plan.shots.append(shot)
            added += 1
        except Exception:
            continue
    for idx, shot in enumerate(plan.shots, start=1):
        shot.shot_id = idx
    plan.total_estimated_sec = round(sum(s.estimated_duration_sec for s in plan.shots), 1)
    return plan, added


def render_script_plan_markdown(
    plan: GeneratedScriptPlan,
    req: ScriptGenerationRequest,
    warnings: list[str],
) -> str:
    """Render GeneratedScriptPlan into an actionable Obsidian field shooting handbook."""
    loc_name_map = {loc.location_id: loc.name for loc in req.locations}
    loc_name_map["TRANSIT"] = "交通 / 场景转场"
    guide_map = {g.location_id: g for g in plan.location_guides}

    actual_sec = sum(s.estimated_duration_sec for s in plan.shots)
    must_count = sum(1 for s in plan.shots if s.priority == "must_have")

    lines: list[str] = [
        f"# 实拍分镜手册：{req.topic}",
        "",
        f"> **参考风格**：{req.style.creator_name} ｜ **目标时长**：{req.target_duration_sec}s（当前估算 {actual_sec:.1f}s）｜ **总镜头数**：{len(plan.shots)} 镜（必拍骨架 {must_count} 镜）",
        f"> **拍摄条件**：人数 `{req.production.crew_mode}` ｜ 器材 `{', '.join(req.production.gear)}` ｜ 天气 `{req.production.weather_forecast}`",
        "",
    ]

    if warnings:
        lines.append("> [!WARNING] 硬约束合规校验告警")
        for w in warnings:
            lines.append(f"> - {w}")
        lines.append("")
    else:
        lines.append("> [!TIP] 硬约束合规校验通过：地点白名单、时长预算与器材限制均符合要求。")
        lines.append("")

    # Titles
    lines.append("## 一、备选爆款标题")
    for idx, t in enumerate(plan.title_suggestions, 1):
        lines.append(f"{idx}. {t}")
    lines.append("")

    # Hook Plan
    lines.append("## 二、前 15 秒黄金钩子（反流水账）")
    lines.append(f"- **开篇悬念台词**：{plan.hook_plan.opening_line}")
    lines.append(
        f"- **高能混剪抽取镜头**：`{', '.join(f'#{sid}' for sid in plan.hook_plan.highlight_shot_ids)}`"
    )
    lines.append(f"- **剪辑与音效节奏**：{plan.hook_plan.hook_editing_note}")
    lines.append("")

    # Location-grouped Field Shot Lists
    lines.append("## 三、按地点分组：现场导演指导卡与拍摄清单（Shot List）")
    lines.append("")
    grouped = plan.group_shots_by_location()
    ordered_loc_ids = [loc.location_id for loc in req.locations] + [
        lid for lid in grouped.keys() if lid not in {loc.location_id for loc in req.locations}
    ]

    for lid in ordered_loc_ids:
        shots = grouped.get(lid) or []
        guide = guide_map.get(lid)
        if not shots and not guide:
            continue
        loc_title = loc_name_map.get(lid, lid)
        lines.append(f"### 📍 {loc_title} (`{lid}`)")
        if guide:
            lines.append(f"- **最佳时刻**：{guide.best_time_window}")
            lines.append(f"- **推荐天气**：{guide.recommended_weather}")
            lines.append(f"- **坏天气 Plan B**：{guide.bad_weather_plan_b}")
            lines.append(f"- **光影调度**：{guide.lighting_strategy}")
            lines.append(f"- **色彩与曝光锁定**：{guide.color_and_exposure_lock}")
            lines.append(f"- **器材与架设**：{guide.gear_setup_tips}")
            lines.append("- **🔊 现场必录声音清单（每条录 5 秒干净素材）**：")
            for snd in guide.sound_checklist:
                lines.append(f"  - [ ] {snd}")
            lines.append("")

        if shots:
            lines.append("#### 现场逐镜勾选清单")
            for s in shots:
                badge = "🔴 必拍骨架" if s.priority == "must_have" else "⚪ 弹性补拍"
                pair_note = (
                    f" ｜ 配对转场 `#{s.paired_transition_shot_id}`"
                    if s.paired_transition_shot_id
                    else ""
                )
                lines.append(
                    f"- [ ] **#{s.shot_id}** [{badge}] `{s.shot_size}` · `{s.frame_rate_hint}` · `{s.estimated_duration_sec:.1f}s` · {s.focal_length_hint} · {s.camera_angle}"
                )
                lines.append(f"  - **动作与构图**：{s.visual_action}（构图：{s.composition_guide}）")
                lines.append(f"  - **运镜与架设**：{s.camera_movement}")
                lines.append(
                    f"  - **时刻与光影**：{s.time_and_weather_note} ｜ {s.lighting_and_exposure}"
                )
                if s.human_reaction_or_interaction:
                    lines.append(f"  - **人物情绪/互动**：{s.human_reaction_or_interaction}")
                lines.append(f"  - **台词/旁白**：{s.spoken_or_vo}")
                lines.append(
                    f"  - **声音与转场**：{s.audio_and_sfx} → 出画 `{s.transition_out}`（前后留 `{s.handle_seconds_hint:.0f}s` 余量{pair_note}）"
                )
                lines.append(f"  - **复刻方法论**：{s.style_reference_note}")
            lines.append("")

    # Full Timeline Table
    lines.append("## 四、成片时间轴总览表")
    lines.append(
        "| 镜号 | 优先级 | 地点 | 时长 | 景别/帧率 | 画面与运镜 | 台词/旁白 | 出画转场 |"
    )
    lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
    for s in plan.shots:
        prio = "必拍" if s.priority == "must_have" else "弹性"
        loc_label = loc_name_map.get(s.location_id, s.location_id)
        action = f"{s.visual_action}（{s.camera_movement}）".replace("|", "/")
        vo = s.spoken_or_vo.replace("|", "/")
        lines.append(
            f"| #{s.shot_id} | {prio} | {loc_label} | {s.estimated_duration_sec:.1f}s | {s.shot_size} / {s.frame_rate_hint} | {action} | {vo} | {s.transition_out} |"
        )

    return "\n".join(lines)


def _col_letter(col_idx: int) -> str:
    """Convert 1-based column index to Excel column letter (1 -> A, 27 -> AA)."""
    letters = ""
    while col_idx > 0:
        col_idx, rem = divmod(col_idx - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _build_sheet_xml(rows: list[list[Any]], col_widths: list[float]) -> str:
    cols_xml = "".join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(col_widths, start=1)
    )
    row_xmls: list[str] = []
    for r_idx, row in enumerate(rows, start=1):
        style_id = "1" if r_idx == 1 else "2"
        cells: list[str] = []
        for c_idx, val in enumerate(row, start=1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if isinstance(val, (int, float)) and r_idx > 1:
                cells.append(f'<c r="{ref}" s="{style_id}"><v>{val}</v></c>')
            else:
                text = xml_escape(str(val if val is not None else ""))
                cells.append(
                    f'<c r="{ref}" t="inlineStr" s="{style_id}"><is><t xml:space="preserve">{text}</t></is></c>'
                )
        row_xmls.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<cols>{cols_xml}</cols>"
        f'<sheetData>{"".join(row_xmls)}</sheetData>'
        "</worksheet>"
    )


SHOT_SIZE_BILINGUAL_MAP: dict[str, str] = {
    "ECU": "大特写 (ECU)",
    "XCU": "大特写 (XCU)",
    "CU": "特写 (CU)",
    "MCU": "中近景 (MCU)",
    "MS": "中景 (MS)",
    "MLS": "中全景 (MLS)",
    "FS": "全身景 (FS)",
    "LS": "全景 (LS)",
    "WS": "全景 (WS)",
    "ELS": "大远景 (ELS)",
    "EWS": "大远景 (EWS)",
    "XLS": "大远景 (XLS)",
    "OTS": "过肩镜头 (OTS)",
    "POV": "主观视角 (POV)",
    "TWO-SHOT": "双人镜头 (Two-Shot)",
    "2-SHOT": "双人镜头 (2-Shot)",
    "INSERT": "插入特写 (Insert)",
}


def format_bilingual_shot_size(shot_size: str) -> str:
    """将英文景别代码转换为「中文 (英文)」双语标注，已含中文则原样返回。"""
    raw = (shot_size or "").strip()
    if not raw:
        return ""
    # 若已包含中文字符，避免重复拼接
    if any("\u4e00" <= ch <= "\u9fff" for ch in raw):
        return raw
    upper = raw.upper()
    if upper in SHOT_SIZE_BILINGUAL_MAP:
        return SHOT_SIZE_BILINGUAL_MAP[upper]
    # 处理组合景别，如 "OTS/MCU" 或 "MS -> CU"
    for sep in ("/", "->", "→", "转", "+"):
        if sep in raw:
            parts = [p.strip() for p in raw.split(sep) if p.strip()]
            if len(parts) > 1:
                mapped = [SHOT_SIZE_BILINGUAL_MAP.get(p.upper(), p) for p in parts]
                return f" {sep} ".join(mapped)
    return raw


def render_script_plan_xlsx(
    plan: GeneratedScriptPlan,
    req: ScriptGenerationRequest,
    warnings: list[str] | None = None,
) -> bytes:
    """Render GeneratedScriptPlan into a native multi-sheet Excel (.xlsx) workbook."""
    loc_name_map = {loc.location_id: loc.name for loc in req.locations}
    loc_name_map["TRANSIT"] = "交通 / 场景转场"

    # Sheet 1: Shooting Script Table
    shot_headers = [
        "镜号",
        "优先级",
        "地点",
        "预计时长(s)",
        "景别",
        "帧率",
        "焦段",
        "机位角度",
        "运镜与架设",
        "画面动作",
        "构图指导",
        "人物情绪/互动",
        "台词/旁白",
        "声音与音效",
        "时刻与天气",
        "光线与曝光",
        "出画转场",
        "前后余量(s)",
        "复刻方法论",
    ]
    shot_widths = [8, 10, 18, 12, 16, 10, 14, 14, 22, 30, 24, 22, 28, 22, 18, 24, 14, 12, 26]
    shot_rows: list[list[Any]] = [shot_headers]
    for s in plan.shots:
        shot_rows.append(
            [
                s.shot_id,
                "必拍骨架" if s.priority == "must_have" else "弹性补拍",
                loc_name_map.get(s.location_id, s.location_id),
                round(float(s.estimated_duration_sec), 1),
                format_bilingual_shot_size(s.shot_size),
                s.frame_rate_hint,
                s.focal_length_hint,
                s.camera_angle,
                s.camera_movement,
                s.visual_action,
                s.composition_guide,
                s.human_reaction_or_interaction,
                s.spoken_or_vo,
                s.audio_and_sfx,
                s.time_and_weather_note,
                s.lighting_and_exposure,
                s.transition_out,
                round(float(s.handle_seconds_hint), 1),
                s.style_reference_note,
            ]
        )

    # Sheet 2: Location Shooting Guides
    loc_headers = [
        "地点ID",
        "地点名称",
        "推荐时段与光影策略",
        "色彩与曝光锁定",
        "坏天气 Plan B",
        "5秒必录声音清单",
    ]
    loc_widths = [12, 22, 34, 30, 30, 32]
    loc_rows: list[list[Any]] = [loc_headers]
    for g in plan.location_guides:
        loc_rows.append(
            [
                g.location_id,
                loc_name_map.get(g.location_id, g.location_id),
                g.lighting_strategy,
                g.color_and_exposure_lock,
                g.bad_weather_plan_b,
                "；".join(g.sound_checklist),
            ]
        )

    sheet1_xml = _build_sheet_xml(shot_rows, shot_widths)
    sheet2_xml = _build_sheet_xml(loc_rows, loc_widths)

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets>"
        '<sheet name="分镜脚本表" sheetId="1" r:id="rId1"/>'
        '<sheet name="地点拍摄指南" sheetId="2" r:id="rId2"/>'
        "</sheets>"
        "</workbook>"
    )
    wb_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        "</Relationships>"
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="PingFang SC"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="PingFang SC"/></font>'
        "</fonts>"
        '<fills count="3">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF1F2937"/><bgColor indexed="64"/></patternFill></fill>'
        "</fills>"
        '<borders count="2">'
        "<border><left/><right/><top/><bottom/><diagonal/></border>"
        '<border><left style="thin"><color rgb="FFE5E7EB"/></left><right style="thin"><color rgb="FFE5E7EB"/></right>'
        '<top style="thin"><color rgb="FFE5E7EB"/></top><bottom style="thin"><color rgb="FFE5E7EB"/></bottom><diagonal/></border>'
        "</borders>"
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="3">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">'
        '<alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1">'
        '<alignment vertical="top" wrapText="1"/></xf>'
        "</cellXfs>"
        "</styleSheet>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml)
        zf.writestr("xl/worksheets/sheet2.xml", sheet2_xml)
    return buf.getvalue()
