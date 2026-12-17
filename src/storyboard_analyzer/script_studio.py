from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from .schemas import (
    GeneratedScriptPlan,
    ScriptGenerationRequest,
    ShotSize,
    StoryboardReport,
    StyleFingerprint,
)

PROMPT_TEMPLATE_PATH = Path(__file__).parent / "prompts" / "script_studio.md"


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
    template = PROMPT_TEMPLATE_PATH.read_text(encoding="utf-8")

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


def parse_and_validate_script_plan(
    raw_text: str, req: ScriptGenerationRequest
) -> tuple[GeneratedScriptPlan, list[str]]:
    """Parse LLM JSON output into GeneratedScriptPlan and run hard-constraint checks."""
    cleaned = _extract_json_block(raw_text)
    data: dict[str, Any] = json.loads(cleaned)
    plan = GeneratedScriptPlan.model_validate(data)
    warnings = plan.validate_against_request(req)
    return plan, warnings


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
