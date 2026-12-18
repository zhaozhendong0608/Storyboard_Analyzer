from __future__ import annotations

import io
import json
import zipfile
from typing import Any, Literal

from pydantic import BaseModel, Field

from .script_studio import (
    _build_sheet_xml,
    _extract_json_block,
    _repair_truncated_script_json,
)


class DramaProject(BaseModel):
    """A drama series / short-film project container for multi-episode development."""

    project_id: str = Field(min_length=1)
    name: str = Field(min_length=1, description="项目/系列名称，如：CC的店")
    logline: str = Field(default="", description="系列一句话设定或背景简介")
    recurring_locations: str = Field(
        default="", description="常驻场景设定，如：CC 的店里，一张桌子，三把椅子"
    )
    recurring_characters: str = Field(
        default="", description="常驻人物与关系，如：CC、前婆婆、小姑子、前夫"
    )
    default_camera_setup: str = Field(
        default="单机位多角度补拍", description="默认机位方案"
    )
    default_gear: str = Field(
        default="手机/微单 + 三脚架 + 领夹麦", description="默认可用器材"
    )
    style_reference: str = Field(
        default="", description="视觉风格/参考博主/剪辑节奏要求"
    )
    created_at: str = ""
    updated_at: str = ""


class DramaShot(BaseModel):
    """Single actionable director shot for a drama/dialogue script."""

    shot_id: int = Field(ge=1)
    time_range: str = Field(default="", description="时间段，如 00:00–00:05")
    estimated_duration_sec: float = Field(gt=0)
    scene_block: str = Field(default="", description="所属剧情段落标题")
    camera_setup_group: str = Field(
        default="机位A-主全景",
        description="同机位归组标签，如 机位A-全景主镜头 / 机位B-CC特写 / 机位C-对手反打 / 机位D-桌面道具特写",
    )
    shot_size: str = Field(default="MS", description="景别，如 WS/MS/MCU/CU/ECU/OTS")
    camera_angle_and_movement: str = Field(
        default="平拍固定", description="机位角度与运镜方式"
    )
    visual_and_acting: str = Field(
        default="", description="画面构图、人物动线、微表情与动作调度"
    )
    dialogue: str = Field(
        default="（无台词/静默）", description="原剧本对应台词（不得篡改）"
    )
    audio_and_rhythm: str = Field(
        default="", description="音效/环境声/静默留白秒数与表演节奏提示"
    )
    props_in_frame: list[str] = Field(
        default_factory=list, description="该镜头入画的关键道具"
    )


class DramaContinuitySummary(BaseModel):
    """Continuity bible card extracted from an episode for future sequels."""

    episode_summary: str = Field(default="", description="本集剧情简述（供续集前情提要）")
    ending_hook: str = Field(
        default="", description="结尾留下的悬念/未解冲突/道具定格状态"
    )
    character_states: list[str] = Field(
        default_factory=list, description="各角色在本集结束时的情绪与关系状态"
    )
    key_props_state: list[str] = Field(
        default_factory=list, description="关键道具的最终位置或状态（防续集穿帮）"
    )


class DramaStoryboardPlan(BaseModel):
    """Complete director storyboard plan for a single drama episode."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    episode_title: str = Field(min_length=1)
    target_duration_sec: int = Field(ge=15, default=160)
    total_estimated_sec: float = Field(gt=0)
    cover_copy: str = Field(default="", description="短视频封面文案/钩子标题")
    directing_notes: str = Field(
        default="", description="整体导演阐述、表演节奏、轴线与布光建议"
    )
    camera_setup_order: list[str] = Field(
        default_factory=list,
        description="按机位归组的实拍顺场建议（减少反复挪机位）",
    )
    continuity: DramaContinuitySummary = Field(default_factory=DramaContinuitySummary)
    shots: list[DramaShot] = Field(min_length=1)


def build_drama_storyboard_prompt(
    project: DramaProject,
    episode_label: str,
    episode_title: str,
    raw_script: str,
    target_duration_sec: int,
    camera_setup: str = "",
    gear: str = "",
    extra_notes: str = "",
    previous_episodes: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Build system & user prompts for drama script -> director storyboard generation."""
    system_prompt = (
        "你是拥有十年竖屏短剧、剧情短视频与电影分镜经验的执行导演兼摄影指导。\n"
        "你的任务是将用户提供的【完整剧情剧本】拆解为可直接进组开拍的【导演级逐镜分镜表】，"
        "并提炼供续集使用的【剧情与道具连续性档案】。\n\n"
        "必须遵守以下硬性规则：\n"
        "1. 严禁篡改原剧本的核心台词、人物关系与关键剧情节点；所有台词必须完整落到对应镜头中。\n"
        "2. 严格保留原剧本中的动作提示、道具交互与表演节奏（例如“停两秒”、“钥匙啪地拍在桌上”、“避开视线”等），"
        "并转化为具体的景别、机位、切点与静默留白。\n"
        "3. 为每个镜头标注 `camera_setup_group`（如 `机位A-全景主镜头`、`机位B-CC过肩/特写`、`机位C-婆婆小姑子反打`、`机位D-桌面道具特写`），"
        "以便剧组按机位归组高效实拍、不越轴。\n"
        "4. 如果提供了【前作连续性档案】，必须在导演阐述与画面调度中保持场景、道具与人物状态连贯，绝不穿帮。\n"
        "5. 只输出合法的纯 JSON 对象，不要输出任何 Markdown 代码块以外的解释文字。\n"
    )

    prev_block = ""
    if previous_episodes:
        lines = ["【前作连续性档案（本集为续集，请保持人物/道具/视觉风格连贯）】"]
        for pe in previous_episodes:
            ep_lbl = pe.get("episode_label") or ""
            ep_t = pe.get("episode_title") or ""
            cont = pe.get("continuity") or {}
            lines.append(f"- {ep_lbl}《{ep_t}》")
            if cont.get("episode_summary"):
                lines.append(f"  剧情摘要：{cont['episode_summary']}")
            if cont.get("ending_hook"):
                lines.append(f"  结尾钩子：{cont['ending_hook']}")
            if cont.get("character_states"):
                lines.append(f"  人物状态：{'；'.join(cont['character_states'])}")
            if cont.get("key_props_state"):
                lines.append(f"  道具状态：{'；'.join(cont['key_props_state'])}")
        prev_block = "\n".join(lines) + "\n\n"

    schema_example = {
        "schema_version": "1.0.0",
        "episode_title": episode_title,
        "target_duration_sec": target_duration_sec,
        "total_estimated_sec": float(target_duration_sec),
        "cover_copy": "短视频封面文案",
        "directing_notes": "整体导演阐述：表演节奏把控、180度轴线规划、室内布光与收音建议",
        "camera_setup_order": [
            "1. 机位A-全景主镜头：先通拍一遍建立空间与人物位置",
            "2. 机位B-女主单人/过肩：集中拍完女主所有台词与微表情反应",
        ],
        "continuity": {
            "episode_summary": "一句话概括本集核心剧情",
            "ending_hook": "本集结尾留下的钩子或道具状态",
            "character_states": ["角色A：当前情绪与立场"],
            "key_props_state": ["道具1：最终位置与去向"],
        },
        "shots": [
            {
                "shot_id": 1,
                "time_range": "00:00–00:04",
                "estimated_duration_sec": 4.0,
                "scene_block": "00:00–00:20｜段落名",
                "camera_setup_group": "机位D-桌面道具特写",
                "shot_size": "ECU",
                "camera_angle_and_movement": "俯拍45度固定机位",
                "visual_and_acting": "一串钥匙啪地拍在账本旁的桌面上，金属晃动；前景虚化可见手收回",
                "dialogue": "（无台词/静默）",
                "audio_and_rhythm": "清脆钥匙拍桌声（贴近录干声），直接作为开篇 0 秒钩子",
                "props_in_frame": ["钥匙", "账本"],
            }
        ],
    }

    user_prompt = (
        f"【项目档案】\n"
        f"- 所属系列：{project.name}\n"
        f"- 集数与标题：{episode_label}《{episode_title}》\n"
        f"- 目标时长：约 {target_duration_sec} 秒\n"
        f"- 常驻场景：{project.recurring_locations or '以剧本为准'}\n"
        f"- 常驻人物：{project.recurring_characters or '以剧本为准'}\n"
        f"- 机位方案：{camera_setup or project.default_camera_setup}\n"
        f"- 可用器材：{gear or project.default_gear}\n"
        f"- 风格参考：{project.style_reference or '克制写实、强情绪张力、节奏紧凑'}\n"
        f"{f'- 额外导演要求：{extra_notes}' if extra_notes.strip() else ''}\n\n"
        f"{prev_block}"
        f"【完整原剧本】\n"
        f"{raw_script.strip()}\n\n"
        f"请严格按照以下 JSON Schema 输出完整逐镜分镜（覆盖全片从头到尾所有段落，镜头时长之和接近 {target_duration_sec} 秒）：\n"
        f"{json.dumps(schema_example, ensure_ascii=False, indent=2)}"
    )
    return system_prompt, user_prompt


def parse_and_validate_drama_plan(raw_text: str) -> tuple[DramaStoryboardPlan, list[str]]:
    """Parse raw LLM JSON output into a validated DramaStoryboardPlan with truncation repair."""
    cleaned = _extract_json_block(raw_text)
    warnings: list[str] = []
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        data, repaired = _repair_truncated_script_json(cleaned)
        if repaired:
            warnings.append("检测到模型输出被截断，已自动抢救并补全合法 JSON 结构。")

    # Normalize total_estimated_sec if missing or invalid
    shots = data.get("shots") or []
    if shots and not data.get("total_estimated_sec"):
        data["total_estimated_sec"] = round(
            sum(float(s.get("estimated_duration_sec") or 3.0) for s in shots), 1
        )
    if not data.get("episode_title"):
        data["episode_title"] = "未命名分集"

    plan = DramaStoryboardPlan.model_validate(data)
    return plan, warnings


def render_drama_plan_markdown(
    plan: DramaStoryboardPlan,
    project_name: str,
    episode_label: str,
    warnings: list[str] | None = None,
) -> str:
    """Render a DramaStoryboardPlan into a readable director's shooting handbook Markdown."""
    lines: list[str] = [
        f"# 🎬 {project_name} · {episode_label}《{plan.episode_title}》导演分镜手册",
        "",
        f"> **目标时长**：{plan.target_duration_sec}s ｜ **预估总时长**：{plan.total_estimated_sec:.1f}s ｜ **总镜数**：{len(plan.shots)} 镜",
        "",
    ]
    if warnings:
        lines.append("> ⚠️ **校验提示**：" + "；".join(warnings))
        lines.append("")

    if plan.cover_copy:
        lines.extend(["## 1. 封面文案 / 爆款钩子", "", f"> {plan.cover_copy}", ""])

    if plan.directing_notes:
        lines.extend(["## 2. 导演阐述与表演节奏", "", plan.directing_notes, ""])

    if plan.camera_setup_order:
        lines.append("## 3. 同机位归组实拍顺序（省时防越轴）")
        lines.append("")
        for item in plan.camera_setup_order:
            lines.append(f"- {item}")
        lines.append("")

    lines.append("## 4. 逐镜导演分镜表")
    lines.append("")
    lines.append(
        "| 镜号 | 时间段 | 时长 | 机位组 | 景别 | 角度与运镜 | 画面调度与微表情 | 对应台词 | 音效与表演节奏 |"
    )
    lines.append("| :---: | :---: | :---: | :--- | :---: | :--- | :--- | :--- | :--- |")
    for s in plan.shots:
        def _esc(val: str) -> str:
            return (val or "").replace("\n", "<br/>").replace("|", "｜").strip()

        lines.append(
            f"| #{s.shot_id} | {_esc(s.time_range)} | {s.estimated_duration_sec:.1f}s | "
            f"{_esc(s.camera_setup_group)} | `{_esc(s.shot_size)}` | {_esc(s.camera_angle_and_movement)} | "
            f"{_esc(s.visual_and_acting)} | {_esc(s.dialogue)} | {_esc(s.audio_and_rhythm)} |"
        )
    lines.append("")

    # Continuity card for sequels
    cont = plan.continuity
    lines.extend(
        [
            "## 5. 续集连续性档案（防穿帮备忘）",
            "",
            f"- **本集剧情摘要**：{cont.episode_summary or '—'}",
            f"- **结尾悬念 / 钩子**：{cont.ending_hook or '—'}",
            f"- **人物状态**：{'；'.join(cont.character_states) if cont.character_states else '—'}",
            f"- **关键道具去向**：{'；'.join(cont.key_props_state) if cont.key_props_state else '—'}",
            "",
        ]
    )
    return "\n".join(lines)


def render_drama_plan_xlsx(
    plan: DramaStoryboardPlan,
    project_name: str,
    episode_label: str,
) -> bytes:
    """Export DramaStoryboardPlan to a 2-sheet native .xlsx workbook."""
    sheet1_rows: list[list[Any]] = [
        [
            "镜号",
            "时间段",
            "时长(秒)",
            "剧情段落",
            "机位归组",
            "景别",
            "角度与运镜",
            "画面调度与微表情",
            "对应台词",
            "音效与表演节奏",
            "入画道具",
        ]
    ]
    for s in plan.shots:
        sheet1_rows.append(
            [
                s.shot_id,
                s.time_range,
                round(s.estimated_duration_sec, 1),
                s.scene_block,
                s.camera_setup_group,
                s.shot_size,
                s.camera_angle_and_movement,
                s.visual_and_acting,
                s.dialogue,
                s.audio_and_rhythm,
                "、".join(s.props_in_frame),
            ]
        )

    sheet2_rows: list[list[Any]] = [
        ["项目 / 集数", f"{project_name} · {episode_label}《{plan.episode_title}》"],
        ["封面文案", plan.cover_copy],
        ["导演阐述", plan.directing_notes],
        ["", ""],
        ["同机位归组实拍顺序", ""],
    ]
    for step in plan.camera_setup_order:
        sheet2_rows.append(["顺场建议", step])
    sheet2_rows.extend(
        [
            ["", ""],
            ["续集连续性档案", ""],
            ["本集剧情摘要", plan.continuity.episode_summary],
            ["结尾钩子", plan.continuity.ending_hook],
            ["人物状态", "；".join(plan.continuity.character_states)],
            ["关键道具去向", "；".join(plan.continuity.key_props_state)],
        ]
    )

    sheet1_xml = _build_sheet_xml(
        sheet1_rows, [8, 14, 10, 24, 18, 10, 20, 36, 36, 30, 18]
    )
    sheet2_xml = _build_sheet_xml(sheet2_rows, [22, 72])

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            "<sheets>"
            '<sheet name="导演分镜表" sheetId="1" r:id="rId1"/>'
            '<sheet name="机位顺场与续集档案" sheetId="2" r:id="rId2"/>'
            "</sheets></workbook>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/styles.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="2">'
            '<font><sz val="11"/><name val="Arial"/></font>'
            '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Arial"/></font>'
            "</fonts>"
            '<fills count="3">'
            '<fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FF1F2937"/></patternFill></fill>'
            "</fills>"
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="2">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"><alignment vertical="top" wrapText="1"/></xf>'
            '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0"><alignment vertical="center" wrapText="1"/></xf>'
            "</cellXfs>"
            "</styleSheet>",
        )
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml)
        zf.writestr("xl/worksheets/sheet2.xml", sheet2_xml)
    return buf.getvalue()


def build_sequel_ideas_prompt(
    project: DramaProject,
    prev_episode: dict[str, Any],
    next_episode_label: str,
    user_hint: str = "",
) -> tuple[str, str]:
    """Build prompts for brainstorming 3 distinct sequel directions as a master screenwriter."""
    system_prompt = (
        "你是顶级短视频剧情编剧大师，擅长强情绪张力、克制写实、高完播率与强反转的现实向短剧。\n"
        "请基于上一集的剧情、结尾钩子与道具状态，为下一集构思 3 个截然不同的续集走向：\n"
        "1. 方向一：悬念/道具反转线（直接接住上一集留下的关键道具或未解谜团）\n"
        "2. 方向二：人物关系升级/情感拉扯线（深挖角色内心或新旧账碰撞）\n"
        "3. 方向三：爽感破局/意外访客线（引入新筹码或打破僵局的强反转）\n\n"
        "严格只输出合法的纯 JSON 对象，格式如下：\n"
        '{"ideas": [{"angle": "悬念反转线", "title": "本集标题（不带书名号）", '
        '"core_conflict": "核心冲突与看点（1-2句）", "summary": "剧情梗概（80-120字）", '
        '"ending_hook": "本集结尾留下的新钩子（1句）"}]}\n'
    )

    plan = prev_episode.get("plan") or {}
    cont = plan.get("continuity") or {}
    prev_lbl = prev_episode.get("episode_label") or "EP01"
    prev_title = prev_episode.get("episode_title") or ""

    user_prompt = (
        f"【项目设定】\n"
        f"- 系列名：{project.name}\n"
        f"- 常驻场景：{project.recurring_locations or '延续前作'}\n"
        f"- 常驻人物：{project.recurring_characters or '延续前作'}\n"
        f"- 风格定位：{project.style_reference or '克制写实、强潜台词、生活流高张力'}\n\n"
        f"【上一集回顾：{prev_lbl}《{prev_title}》】\n"
        f"- 剧情摘要：{cont.get('episode_summary') or '见原剧本'}\n"
        f"- 结尾钩子：{cont.get('ending_hook') or '见原剧本结尾'}\n"
        f"- 人物状态：{'；'.join(cont.get('character_states') or []) or '见原剧本'}\n"
        f"- 关键道具去向：{'；'.join(cont.get('key_props_state') or []) or '见原剧本'}\n"
        f"- 上一集原剧本节选：\n{(prev_episode.get('raw_script') or '')[:1500]}\n\n"
        f"{f'【创作者本集想法/倾向】{user_hint.strip()}' if user_hint.strip() else ''}\n"
        f"请为 {next_episode_label} 输出 3 个高质量续集脑洞（纯 JSON）："
    )
    return system_prompt, user_prompt


def build_sequel_script_prompt(
    project: DramaProject,
    prev_episode: dict[str, Any],
    next_episode_label: str,
    target_duration_sec: int = 160,
    user_idea: str = "",
) -> tuple[str, str]:
    """Build prompts for writing a full ready-to-shoot sequel script matching the user's format."""
    system_prompt = (
        "你是顶级竖屏短剧编剧大师，擅长写台词犀利、潜台词丰富、生活流克制却极具情绪爆发力的短片剧本。\n"
        "请直接写出下一集的【完整实拍剧本】，严格遵循以下排版格式：\n"
        "《本集标题》\n"
        "时长 约 X 分 Y 秒\n"
        "场景 ...\n"
        "道具 ...\n"
        "出镜 ...\n\n"
        "（一段 2-3 行的前情与本集引子）\n\n"
        "00:00–00:25｜段落小标题\n"
        "【动作/微表情/道具提示】\n"
        "角色名（状态提示）\n"
        "台词内容\n\n"
        "...\n"
        "切黑。\n\n"
        "抖音封面文案\n"
        "...\n\n"
        "表演节奏\n"
        "（2-3 句核心表演与停顿节奏指导）\n\n"
        "要求：\n"
        "1. 严密承接上一集的道具、人物关系与结尾钩子，绝不穿帮。\n"
        "2. 场景尽量复用项目常驻场景，保持低成本可实拍。\n"
        "3. 台词简短有力、留白克制，不要说教、不要狗血大喊大叫，靠潜台词与停顿制造张力。\n"
        "4. 直接输出纯剧本文本，不要加多余的寒暄解释。"
    )

    plan = prev_episode.get("plan") or {}
    cont = plan.get("continuity") or {}
    prev_lbl = prev_episode.get("episode_label") or "EP01"
    prev_title = prev_episode.get("episode_title") or ""
    mins, secs = divmod(max(30, target_duration_sec), 60)

    user_prompt = (
        f"【项目档案】\n"
        f"- 系列名：{project.name}\n"
        f"- 集数：{next_episode_label}（目标时长约 {mins} 分 {secs} 秒）\n"
        f"- 常驻场景：{project.recurring_locations or '延续前作'}\n"
        f"- 常驻人物：{project.recurring_characters or '延续前作'}\n"
        f"- 风格定位：{project.style_reference or '克制写实、强潜台词'}\n\n"
        f"【上一集回顾：{prev_lbl}《{prev_title}》】\n"
        f"- 剧情摘要：{cont.get('episode_summary') or ''}\n"
        f"- 结尾钩子：{cont.get('ending_hook') or ''}\n"
        f"- 人物状态：{'；'.join(cont.get('character_states') or [])}\n"
        f"- 关键道具去向：{'；'.join(cont.get('key_props_state') or [])}\n"
        f"- 上一集原剧本参考：\n{(prev_episode.get('raw_script') or '')[:1800]}\n\n"
        f"【本集剧情方向 / 创作者要求】\n"
        f"{user_idea.strip() or '请自由发挥，紧接上一集结尾钩子写出最具张力和反转的续集。'}\n\n"
        f"请直接输出 {next_episode_label} 的完整剧本："
    )
    return system_prompt, user_prompt
