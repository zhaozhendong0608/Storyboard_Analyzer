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
    format_bilingual_shot_size,
)


class DramaCharacterProfile(BaseModel):
    """剧集出镜人物档案（性格、立场、关系与说话风格）。"""

    name: str = Field(min_length=1, description="角色姓名")
    role: str = Field(default="配角", description="角色定位，如 主角 / 反派 / 关键配角")
    personality: str = Field(default="", description="性格特征、深层缺陷或隐藏秘密")
    stance: str = Field(default="", description="阵营立场与核心动机")
    relationships: str = Field(default="", description="与其他主要角色的关系网")
    speaking_style: str = Field(default="", description="说话风格、口癖或潜台词习惯")


class DramaEpisodeOutline(BaseModel):
    """全剧分集大纲卡片（支持每集独立设置目标时长与悬念钩子）。"""

    episode_number: int = Field(ge=1, description="集号（从 1 开始）")
    title: str = Field(min_length=1, description="本集标题")
    target_duration_sec: int = Field(ge=15, default=120, description="本集目标时长（秒）")
    characters: list[str] = Field(default_factory=list, description="本集出场人物名单")
    summary: str = Field(default="", description="本集核心剧情梗概与关键冲突节点")
    ending_hook: str = Field(default="", description="本集结尾悬念/反转钩子")


class DramaProject(BaseModel):
    """多集剧情/短剧项目容器，承载剧集圣经、人物关系与分集大纲。"""

    project_id: str = Field(min_length=1)
    name: str = Field(min_length=1, description="项目/系列名称，如：CC的店")
    logline: str = Field(default="", description="系列一句话设定或背景简介")
    genre_and_tone: str = Field(
        default="", description="题材类型与情绪基调，如：现代都市悬疑反转 / 轻喜剧"
    )
    world_and_environment: str = Field(
        default="", description="时代背景、空间环境氛围与实拍制作约束"
    )
    core_conflict_and_rules: str = Field(
        default="", description="全剧核心冲突、节奏钩子要求与创作红线/禁区"
    )
    recurring_locations: str = Field(
        default="", description="常驻场景设定，如：CC 的店里，一张桌子，三把椅子"
    )
    recurring_characters: str = Field(
        default="", description="常驻人物与关系简述，如：CC、前婆婆、小姑子、前夫"
    )
    characters: list[DramaCharacterProfile] = Field(
        default_factory=list, description="结构化出镜人物表（含主角/性格/立场/关系）"
    )
    episode_outlines: list[DramaEpisodeOutline] = Field(
        default_factory=list, description="全剧分集大纲列表（含每集独立时长设置）"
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
    speaker: str = Field(
        default="", description="本镜主要说话或表演的角色名（如 CC / 婆婆 / 无台词）"
    )
    acting_cue: str = Field(
        default="", description="给演员看的纯表演提示（情绪、潜台词、动作与停顿秒数，不含摄影术语）"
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
    actor_briefs: list[str] = Field(
        default_factory=list,
        description="各角色本集表演基调与潜台词提示（给演员看的纯表演指导）",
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
    task_mode: str = "drama",
    task_meta: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """根据任务类型（通用分镜 / 知识讲解 / 招生宣传 / AI 动画素材）构建专属系统提示词与用户提示词。"""
    mode = (task_mode or "drama").strip().lower()
    meta = task_meta or {}

    if mode == "knowledge":
        system_prompt = (
            "你是拥有十年中小学与成人知识短视频教学经验的课程编导与口播教练。\n"
            "你的任务是将老师提供的知识点与教学要求，拆解为可直接照着录制的【分段教学录制清单】。\n\n"
            "必须遵守以下硬性规则：\n"
            "1. 严格遵循「问题引入 → 演示/板书 → 解释原理 → 自测题（含标准答案）」四段结构。\n"
            "2. `dialogue` 必须是老师可以直接张口朗读的纯口播稿，保留分数、单位、公式、停顿与自然换行，严禁混入镜号或机位词。\n"
            "3. `visual_and_acting` 明确写出画面显示什么（板书内容、画图步骤或课件操作）；`acting_cue` 写出老师的演示与操作提示。\n"
            "4. 自测题的标准答案请清晰标注在最后一个镜头的 `acting_cue` 或 `audio_and_rhythm` 中，方便老师单独核对。\n"
            "5. 只输出合法的纯 JSON 对象，不要输出任何 Markdown 代码块以外的解释文字。\n"
        )
    elif mode == "enrollment":
        system_prompt = (
            "你是严谨、真诚的教育课程短视频编导。\n"
            "你的任务是将老师提供的真实课程信息，拆解为【招生介绍分段录制清单】。\n\n"
            "必须遵守以下硬性规则：\n"
            "1. 严格遵循「家长的问题 → 真实课堂示范 → 适合谁 → 下一步行动」四段结构。\n"
            "2. 严禁凭空编造课程价格、名额限制、提分承诺、学生成绩案例或未提供的联系方式；只使用用户明确确认的事实。\n"
            "3. 如用户未提供某些可选事实（如价格或开班时间），在正文口播中自然省略，不要编造占位假数据。\n"
            "4. `dialogue` 为老师可直接朗读的纯口播稿，`visual_and_acting` 为真实课堂演示画面。\n"
            "5. 只输出合法的纯 JSON 对象，不要输出任何 Markdown 代码块以外的解释文字。\n"
        )
    elif mode == "animation":
        system_prompt = (
            "你是专业的 AI 动画分镜师与提示词导演（熟悉可灵、即梦、Runway、Midjourney 等外部生成工具）。\n"
            "你的任务是将故事与固定角色设定拆解为【可直接复制给外部 AI 工具的逐镜素材清单】。\n\n"
            "必须遵守以下硬性规则：\n"
            "1. 每一镜的 `visual_and_acting` 必须写成完整的「首帧画面提示词」，**完整包含主角固定外观、颜色、固定道具与环境约束，严禁写“同上”或省略外观**。\n"
            "2. 每一镜的 `camera_angle_and_movement` 必须写成清晰的「运动与动作提示词」（包含镜头运动与主体动作）。\n"
            "3. 每一镜的 `acting_cue` 必须明确写出「本镜结束状态」，并与下一镜首帧严格衔接、不穿帮。\n"
            "4. `dialogue` 写本镜旁白或角色配音，`audio_and_rhythm` 写音效与情绪节奏。\n"
            "5. 只输出合法的纯 JSON 对象，不要输出任何 Markdown 代码块以外的解释文字。\n"
        )
    elif mode == "simple_shoot":
        system_prompt = (
            "你是顶级的短视频/Vlog「逆向拆解与风格迁移」导演。\n"
            "你的核心任务不是把用户的文案按顺序切碎，而是：**以【参考片视听基因报告】为结构骨架，将用户的【新主题/地点/时长/文案】逆向重构为一部同款高级感、同款节奏的逐镜拍摄脚本**。\n\n"
            "必须严格遵守以下硬性规则：\n"
            "1. **以参考片结构为第一骨架（逆向重构，禁止平铺直叙）**：\n"
            "   - 如果提供了参考片拆解报告，必须**逐幕复刻**它的叙事演进脉络（例如参考片开场是「黄金钩子：高能快剪混剪」，新脚本的第1~4镜就必须是新主题最高能的画面快剪，绝不能老老实实从“在机场推箱子自我介绍”平铺开始！）。\n"
            "   - 允许且鼓励**打乱、重组、润色**用户的原始文案，使其完美贴合参考片的每一幕节奏；`scene_block` 必须明确标出对应的幕次与功能（如 `00:00–00:12｜第一幕：黄金钩子（高能快剪）`）。\n"
            "2. **真实快慢节奏与呼吸感（彻底告别流水账）**：\n"
            "   - 严禁每镜都 6~9 秒且每镜都有台词！全片必须有明显的**快慢节奏反差**：黄金钩子/转场混剪段落用 1.5~3 秒短镜快切，情绪沉淀/风景氛围段落用 4~7 秒舒缓镜头。\n"
            "   - 全片至少 **30% 以上的镜头为纯氛围空镜、细节特写或动作转场**（这些镜头的 `dialogue` 必须留空字符串 `\"\"`，靠画面、环境音与 BGM 叙事）。\n"
            "3. **复刻参考片的运镜、转场与声音设计**：\n"
            "   - 把参考片报告里的景别组合、第一视角代入、动作匹配/遮挡转场、BGM情绪分区与音画避让，具体落实到每一镜的 `camera_angle_and_movement`、`visual_and_acting` 和 `audio_and_rhythm` 中。\n"
            "   - 用普通人拿手机就能直接拍的大白话写清：手机怎么拿/放多高/怎么动、主体动作起止、以及与下一镜的衔接方式（拒绝剧组黑话，也拒绝“拍风景”“人物笑”这类空话）。\n"
            "4. **BGM 与声音打点**：第 1 镜的 `audio_and_rhythm` 必须写明【整体BGM情绪分区方案】（参考片有几个音乐阶段就对应规划几个阶段），其余每镜写清环境干声、卡点音效或音画避让提示。\n"
            "5. `camera_setup_group` 用拍摄场景/拍法分组（如 `手持第一视角`、`高能快剪素材组`、`固定桌面特写`、`环境空镜组`），方便同场景集中拍完。\n"
            "6. 只输出合法的纯 JSON 对象，不要输出任何 Markdown 代码块以外的解释文字。\n"
        )
    else:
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
            "4. 为每个镜头额外填写 `speaker`（本镜主要说话/表演角色名）与 `acting_cue`（纯给演员看的情绪、微表情、动作与停顿提示，严禁出现景别/运镜/布光等摄影术语），并在顶层填写 `actor_briefs`（各角色本集表演基调），以便一键生成演员走戏本。\n"
            "5. 如果提供了【前作连续性档案】，必须在导演阐述与画面调度中保持场景、道具与人物状态连贯，绝不穿帮。\n"
            "6. 只输出合法的纯 JSON 对象，不要输出任何 Markdown 代码块以外的解释文字。\n"
        )

    if meta:
        meta_lines = [f"- {k}：{v}" for k, v in meta.items() if str(v or "").strip()]
        if meta_lines:
            extra_notes = (extra_notes + "\n【本次任务结构化参数】\n" + "\n".join(meta_lines)).strip()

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

    if mode == "simple_shoot":
        schema_example = {
            "schema_version": "1.0.0",
            "episode_title": episode_title,
            "target_duration_sec": target_duration_sec,
            "total_estimated_sec": float(target_duration_sec),
            "cover_copy": "高点击率短视频封面标题（12字以内）",
            "directing_notes": "整体拍摄思路：如何复刻参考片的叙事结构、空镜与人物比例、光线利用与自然收音建议",
            "actor_briefs": [
                "出镜人：保持自然松弛状态，像跟朋友聊天一样说话，多与环境/食物互动，减少死盯镜头",
            ],
            "camera_setup_order": [
                "1. 环境空镜与细节特写组：先集中拍完建筑、风景、食物与手部特写，垫足氛围素材",
                "2. 人物互动与口播组：结合走路、落座、体验动作自然说出核心台词",
            ],
            "continuity": {
                "episode_summary": "一句话概括本片核心看点与情绪弧线",
                "ending_hook": "结尾留白或互动引导",
                "character_states": ["出镜人：整体穿搭与情绪基调"],
                "key_props_state": ["核心道具/美食/场景元素"],
            },
            "shots": [
                {
                    "shot_id": 1,
                    "time_range": "00:00–00:03",
                    "estimated_duration_sec": 3.0,
                    "scene_block": "00:00–00:08｜黄金钩子开场",
                    "camera_setup_group": "手持第一视角",
                    "shot_size": "ECU",
                    "camera_angle_and_movement": "手机贴近桌面15cm低角度缓慢前推，从虚焦拉到实焦",
                    "visual_and_acting": "热气腾腾的特色美食占满画面下三分之二，筷子夹起拉丝特写，背景虚化露出热闹街头灯火，顺势上扬切入下一镜",
                    "speaker": "旁白",
                    "acting_cue": "夹起动作放慢半拍，让热气和质感先抓住观众眼球",
                    "dialogue": "来这儿如果不吃这一口，真的算白跑一趟！",
                    "audio_and_rhythm": "【整体BGM推荐：轻快明朗的Acoustic/Indie Pop，开场前3秒用高能鼓点引入，口播时BGM自动压低（音画避让），结尾切温暖舒缓旋律】保留滋滋油声作为0秒听觉钩子",
                    "props_in_frame": ["特色美食", "筷子"],
                }
            ],
        }
    else:
        schema_example = {
            "schema_version": "1.0.0",
            "episode_title": episode_title,
            "target_duration_sec": target_duration_sec,
            "total_estimated_sec": float(target_duration_sec),
            "cover_copy": "短视频封面文案",
            "directing_notes": "整体导演阐述：表演节奏把控、180度轴线规划、室内布光与收音建议",
            "actor_briefs": [
                "角色A：全程克制冷静，压住火气，重点用停顿和眼神给压迫感",
                "角色B：先理直气壮后心虚闪躲，语速偏快",
            ],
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
                    "camera_angle_and_movement": "手机俯拍45度固定，离桌面约30cm，高度齐胸俯视",
                    "visual_and_acting": "人物站在桌前不入镜，一串钥匙啪地拍在账本旁的桌面上，金属晃动后手干脆收回",
                    "speaker": "角色A",
                    "acting_cue": "干脆利落把钥匙拍在桌上，不看对方，拍完停顿2秒制造压迫感",
                    "dialogue": "（无台词/静默）",
                    "audio_and_rhythm": "保留清脆钥匙拍桌干声，周围保持安静，直接作为开篇 0 秒钩子",
                    "props_in_frame": ["钥匙", "账本"],
                }
            ],
        }

    # 组装结构化剧集圣经与出镜人物档案（如有）
    bible_lines: list[str] = []
    if project.genre_and_tone.strip():
        bible_lines.append(f"- 题材与基调：{project.genre_and_tone.strip()}")
    if project.world_and_environment.strip():
        bible_lines.append(f"- 环境与制作约束：{project.world_and_environment.strip()}")
    if project.core_conflict_and_rules.strip():
        bible_lines.append(f"- 核心冲突与创作禁区：{project.core_conflict_and_rules.strip()}")
    if project.characters:
        bible_lines.append("- 结构化出镜人物档案（分镜调度与表演提示必须贴合人物性格、立场与说话风格）：")
        for c in project.characters:
            parts = [f"【{c.name}（{c.role or '配角'}）】"]
            if c.personality:
                parts.append(f"性格：{c.personality}")
            if c.stance:
                parts.append(f"立场/动机：{c.stance}")
            if c.relationships:
                parts.append(f"关系：{c.relationships}")
            if c.speaking_style:
                parts.append(f"台词风格：{c.speaking_style}")
            bible_lines.append("  * " + "；".join(parts))
    bible_block = ("\n".join(bible_lines) + "\n") if bible_lines else ""

    if mode == "simple_shoot":
        ref_block = (
            f"【参考片视听基因与拍摄要求（最高优先级，必须逐项落实到分镜结构、景别节奏、运镜转场与BGM设计中）】\n"
            f"{extra_notes.strip()}\n\n"
            if extra_notes.strip()
            else ""
        )
        user_prompt = (
            f"【拍摄任务信息】\n"
            f"- 作品标题：《{episode_title}》\n"
            f"- 目标时长：约 {target_duration_sec} 秒\n"
            f"- 拍摄条件：{camera_setup or project.default_camera_setup}\n"
            f"- 可用器材：{gear or project.default_gear}\n"
            f"- 风格基调：{project.style_reference or '以参考片视听基因与用户拍摄要求为准（自然有呼吸感、强代入感）'}\n\n"
            f"{ref_block}"
            f"{prev_block}"
            f"【待拍摄文案 / 内容素材】\n"
            f"{raw_script.strip()}\n\n"
            f"请严格按照以下 JSON Schema 输出完整逐镜拍摄清单（覆盖全片从头到尾所有段落，镜头时长之和接近 {target_duration_sec} 秒）：\n"
            f"{json.dumps(schema_example, ensure_ascii=False, indent=2)}"
        )
    else:
        user_prompt = (
            f"【项目档案】\n"
            f"- 所属系列：{project.name}\n"
            f"- 集数与标题：{episode_label}《{episode_title}》\n"
            f"- 目标时长：约 {target_duration_sec} 秒\n"
            f"- 常驻场景：{project.recurring_locations or '以剧本为准'}\n"
            f"- 常驻人物：{project.recurring_characters or '以剧本为准'}\n"
            f"{bible_block}"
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


def _fmt_precise_tc(sec: float) -> str:
    """将秒数格式化为带 0.1 秒精度的连续时间码（整秒省略小数，半秒保留 .5）。"""
    val = max(0.0, round(float(sec), 1))
    mins = int(val // 60)
    rem = round(val - mins * 60, 1)
    if abs(rem - round(rem)) < 1e-6:
        return f"{mins:02d}:{int(round(rem)):02d}"
    return f"{mins:02d}:{rem:04.1f}"


def parse_and_validate_drama_plan(raw_text: str) -> tuple[DramaStoryboardPlan, list[str]]:
    """解析并校验大模型输出的分镜 JSON，强制按有效镜头累加总时长、去重镜号并规范连续时间码。"""
    cleaned = _extract_json_block(raw_text)
    warnings: list[str] = []
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        data, repaired = _repair_truncated_script_json(cleaned)
        if repaired:
            warnings.append("检测到模型输出被截断，已自动抢救并补全合法 JSON 结构。")

    shots = data.get("shots") or []
    # 1. 校验唯一镜号（重复镜号在首次落盘前无损顺延重编号）
    seen_ids: set[int] = set()
    next_id = 1
    cursor = 0.0
    for s in shots:
        if not isinstance(s, dict):
            continue
        raw_id = s.get("shot_id")
        try:
            sid = int(raw_id)
        except Exception:
            sid = next_id
        if sid <= 0 or sid in seen_ids:
            while next_id in seen_ids:
                next_id += 1
            if sid in seen_ids:
                warnings.append(f"检测到重复镜号 #{sid}，已自动顺延修正为 #{next_id}。")
            sid = next_id
        s["shot_id"] = sid
        seen_ids.add(sid)
        next_id = max(next_id, sid + 1)

        dur = float(s.get("estimated_duration_sec") or 3.0)
        if dur <= 0:
            dur = 3.0
        dur = round(dur, 1)
        s["estimated_duration_sec"] = dur
        s["time_range"] = f"{_fmt_precise_tc(cursor)}-{_fmt_precise_tc(cursor + dur)}"
        cursor = round(cursor + dur, 1)

    # 2. 始终以有效镜头累加作为真实预估总时长，不信任模型误报值
    if shots:
        data["total_estimated_sec"] = round(cursor, 1)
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
            f"{_esc(s.camera_setup_group)} | `{_esc(format_bilingual_shot_size(s.shot_size))}` | {_esc(s.camera_angle_and_movement)} | "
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
                format_bilingual_shot_size(s.shot_size),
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
        sheet1_rows, [8, 14, 10, 24, 18, 16, 20, 36, 36, 30, 18]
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


def _register_chinese_pdf_font() -> str:
    """注册中文字体（优先使用 macOS 系统黑体，兜底使用 ReportLab 内置 STSong-Light）。"""
    from pathlib import Path
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont

    font_name = "FrameMindCJK"
    if font_name in pdfmetrics.getRegisteredFontNames():
        return font_name

    candidates = [
        ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
        ("/Library/Fonts/Arial Unicode.ttf", None),
        ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", None),
    ]
    for path_str, subfont_idx in candidates:
        p = Path(path_str)
        if p.is_file():
            try:
                if subfont_idx is not None:
                    pdfmetrics.registerFont(TTFont(font_name, str(p), subfontIndex=subfont_idx))
                else:
                    pdfmetrics.registerFont(TTFont(font_name, str(p)))
                return font_name
            except Exception:
                continue

    cid_name = "STSong-Light"
    if cid_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont(cid_name))
    return cid_name


def _entry_belongs_to_actor(entry: str, target: str) -> bool:
    """精确判断一条角色提示是否属于目标角色，避免同名前缀误命中（如 店主 vs 店主妈妈）。"""
    txt = str(entry or "").strip()
    if not txt or not target:
        return False
    # 常见格式：'店主：...' / '店主: ...' / '【店主】...' / '【店主（主角）】...' / '店主（...'
    prefixes = (
        f"{target}：",
        f"{target}:",
        f"{target}（",
        f"{target}(",
        f"{target} ",
        f"【{target}】",
        f"【{target}（",
        f"【{target}(",
    )
    if txt == target or txt.startswith(prefixes):
        return True
    return False


def filter_plan_for_actor(plan: DramaStoryboardPlan, actor_name: str = "") -> DramaStoryboardPlan:
    """按单个角色筛选演员台本，仅保留该角色台词、专属表演提示及必要公共动作提示，不修改原分镜。"""
    target = (actor_name or "").strip()
    if not target:
        return plan

    filtered_shots = []
    for s in plan.shots:
        sp = _infer_shot_speaker(s).strip()
        is_silent = _is_silent_dialogue(s.dialogue)
        if sp == target:
            filtered_shots.append(s.model_copy(deep=True))
        elif is_silent and sp in ("", "动作", "动作/旁白", "无台词", "旁白", "全员"):
            filtered_shots.append(s.model_copy(deep=True))

    filtered_briefs = [b for b in (plan.actor_briefs or []) if _entry_belongs_to_actor(b, target)]
    # 同步过滤 continuity.character_states，防止 actor_briefs 为空时兜底带出他人私有提示
    new_continuity = plan.continuity.model_copy(
        deep=True,
        update={
            "character_states": [
                st for st in (plan.continuity.character_states or []) if _entry_belongs_to_actor(st, target)
            ]
        },
    )
    total_sec = sum(float(s.estimated_duration_sec or 0) for s in filtered_shots)
    return plan.model_copy(
        deep=True,
        update={
            "shots": filtered_shots,
            "actor_briefs": filtered_briefs,
            "continuity": new_continuity,
            "total_estimated_sec": total_sec,
        },
    )


def render_actor_script_pdf(
    plan: DramaStoryboardPlan,
    project_name: str,
    episode_label: str,
    actor_name: str = "",
    version_label: str = "",
) -> bytes:
    """直接生成演员专属走戏本 PDF（.pdf），排版清爽、大字号台词、无摄影术语。"""
    plan = filter_plan_for_actor(plan, actor_name)
    import html as _html
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        KeepTogether,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    def _e(val: str) -> str:
        return _html.escape(str(val or "")).replace("\n", "<br/>")

    font_name = _register_chinese_pdf_font()

    teal = colors.HexColor("#0F766E")
    teal_bg = colors.HexColor("#F0FDFA")
    slate_dark = colors.HexColor("#0F172A")
    slate_muted = colors.HexColor("#475569")
    slate_bg = colors.HexColor("#F8FAFC")
    scene_bg = colors.HexColor("#E2E8F0")
    border_col = colors.HexColor("#CBD5E1")

    s_title = ParagraphStyle(
        "ActorTitle", fontName=font_name, fontSize=18, leading=24, textColor=slate_dark, spaceAfter=4
    )
    s_sub = ParagraphStyle(
        "ActorSub", fontName=font_name, fontSize=9.5, leading=14, textColor=slate_muted, spaceAfter=10
    )
    s_h2 = ParagraphStyle(
        "ActorH2", fontName=font_name, fontSize=11.5, leading=16, textColor=teal, spaceAfter=4
    )
    s_body = ParagraphStyle(
        "ActorBody", fontName=font_name, fontSize=10, leading=15, textColor=slate_dark
    )
    s_scene = ParagraphStyle(
        "ActorScene", fontName=font_name, fontSize=11, leading=16, textColor=slate_dark
    )
    s_shot_head = ParagraphStyle(
        "ActorShotHead", fontName=font_name, fontSize=10.5, leading=14, textColor=teal
    )
    s_dialogue = ParagraphStyle(
        "ActorDialogue", fontName=font_name, fontSize=13, leading=20, textColor=slate_dark
    )
    s_silent = ParagraphStyle(
        "ActorSilent", fontName=font_name, fontSize=10.5, leading=16, textColor=slate_muted
    )
    s_cue = ParagraphStyle(
        "ActorCue", fontName=font_name, fontSize=9.5, leading=14.5, textColor=slate_muted
    )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"{project_name} · {episode_label}《{plan.episode_title}》演员走戏本",
    )
    page_w = A4[0] - 32 * mm
    story: list[Any] = []

    # 1. 顶部标题区
    role_suffix = f"（{actor_name.strip()} 专属台本）" if (actor_name or "").strip() else "（全部演员走戏本）"
    ver_suffix = f" · {version_label.strip()}" if (version_label or "").strip() else ""
    story.append(
        Paragraph(_e(f"{project_name} · {episode_label}{ver_suffix}《{plan.episode_title}》{role_suffix}"), s_title)
    )
    story.append(
        Paragraph(
            _e(f"预计总时长：约 {plan.total_estimated_sec:.0f} 秒 ｜ 共 {len(plan.shots)} 个镜头节点 ｜ 现场以 #镜号 与导演对齐"),
            s_sub,
        )
    )

    # 2. 角色表演基调与道具自查卡片
    briefs = plan.actor_briefs or plan.continuity.character_states
    props = _collect_unique_props(plan)

    if briefs:
        brief_rows = [[Paragraph("一、角色表演基调（开拍前必看）", s_h2)]]
        for b in briefs:
            brief_rows.append([Paragraph(f"• {_e(b)}", s_body)])
        t_brief = Table(brief_rows, colWidths=[page_w])
        t_brief.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), teal_bg),
                    ("BOX", (0, 0), (-1, -1), 0.6, teal),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 8),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
                    ("TOPPADDING", (0, 1), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -2), 2),
                ]
            )
        )
        story.append(t_brief)
        story.append(Spacer(1, 8))

    if props:
        prop_rows = [
            [Paragraph("二、随身与入画道具自查", s_h2)],
            [Paragraph(_e("、".join(props)), s_body)],
        ]
        t_prop = Table(prop_rows, colWidths=[page_w])
        t_prop.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), slate_bg),
                    ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 7),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
                ]
            )
        )
        story.append(t_prop)
        story.append(Spacer(1, 10))

    # 3. 沉浸式台词走戏本（按场次分段）
    story.append(Paragraph("三、台词与表演走戏本", s_h2))
    story.append(Spacer(1, 4))

    current_scene = ""
    for s in plan.shots:
        scene = (s.scene_block or "").strip()
        if scene and scene != current_scene:
            current_scene = scene
            t_scene = Table([[Paragraph(f"场次：{_e(current_scene)}", s_scene)]], colWidths=[page_w])
            t_scene.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), scene_bg),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            story.append(Spacer(1, 4))
            story.append(t_scene)
            story.append(Spacer(1, 6))

        sp = _infer_shot_speaker(s)
        cue = _resolve_acting_cue(s)
        rhythm = (s.audio_and_rhythm or "").strip()
        silent = _is_silent_dialogue(s.dialogue)

        card_rows: list[list[Any]] = [
            [
                Paragraph(
                    f"#{s.shot_id:02d}  ·  {_e(sp)}    <font color='#64748B' size='8.5'>(约 {s.estimated_duration_sec:.0f}s)</font>",
                    s_shot_head,
                )
            ]
        ]
        if not silent:
            card_rows.append([Paragraph(f"「{_e(s.dialogue.strip())}」", s_dialogue)])
        else:
            card_rows.append([Paragraph("（无台词 / 动作与眼神戏）", s_silent)])

        cue_lines: list[str] = []
        if cue:
            cue_lines.append(f"表演与动作：{_e(cue)}")
        if rhythm:
            cue_lines.append(f"节奏与停顿：{_e(rhythm)}")
        if s.props_in_frame:
            cue_lines.append(f"道具：{_e('、'.join(s.props_in_frame))}")
        if cue_lines:
            card_rows.append([Paragraph("<br/>".join(cue_lines), s_cue)])

        t_card = Table(card_rows, colWidths=[page_w])
        t_card.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                    ("LINEBEFORE", (0, 0), (0, -1), 3.0, teal),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 6),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
                    ("TOPPADDING", (0, 1), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -2), 2),
                ]
            )
        )
        story.append(KeepTogether([t_card, Spacer(1, 7)]))

    # 4. 现场拍摄轮次参考
    if plan.camera_setup_order:
        story.append(Spacer(1, 6))
        order_rows = [[Paragraph("四、现场拍摄轮次参考", s_h2)]]
        for step in plan.camera_setup_order:
            order_rows.append([Paragraph(f"• {_e(step)}", s_cue)])
        t_order = Table(order_rows, colWidths=[page_w])
        t_order.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), slate_bg),
                    ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 7),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
                ]
            )
        )
        story.append(KeepTogether([t_order]))

    doc.build(story)
    return buf.getvalue()


def _infer_shot_speaker(shot: DramaShot) -> str:
    """提取或推断本镜说话/表演角色名（兼容无 speaker 字段的历史数据）。"""
    sp = (shot.speaker or "").strip()
    if sp:
        return sp
    dlg = (shot.dialogue or "").strip()
    if not dlg or dlg in {"（无台词/静默）", "(无台词/静默)", "无台词", "静默", "—", "-"}:
        return "无台词 / 动作戏"
    for sep in ("：", ":"):
        if sep in dlg:
            head = dlg.split(sep, 1)[0].strip()
            # 去掉括号里的状态提示，如 "CC（冷笑）" -> "CC"
            for lp in ("（", "("):
                if lp in head:
                    head = head.split(lp, 1)[0].strip()
            if 0 < len(head) <= 12:
                return head
    return "角色"


def _resolve_acting_cue(shot: DramaShot) -> str:
    """获取给演员看的纯表演/动作提示，旧数据自动降级到画面调度描述。"""
    cue = (shot.acting_cue or "").strip()
    if cue:
        return cue
    return (shot.visual_and_acting or "").strip()


def _collect_unique_props(plan: DramaStoryboardPlan) -> list[str]:
    """按出现顺序去重汇总全集道具清单，方便演员与场务开拍前核对。"""
    seen: set[str] = set()
    props: list[str] = []
    for s in plan.shots:
        for p in s.props_in_frame:
            clean = (p or "").strip()
            if clean and clean not in seen:
                seen.add(clean)
                props.append(clean)
    return props


def _is_silent_dialogue(dialogue: str) -> bool:
    """判断是否为无台词/静默镜头。"""
    d = (dialogue or "").strip()
    return not d or d in {"（无台词/静默）", "(无台词/静默)", "（无台词）", "(无台词)", "无台词", "静默", "—", "-"}


def render_actor_script_markdown(
    plan: DramaStoryboardPlan,
    project_name: str,
    episode_label: str,
) -> str:
    """将 DramaStoryboardPlan 渲染为给演员看的极简清晰走戏本 Markdown（无摄影黑话）。"""
    props = _collect_unique_props(plan)
    lines: list[str] = [
        f"# 🎭 {project_name} · {episode_label}《{plan.episode_title}》演员走戏本",
        "",
        f"> **预计时长**：约 {plan.total_estimated_sec:.0f} 秒 ｜ **共 {len(plan.shots)} 个镜头节点** ｜ 现场以 `#镜号` 与导演同步",
        "",
    ]

    # 1. 角色表演基调与情绪状态
    briefs = plan.actor_briefs or plan.continuity.character_states
    if briefs:
        lines.append("## 一、角色表演基调（开拍前必看）")
        lines.append("")
        for item in briefs:
            lines.append(f"- {item}")
        lines.append("")

    # 2. 道具自查清单
    if props:
        lines.append("## 二、本集随身与入画道具自查")
        lines.append("")
        lines.append("、".join(f"`{p}`" for p in props))
        lines.append("")

    # 3. 沉浸式台词走戏本（按场次分段）
    lines.append("## 三、台词与表演走戏本")
    lines.append("")
    current_scene = ""
    for s in plan.shots:
        scene = (s.scene_block or "").strip()
        if scene and scene != current_scene:
            current_scene = scene
            lines.append(f"### 📍 {current_scene}")
            lines.append("")

        speaker = _infer_shot_speaker(s)
        cue = _resolve_acting_cue(s)
        rhythm = (s.audio_and_rhythm or "").strip()
        silent = _is_silent_dialogue(s.dialogue)

        lines.append(f"**`#{s.shot_id:02d}` · {speaker}**")
        if not silent:
            lines.append(f"> **{s.dialogue.strip()}**")
        else:
            lines.append("> *（无台词 / 动作与眼神戏）*")

        detail_parts: list[str] = []
        if cue:
            detail_parts.append(f"表演与动作：{cue}")
        if rhythm:
            detail_parts.append(f"节奏提示：{rhythm}")
        if s.props_in_frame:
            detail_parts.append(f"道具：{'、'.join(s.props_in_frame)}")
        if detail_parts:
            lines.append("- " + " ｜ ".join(detail_parts))
        lines.append("")

    # 4. 今日拍摄顺场简述（让演员知道会分几轮拍）
    if plan.camera_setup_order:
        lines.append("## 四、现场拍摄轮次参考")
        lines.append("")
        for step in plan.camera_setup_order:
            lines.append(f"- {step}")
        lines.append("")

    return "\n".join(lines)


def render_actor_script_xlsx(
    plan: DramaStoryboardPlan,
    project_name: str,
    episode_label: str,
) -> bytes:
    """导出演员专属 Excel（.xlsx）：屏蔽景别/运镜等摄影参数，只保留台词、情绪动作与道具。"""
    sheet1_rows: list[list[Any]] = [
        [
            "镜号",
            "场次 / 段落",
            "角色",
            "台词（原剧本）",
            "表演情绪与动作提示",
            "节奏 / 停顿提示",
            "随身/入画道具",
        ]
    ]
    for s in plan.shots:
        sheet1_rows.append(
            [
                f"#{s.shot_id:02d}",
                s.scene_block,
                _infer_shot_speaker(s),
                "（无台词 / 动作戏）" if _is_silent_dialogue(s.dialogue) else s.dialogue.strip(),
                _resolve_acting_cue(s),
                s.audio_and_rhythm,
                "、".join(s.props_in_frame),
            ]
        )

    props = _collect_unique_props(plan)
    briefs = plan.actor_briefs or plan.continuity.character_states
    sheet2_rows: list[list[Any]] = [
        ["项目 / 集数", f"{project_name} · {episode_label}《{plan.episode_title}》"],
        ["预计总时长", f"约 {plan.total_estimated_sec:.0f} 秒（共 {len(plan.shots)} 个镜头节点）"],
        ["全集道具自查清单", "、".join(props) if props else "无特殊道具"],
        ["", ""],
        ["角色表演基调与状态", ""],
    ]
    for b in briefs:
        sheet2_rows.append(["角色提示", b])
    if plan.camera_setup_order:
        sheet2_rows.extend([["", ""], ["现场拍摄轮次参考", ""]])
        for step in plan.camera_setup_order:
            sheet2_rows.append(["拍摄轮次", step])

    sheet1_xml = _build_sheet_xml(sheet1_rows, [8, 22, 14, 42, 42, 28, 20])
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
            '<sheet name="演员台词走戏本" sheetId="1" r:id="rId1"/>'
            '<sheet name="角色基调与道具自查" sheetId="2" r:id="rId2"/>'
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
            '<font><sz val="12"/><name val="Arial"/></font>'
            '<font><b/><sz val="12"/><color rgb="FFFFFFFF"/><name val="Arial"/></font>'
            "</fonts>"
            '<fills count="3">'
            '<fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FF0F766E"/></patternFill></fill>'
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


def _register_chinese_pdf_font() -> str:
    """注册中文字体（优先使用 macOS 系统黑体，兜底使用 ReportLab 内置 STSong-Light）。"""
    from pathlib import Path
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont

    font_name = "FrameMindCJK"
    if font_name in pdfmetrics.getRegisteredFontNames():
        return font_name

    candidates = [
        ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
        ("/Library/Fonts/Arial Unicode.ttf", None),
        ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", None),
    ]
    for path_str, subfont_idx in candidates:
        p = Path(path_str)
        if p.is_file():
            try:
                if subfont_idx is not None:
                    pdfmetrics.registerFont(TTFont(font_name, str(p), subfontIndex=subfont_idx))
                else:
                    pdfmetrics.registerFont(TTFont(font_name, str(p)))
                return font_name
            except Exception:
                continue

    cid_name = "STSong-Light"
    if cid_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont(cid_name))
    return cid_name


def _entry_belongs_to_actor(entry: str, target: str) -> bool:
    """精确判断一条角色提示是否属于目标角色，避免同名前缀误命中（如 店主 vs 店主妈妈）。"""
    txt = str(entry or "").strip()
    if not txt or not target:
        return False
    # 常见格式：'店主：...' / '店主: ...' / '【店主】...' / '【店主（主角）】...' / '店主（...'
    prefixes = (
        f"{target}：",
        f"{target}:",
        f"{target}（",
        f"{target}(",
        f"{target} ",
        f"【{target}】",
        f"【{target}（",
        f"【{target}(",
    )
    if txt == target or txt.startswith(prefixes):
        return True
    return False


def filter_plan_for_actor(plan: DramaStoryboardPlan, actor_name: str = "") -> DramaStoryboardPlan:
    """按单个角色筛选演员台本，仅保留该角色台词、专属表演提示及必要公共动作提示，不修改原分镜。"""
    target = (actor_name or "").strip()
    if not target:
        return plan

    filtered_shots = []
    for s in plan.shots:
        sp = _infer_shot_speaker(s).strip()
        is_silent = _is_silent_dialogue(s.dialogue)
        if sp == target:
            filtered_shots.append(s.model_copy(deep=True))
        elif is_silent and sp in ("", "动作", "动作/旁白", "无台词", "旁白", "全员"):
            filtered_shots.append(s.model_copy(deep=True))

    filtered_briefs = [b for b in (plan.actor_briefs or []) if _entry_belongs_to_actor(b, target)]
    # 同步过滤 continuity.character_states，防止 actor_briefs 为空时兜底带出他人私有提示
    new_continuity = plan.continuity.model_copy(
        deep=True,
        update={
            "character_states": [
                st for st in (plan.continuity.character_states or []) if _entry_belongs_to_actor(st, target)
            ]
        },
    )
    total_sec = sum(float(s.estimated_duration_sec or 0) for s in filtered_shots)
    return plan.model_copy(
        deep=True,
        update={
            "shots": filtered_shots,
            "actor_briefs": filtered_briefs,
            "continuity": new_continuity,
            "total_estimated_sec": total_sec,
        },
    )


def render_actor_script_pdf(
    plan: DramaStoryboardPlan,
    project_name: str,
    episode_label: str,
    actor_name: str = "",
    version_label: str = "",
) -> bytes:
    """直接生成演员专属走戏本 PDF（.pdf），排版清爽、大字号台词、无摄影术语。"""
    plan = filter_plan_for_actor(plan, actor_name)
    import html as _html
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        KeepTogether,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    def _e(val: str) -> str:
        return _html.escape(str(val or "")).replace("\n", "<br/>")

    font_name = _register_chinese_pdf_font()

    teal = colors.HexColor("#0F766E")
    teal_bg = colors.HexColor("#F0FDFA")
    slate_dark = colors.HexColor("#0F172A")
    slate_muted = colors.HexColor("#475569")
    slate_bg = colors.HexColor("#F8FAFC")
    scene_bg = colors.HexColor("#E2E8F0")
    border_col = colors.HexColor("#CBD5E1")

    s_title = ParagraphStyle(
        "ActorTitle", fontName=font_name, fontSize=18, leading=24, textColor=slate_dark, spaceAfter=4
    )
    s_sub = ParagraphStyle(
        "ActorSub", fontName=font_name, fontSize=9.5, leading=14, textColor=slate_muted, spaceAfter=10
    )
    s_h2 = ParagraphStyle(
        "ActorH2", fontName=font_name, fontSize=11.5, leading=16, textColor=teal, spaceAfter=4
    )
    s_body = ParagraphStyle(
        "ActorBody", fontName=font_name, fontSize=10, leading=15, textColor=slate_dark
    )
    s_scene = ParagraphStyle(
        "ActorScene", fontName=font_name, fontSize=11, leading=16, textColor=slate_dark
    )
    s_shot_head = ParagraphStyle(
        "ActorShotHead", fontName=font_name, fontSize=10.5, leading=14, textColor=teal
    )
    s_dialogue = ParagraphStyle(
        "ActorDialogue", fontName=font_name, fontSize=13, leading=20, textColor=slate_dark
    )
    s_silent = ParagraphStyle(
        "ActorSilent", fontName=font_name, fontSize=10.5, leading=16, textColor=slate_muted
    )
    s_cue = ParagraphStyle(
        "ActorCue", fontName=font_name, fontSize=9.5, leading=14.5, textColor=slate_muted
    )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"{project_name} · {episode_label}《{plan.episode_title}》演员走戏本",
    )
    page_w = A4[0] - 32 * mm
    story: list[Any] = []

    # 1. 顶部标题区
    role_suffix = f"（{actor_name.strip()} 专属台本）" if (actor_name or "").strip() else "（全部演员走戏本）"
    ver_suffix = f" · {version_label.strip()}" if (version_label or "").strip() else ""
    story.append(
        Paragraph(_e(f"{project_name} · {episode_label}{ver_suffix}《{plan.episode_title}》{role_suffix}"), s_title)
    )
    story.append(
        Paragraph(
            _e(f"预计总时长：约 {plan.total_estimated_sec:.0f} 秒 ｜ 共 {len(plan.shots)} 个镜头节点 ｜ 现场以 #镜号 与导演对齐"),
            s_sub,
        )
    )

    # 2. 角色表演基调与道具自查卡片
    briefs = plan.actor_briefs or plan.continuity.character_states
    props = _collect_unique_props(plan)

    if briefs:
        brief_rows = [[Paragraph("一、角色表演基调（开拍前必看）", s_h2)]]
        for b in briefs:
            brief_rows.append([Paragraph(f"• {_e(b)}", s_body)])
        t_brief = Table(brief_rows, colWidths=[page_w])
        t_brief.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), teal_bg),
                    ("BOX", (0, 0), (-1, -1), 0.6, teal),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 8),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
                    ("TOPPADDING", (0, 1), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -2), 2),
                ]
            )
        )
        story.append(t_brief)
        story.append(Spacer(1, 8))

    if props:
        prop_rows = [
            [Paragraph("二、随身与入画道具自查", s_h2)],
            [Paragraph(_e("、".join(props)), s_body)],
        ]
        t_prop = Table(prop_rows, colWidths=[page_w])
        t_prop.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), slate_bg),
                    ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 7),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
                ]
            )
        )
        story.append(t_prop)
        story.append(Spacer(1, 10))

    # 3. 沉浸式台词走戏本（按场次分段）
    story.append(Paragraph("三、台词与表演走戏本", s_h2))
    story.append(Spacer(1, 4))

    current_scene = ""
    for s in plan.shots:
        scene = (s.scene_block or "").strip()
        if scene and scene != current_scene:
            current_scene = scene
            t_scene = Table([[Paragraph(f"场次：{_e(current_scene)}", s_scene)]], colWidths=[page_w])
            t_scene.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), scene_bg),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            story.append(Spacer(1, 4))
            story.append(t_scene)
            story.append(Spacer(1, 6))

        sp = _infer_shot_speaker(s)
        cue = _resolve_acting_cue(s)
        rhythm = (s.audio_and_rhythm or "").strip()
        silent = _is_silent_dialogue(s.dialogue)

        card_rows: list[list[Any]] = [
            [
                Paragraph(
                    f"#{s.shot_id:02d}  ·  {_e(sp)}    <font color='#64748B' size='8.5'>(约 {s.estimated_duration_sec:.0f}s)</font>",
                    s_shot_head,
                )
            ]
        ]
        if not silent:
            card_rows.append([Paragraph(f"「{_e(s.dialogue.strip())}」", s_dialogue)])
        else:
            card_rows.append([Paragraph("（无台词 / 动作与眼神戏）", s_silent)])

        cue_lines: list[str] = []
        if cue:
            cue_lines.append(f"表演与动作：{_e(cue)}")
        if rhythm:
            cue_lines.append(f"节奏与停顿：{_e(rhythm)}")
        if s.props_in_frame:
            cue_lines.append(f"道具：{_e('、'.join(s.props_in_frame))}")
        if cue_lines:
            card_rows.append([Paragraph("<br/>".join(cue_lines), s_cue)])

        t_card = Table(card_rows, colWidths=[page_w])
        t_card.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                    ("LINEBEFORE", (0, 0), (0, -1), 3.0, teal),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 6),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
                    ("TOPPADDING", (0, 1), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -2), 2),
                ]
            )
        )
        story.append(KeepTogether([t_card, Spacer(1, 7)]))

    # 4. 现场拍摄轮次参考
    if plan.camera_setup_order:
        story.append(Spacer(1, 6))
        order_rows = [[Paragraph("四、现场拍摄轮次参考", s_h2)]]
        for step in plan.camera_setup_order:
            order_rows.append([Paragraph(f"• {_e(step)}", s_cue)])
        t_order = Table(order_rows, colWidths=[page_w])
        t_order.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), slate_bg),
                    ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 7),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
                ]
            )
        )
        story.append(KeepTogether([t_order]))

    doc.build(story)
    return buf.getvalue()


def _register_chinese_pdf_font() -> str:
    """注册中文字体（优先使用 macOS 系统黑体，兜底使用 ReportLab 内置 STSong-Light）。"""
    from pathlib import Path
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont

    font_name = "FrameMindCJK"
    if font_name in pdfmetrics.getRegisteredFontNames():
        return font_name

    candidates = [
        ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
        ("/Library/Fonts/Arial Unicode.ttf", None),
        ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", None),
    ]
    for path_str, subfont_idx in candidates:
        p = Path(path_str)
        if p.is_file():
            try:
                if subfont_idx is not None:
                    pdfmetrics.registerFont(TTFont(font_name, str(p), subfontIndex=subfont_idx))
                else:
                    pdfmetrics.registerFont(TTFont(font_name, str(p)))
                return font_name
            except Exception:
                continue

    cid_name = "STSong-Light"
    if cid_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont(cid_name))
    return cid_name


def _entry_belongs_to_actor(entry: str, target: str) -> bool:
    """精确判断一条角色提示是否属于目标角色，避免同名前缀误命中（如 店主 vs 店主妈妈）。"""
    txt = str(entry or "").strip()
    if not txt or not target:
        return False
    # 常见格式：'店主：...' / '店主: ...' / '【店主】...' / '【店主（主角）】...' / '店主（...'
    prefixes = (
        f"{target}：",
        f"{target}:",
        f"{target}（",
        f"{target}(",
        f"{target} ",
        f"【{target}】",
        f"【{target}（",
        f"【{target}(",
    )
    if txt == target or txt.startswith(prefixes):
        return True
    return False


def filter_plan_for_actor(plan: DramaStoryboardPlan, actor_name: str = "") -> DramaStoryboardPlan:
    """按单个角色筛选演员台本，仅保留该角色台词、专属表演提示及必要公共动作提示，不修改原分镜。"""
    target = (actor_name or "").strip()
    if not target:
        return plan

    filtered_shots = []
    for s in plan.shots:
        sp = _infer_shot_speaker(s).strip()
        is_silent = _is_silent_dialogue(s.dialogue)
        if sp == target:
            filtered_shots.append(s.model_copy(deep=True))
        elif is_silent and sp in ("", "动作", "动作/旁白", "无台词", "旁白", "全员"):
            filtered_shots.append(s.model_copy(deep=True))

    filtered_briefs = [b for b in (plan.actor_briefs or []) if _entry_belongs_to_actor(b, target)]
    # 同步过滤 continuity.character_states，防止 actor_briefs 为空时兜底带出他人私有提示
    new_continuity = plan.continuity.model_copy(
        deep=True,
        update={
            "character_states": [
                st for st in (plan.continuity.character_states or []) if _entry_belongs_to_actor(st, target)
            ]
        },
    )
    total_sec = sum(float(s.estimated_duration_sec or 0) for s in filtered_shots)
    return plan.model_copy(
        deep=True,
        update={
            "shots": filtered_shots,
            "actor_briefs": filtered_briefs,
            "continuity": new_continuity,
            "total_estimated_sec": total_sec,
        },
    )


def render_actor_script_pdf(
    plan: DramaStoryboardPlan,
    project_name: str,
    episode_label: str,
    actor_name: str = "",
    version_label: str = "",
) -> bytes:
    """直接生成演员专属走戏本 PDF（.pdf），排版清爽、大字号台词、无摄影术语。"""
    plan = filter_plan_for_actor(plan, actor_name)
    import html as _html
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        KeepTogether,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    def _e(val: str) -> str:
        return _html.escape(str(val or "")).replace("\n", "<br/>")

    font_name = _register_chinese_pdf_font()

    teal = colors.HexColor("#0F766E")
    teal_bg = colors.HexColor("#F0FDFA")
    slate_dark = colors.HexColor("#0F172A")
    slate_muted = colors.HexColor("#475569")
    slate_bg = colors.HexColor("#F8FAFC")
    scene_bg = colors.HexColor("#E2E8F0")
    border_col = colors.HexColor("#CBD5E1")

    s_title = ParagraphStyle(
        "ActorTitle", fontName=font_name, fontSize=18, leading=24, textColor=slate_dark, spaceAfter=4
    )
    s_sub = ParagraphStyle(
        "ActorSub", fontName=font_name, fontSize=9.5, leading=14, textColor=slate_muted, spaceAfter=10
    )
    s_h2 = ParagraphStyle(
        "ActorH2", fontName=font_name, fontSize=11.5, leading=16, textColor=teal, spaceAfter=4
    )
    s_body = ParagraphStyle(
        "ActorBody", fontName=font_name, fontSize=10, leading=15, textColor=slate_dark
    )
    s_scene = ParagraphStyle(
        "ActorScene", fontName=font_name, fontSize=11, leading=16, textColor=slate_dark
    )
    s_shot_head = ParagraphStyle(
        "ActorShotHead", fontName=font_name, fontSize=10.5, leading=14, textColor=teal
    )
    s_dialogue = ParagraphStyle(
        "ActorDialogue", fontName=font_name, fontSize=13, leading=20, textColor=slate_dark
    )
    s_silent = ParagraphStyle(
        "ActorSilent", fontName=font_name, fontSize=10.5, leading=16, textColor=slate_muted
    )
    s_cue = ParagraphStyle(
        "ActorCue", fontName=font_name, fontSize=9.5, leading=14.5, textColor=slate_muted
    )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"{project_name} · {episode_label}《{plan.episode_title}》演员走戏本",
    )
    page_w = A4[0] - 32 * mm
    story: list[Any] = []

    # 1. 顶部标题区
    role_suffix = f"（{actor_name.strip()} 专属台本）" if (actor_name or "").strip() else "（全部演员走戏本）"
    ver_suffix = f" · {version_label.strip()}" if (version_label or "").strip() else ""
    story.append(
        Paragraph(_e(f"{project_name} · {episode_label}{ver_suffix}《{plan.episode_title}》{role_suffix}"), s_title)
    )
    story.append(
        Paragraph(
            _e(f"预计总时长：约 {plan.total_estimated_sec:.0f} 秒 ｜ 共 {len(plan.shots)} 个镜头节点 ｜ 现场以 #镜号 与导演对齐"),
            s_sub,
        )
    )

    # 2. 角色表演基调与道具自查卡片
    briefs = plan.actor_briefs or plan.continuity.character_states
    props = _collect_unique_props(plan)

    if briefs:
        brief_rows = [[Paragraph("一、角色表演基调（开拍前必看）", s_h2)]]
        for b in briefs:
            brief_rows.append([Paragraph(f"• {_e(b)}", s_body)])
        t_brief = Table(brief_rows, colWidths=[page_w])
        t_brief.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), teal_bg),
                    ("BOX", (0, 0), (-1, -1), 0.6, teal),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 8),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
                    ("TOPPADDING", (0, 1), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -2), 2),
                ]
            )
        )
        story.append(t_brief)
        story.append(Spacer(1, 8))

    if props:
        prop_rows = [
            [Paragraph("二、随身与入画道具自查", s_h2)],
            [Paragraph(_e("、".join(props)), s_body)],
        ]
        t_prop = Table(prop_rows, colWidths=[page_w])
        t_prop.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), slate_bg),
                    ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 7),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
                ]
            )
        )
        story.append(t_prop)
        story.append(Spacer(1, 10))

    # 3. 沉浸式台词走戏本（按场次分段）
    story.append(Paragraph("三、台词与表演走戏本", s_h2))
    story.append(Spacer(1, 4))

    current_scene = ""
    for s in plan.shots:
        scene = (s.scene_block or "").strip()
        if scene and scene != current_scene:
            current_scene = scene
            t_scene = Table([[Paragraph(f"场次：{_e(current_scene)}", s_scene)]], colWidths=[page_w])
            t_scene.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), scene_bg),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            story.append(Spacer(1, 4))
            story.append(t_scene)
            story.append(Spacer(1, 6))

        sp = _infer_shot_speaker(s)
        cue = _resolve_acting_cue(s)
        rhythm = (s.audio_and_rhythm or "").strip()
        silent = _is_silent_dialogue(s.dialogue)

        card_rows: list[list[Any]] = [
            [
                Paragraph(
                    f"#{s.shot_id:02d}  ·  {_e(sp)}    <font color='#64748B' size='8.5'>(约 {s.estimated_duration_sec:.0f}s)</font>",
                    s_shot_head,
                )
            ]
        ]
        if not silent:
            card_rows.append([Paragraph(f"「{_e(s.dialogue.strip())}」", s_dialogue)])
        else:
            card_rows.append([Paragraph("（无台词 / 动作与眼神戏）", s_silent)])

        cue_lines: list[str] = []
        if cue:
            cue_lines.append(f"表演与动作：{_e(cue)}")
        if rhythm:
            cue_lines.append(f"节奏与停顿：{_e(rhythm)}")
        if s.props_in_frame:
            cue_lines.append(f"道具：{_e('、'.join(s.props_in_frame))}")
        if cue_lines:
            card_rows.append([Paragraph("<br/>".join(cue_lines), s_cue)])

        t_card = Table(card_rows, colWidths=[page_w])
        t_card.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                    ("LINEBEFORE", (0, 0), (0, -1), 3.0, teal),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 6),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
                    ("TOPPADDING", (0, 1), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -2), 2),
                ]
            )
        )
        story.append(KeepTogether([t_card, Spacer(1, 7)]))

    # 4. 现场拍摄轮次参考
    if plan.camera_setup_order:
        story.append(Spacer(1, 6))
        order_rows = [[Paragraph("四、现场拍摄轮次参考", s_h2)]]
        for step in plan.camera_setup_order:
            order_rows.append([Paragraph(f"• {_e(step)}", s_cue)])
        t_order = Table(order_rows, colWidths=[page_w])
        t_order.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), slate_bg),
                    ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, 0), 7),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
                ]
            )
        )
        story.append(KeepTogether([t_order]))

    doc.build(story)
    return buf.getvalue()


def render_actor_script_html(
    plan: DramaStoryboardPlan,
    project_name: str,
    episode_label: str,
) -> str:
    """生成适合片场手机阅读与 A4 打印的演员走戏本独立 HTML（支持一键按角色高亮台词）。"""
    import html as _html

    def _e(val: str) -> str:
        return _html.escape(str(val or ""))

    props = _collect_unique_props(plan)
    briefs = plan.actor_briefs or plan.continuity.character_states

    # 收集所有说话角色，供页面顶部高亮筛选
    speakers: list[str] = []
    for s in plan.shots:
        sp = _infer_shot_speaker(s)
        if sp and sp != "无台词 / 动作戏" and sp not in speakers:
            speakers.append(sp)

    filter_pills = ['<button class="pill active" onclick="highlightRole(\'\', this)">全部角色</button>']
    for sp in speakers:
        filter_pills.append(
            f'<button class="pill" onclick="highlightRole({_html.escape(json.dumps(sp, ensure_ascii=False))}, this)">{_e(sp)}</button>'
        )

    brief_html = ""
    if briefs:
        items = "".join(f"<li>{_e(b)}</li>" for b in briefs)
        brief_html = f'<section class="card"><h2>一、角色表演基调</h2><ul>{items}</ul></section>'

    props_html = ""
    if props:
        tags = "".join(f'<span class="prop-tag">{_e(p)}</span>' for p in props)
        props_html = f'<section class="card"><h2>二、随身与入画道具自查</h2><div class="prop-list">{tags}</div></section>'

    blocks: list[str] = []
    current_scene = ""
    for s in plan.shots:
        scene = (s.scene_block or "").strip()
        if scene and scene != current_scene:
            current_scene = scene
            blocks.append(f'<div class="scene-banner">📍 {_e(current_scene)}</div>')

        sp = _infer_shot_speaker(s)
        cue = _resolve_acting_cue(s)
        rhythm = (s.audio_and_rhythm or "").strip()
        silent = _is_silent_dialogue(s.dialogue)

        dlg_html = (
            f'<div class="dialogue">{_e(s.dialogue.strip())}</div>'
            if not silent
            else '<div class="dialogue silent">（无台词 / 动作与眼神戏）</div>'
        )
        meta_parts: list[str] = []
        if cue:
            meta_parts.append(f'<div><strong>表演与动作：</strong>{_e(cue)}</div>')
        if rhythm:
            meta_parts.append(f'<div><strong>节奏与停顿：</strong>{_e(rhythm)}</div>')
        if s.props_in_frame:
            meta_parts.append(f'<div><strong>道具：</strong>{_e("、".join(s.props_in_frame))}</div>')

        blocks.append(
            f'<article class="shot-card" data-speaker="{_e(sp)}">'
            f'  <div class="shot-head">'
            f'    <span class="shot-no">#{s.shot_id:02d}</span>'
            f'    <span class="speaker">{_e(sp)}</span>'
            f'    <span class="dur">约 {s.estimated_duration_sec:.0f}s</span>'
            f'  </div>'
            f'  {dlg_html}'
            f'  <div class="cue-box">{"".join(meta_parts)}</div>'
            f'</article>'
        )

    title_text = f"{project_name} · {episode_label}《{plan.episode_title}》演员走戏本"
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{_e(title_text)}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 20px 16px 60px;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    background: #f8fafc; color: #0f172a; line-height: 1.7;
  }}
  .wrap {{ max-width: 760px; margin: 0 auto; }}
  .topbar {{
    display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap;
    margin-bottom: 16px; padding-bottom: 12px; border-bottom: 2px solid #0f766e;
  }}
  h1 {{ margin: 0; font-size: 22px; color: #0f172a; }}
  .sub {{ font-size: 13px; color: #475569; margin-top: 4px; }}
  .print-btn {{
    background: #0f766e; color: #fff; border: none; border-radius: 8px;
    padding: 8px 16px; font-size: 14px; font-weight: 600; cursor: pointer;
  }}
  .filter-bar {{
    display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
    margin: 14px 0 18px;
  }}
  .pill {{
    border: 1px solid #cbd5e1; background: #fff; color: #334155;
    border-radius: 999px; padding: 5px 14px; font-size: 13px; cursor: pointer;
  }}
  .pill.active {{ background: #0f766e; color: #fff; border-color: #0f766e; font-weight: 600; }}
  .card {{
    background: #fff; border: 1px solid #e2e8f0; border-radius: 12px;
    padding: 14px 18px; margin-bottom: 14px;
  }}
  .card h2 {{ margin: 0 0 8px; font-size: 15px; color: #0f766e; }}
  .card ul {{ margin: 0; padding-left: 20px; font-size: 14px; }}
  .prop-list {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .prop-tag {{
    background: #f0fdfa; color: #0f766e; border: 1px solid #99f6e4;
    border-radius: 6px; padding: 3px 10px; font-size: 13px; font-weight: 600;
  }}
  .scene-banner {{
    margin: 22px 0 10px; padding: 8px 14px; border-radius: 8px;
    background: #e2e8f0; color: #1e293b; font-weight: 700; font-size: 15px;
  }}
  .shot-card {{
    background: #fff; border: 1px solid #e2e8f0; border-left: 4px solid #94a3b8;
    border-radius: 10px; padding: 14px 16px; margin-bottom: 12px;
    transition: opacity 0.15s, border-color 0.15s, background 0.15s;
  }}
  .shot-card.hl {{
    border-left-color: #0f766e; background: #f0fdfa; box-shadow: 0 2px 8px rgba(15,118,110,0.12);
  }}
  .shot-card.dim {{ opacity: 0.42; }}
  .shot-head {{ display: flex; align-items: center; gap: 10px; margin-bottom: 6px; }}
  .shot-no {{
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 12px; font-weight: 700; background: #f1f5f9; color: #334155;
    padding: 2px 7px; border-radius: 5px;
  }}
  .speaker {{ font-size: 16px; font-weight: 700; color: #0f766e; }}
  .dur {{ margin-left: auto; font-size: 12px; color: #64748b; }}
  .dialogue {{
    font-size: 18px; font-weight: 700; color: #0f172a; margin: 6px 0 8px;
    line-height: 1.6;
  }}
  .dialogue.silent {{ font-size: 15px; font-weight: 500; color: #64748b; font-style: italic; }}
  .cue-box {{
    font-size: 14px; color: #334155; background: #f8fafc;
    border-radius: 8px; padding: 8px 12px; display: flex; flex-direction: column; gap: 4px;
  }}
  @media print {{
    body {{ background: #fff; padding: 0; }}
    .no-print {{ display: none !important; }}
    .shot-card {{ break-inside: avoid; box-shadow: none !important; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div>
      <h1>🎭 {_e(title_text)}</h1>
      <div class="sub">预计总时长约 {plan.total_estimated_sec:.0f} 秒 ｜ 共 {len(plan.shots)} 个镜头节点 ｜ 现场以 #镜号 与导演对齐</div>
    </div>
    <button class="print-btn no-print" onclick="window.print()">打印 / 存为 PDF</button>
  </header>

  <div class="filter-bar no-print">
    <span style="font-size:13px; color:#475569; font-weight:600;">高亮我的台词：</span>
    {"".join(filter_pills)}
  </div>

  {brief_html}
  {props_html}
  {"".join(blocks)}
</div>
<script>
function highlightRole(role, btn) {{
  document.querySelectorAll('.pill').forEach(p => p.classList.remove('active'));
  if (btn) btn.classList.add('active');
  document.querySelectorAll('.shot-card').forEach(card => {{
    card.classList.remove('hl', 'dim');
    if (!role) return;
    if (card.dataset.speaker === role) card.classList.add('hl');
    else card.classList.add('dim');
  }});
}}
</script>
</body>
</html>"""


def format_series_memory_block(series_memory: list[dict[str, Any]] | None) -> str:
    """将项目全剧定稿记忆归档格式化为紧凑的编剧参考区块，防止续集失忆与穿帮。"""
    if not series_memory:
        return ""
    lines = ["【全剧定稿记忆归档（从第1集至今，严禁违背以下既定事实、道具归属与人物关系）】"]
    for item in series_memory:
        lbl = item.get("episode_label") or f"EP{int(item.get('episode_number') or 1):02d}"
        title = item.get("episode_title") or ""
        lines.append(f"- {lbl}《{title}》")
        if item.get("episode_summary"):
            lines.append(f"  核心剧情：{item['episode_summary']}")
        if item.get("ending_hook"):
            lines.append(f"  结尾钩子：{item['ending_hook']}")
        if item.get("character_states"):
            lines.append(f"  人物状态：{'；'.join(item['character_states'])}")
        if item.get("key_props_state"):
            lines.append(f"  道具归属：{'；'.join(item['key_props_state'])}")
    return "\n".join(lines) + "\n\n"


def build_storyline_audit_prompt(
    project: DramaProject,
    memory_entries: list[dict[str, Any]],
    external_feedback: str = "",
) -> tuple[str, str]:
    """构建「AI 全剧串联体检官」Prompt，检查多集串联后的连贯性、人设、道具归属与重复冲突。"""
    ext_rule = (
        "5. **第三方评价交叉核验**：针对用户提供的【第三方评价/外部反馈】，逐条判断是否切中要害；对合理指出的问题必须定位到具体集数、给出修改方案并纳入末尾 `repair_plan`。\n"
        if external_feedback.strip()
        else ""
    )
    system_prompt = (
        "你是拥有十年网剧与爆款短剧经验的总编剧兼剧本医生。\n"
        "用户会提供一部连续剧目前所有已定稿分集的【全剧记忆归档】与剧情内容。\n"
        "请站在「全剧串联通读」的视角，犀利、直接、可落地地输出一份《全剧串联体检与修改报告》（Markdown 格式），必须包含：\n"
        "1. **整体连贯性评分（满分 10 分）与一句话诊断**：串联起来看最核心的问题是什么。\n"
        "2. **四大专项排雷**：\n"
        "   - 人物弧光与人设是否割裂（前后态度/底线是否矛盾）\n"
        "   - 道具归属与时间线是否穿帮（钥匙/账本/手机等归属是否前后一致）\n"
        "   - 钩子承接是否到位（上一集留的悬念下一集有没有真正接住）\n"
        "   - 冲突是否原地打转（哪两集套路雷同、没有推动主线升级）\n"
        "3. **逐集具体修改处方**：明确指出「第 X 集」哪里需要微调、改成什么样，就能让前后集丝滑接上。\n"
        "4. **下一集推进建议**：基于当前主线，下一集应该把矛盾推向什么新台阶。\n"
        f"{ext_rule}\n"
        "最后，请在报告最末尾务必附上一个标准 JSON 代码块（标签为 `repair_plan`），仅列出**确实存在不合格问题、需要编剧确认后由 AI 修复的集数**（如果全剧都合格则输出空数组 `[]`）：\n"
        "```repair_plan\n"
        '[{"episode_number": 2, "issue": "一句话说明本集哪里不合格（如：与第1集钥匙归属穿帮）", "fix_suggestion": "一句话说明建议怎么修改"}]\n'
        "```\n"
    )
    mem_block = format_series_memory_block(memory_entries)
    ext_block = (
        f"【第三方评价 / 观众或外部大模型审稿反馈（请务必结合全剧记忆归档交叉核验）】\n"
        f"{external_feedback.strip()}\n\n"
        if external_feedback.strip()
        else ""
    )
    user_prompt = (
        f"【项目设定】\n"
        f"- 系列名：{project.name}\n"
        f"- 常驻场景：{project.recurring_locations or '未指定'}\n"
        f"- 常驻人物：{project.recurring_characters or '未指定'}\n"
        f"- 风格定位：{project.style_reference or '克制写实、强潜台词'}\n\n"
        f"{mem_block}"
        f"{ext_block}"
        f"请对以上 {len(memory_entries)} 集定稿进行全剧串联体检并给出具体修改建议："
    )
    return system_prompt, user_prompt


def extract_audit_repair_plan(report_text: str) -> tuple[str, list[dict[str, Any]]]:
    """从体检报告末尾提取 repair_plan JSON 清单，并返回 (干净报告正文, 待确认修复项列表)。"""
    import re as _re

    m = _re.search(r"```(?:repair_plan|json)\s*(\[[\s\S]*?\])\s*```", report_text or "")
    if not m:
        return (report_text or "").strip(), []
    clean_report = (report_text[: m.start()] + report_text[m.end() :]).strip()
    try:
        items = json.loads(m.group(1))
        if isinstance(items, list):
            valid: list[dict[str, Any]] = []
            for it in items:
                if isinstance(it, dict) and it.get("episode_number"):
                    valid.append(
                        {
                            "episode_number": int(it["episode_number"]),
                            "issue": str(it.get("issue") or "").strip(),
                            "fix_suggestion": str(it.get("fix_suggestion") or "").strip(),
                        }
                    )
            return clean_report, valid
    except Exception:
        pass
    return (report_text or "").strip(), []


def build_episode_repair_prompt(
    project: DramaProject,
    target_episode: dict[str, Any],
    series_memory: list[dict[str, Any]],
    audit_report: str = "",
    user_instruction: str = "",
) -> tuple[str, str]:
    """构建「定稿剧本串联修复」Prompt：结合全剧记忆归档与体检报告，对指定定稿集做最小侵入式修复。"""
    ep_lbl = target_episode.get("episode_label") or f"EP{int(target_episode.get('episode_number') or 1):02d}"
    ep_title = target_episode.get("episode_title") or ""
    raw_script = (target_episode.get("raw_script") or "").strip()

    system_prompt = (
        "你是顶级短剧总编剧兼剧本医生。你的任务是对指定的一集【定稿剧本】进行【最小侵入式串联修复】。\n"
        "必须严格遵守以下原则：\n"
        "1. 尽量保留原剧本中原本写得精彩的核心冲突、金句台词与表演节奏，不要推倒重写成完全不同的故事。\n"
        "2. 精准修复该集与全剧前后集之间的衔接问题（人设割裂、道具归属穿帮、时间线矛盾、前集钩子未接住、冲突雷同等）。\n"
        "3. 严格保持原有实拍剧本的排版格式（《标题》、时长/场景/道具/出镜、时间段｜段落名、【动作】、角色名、台词、抖音封面文案、表演节奏）。\n"
        "4. 直接输出修复后的完整纯剧本文本，不要加多余的解释或寒暄。\n"
    )

    mem_block = format_series_memory_block(series_memory)
    audit_block = (
        f"【全剧串联体检报告（重点关注涉及 {ep_lbl} 的问题）】\n{audit_report.strip()[:3000]}\n\n"
        if audit_report.strip()
        else ""
    )
    user_block = (
        f"【创作者指定修改要求】\n{user_instruction.strip()}\n\n"
        if user_instruction.strip()
        else ""
    )

    user_prompt = (
        f"【项目设定】\n"
        f"- 系列名：{project.name}\n"
        f"- 常驻场景：{project.recurring_locations or '以原剧本为准'}\n"
        f"- 常驻人物：{project.recurring_characters or '以原剧本为准'}\n\n"
        f"{mem_block}"
        f"{audit_block}"
        f"{user_block}"
        f"【待修复的 {ep_lbl}《{ep_title}》原定稿剧本】\n"
        f"{raw_script}\n\n"
        f"请直接输出修复后的 {ep_lbl}《{ep_title}》完整实拍剧本："
    )
    return system_prompt, user_prompt


def build_sequel_ideas_prompt(
    project: DramaProject,
    prev_episode: dict[str, Any],
    next_episode_label: str,
    user_hint: str = "",
    allowed_characters: str = "",
    allowed_locations: str = "",
    strict_cast_location: bool = True,
    series_memory: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Build prompts for brainstorming 3 distinct sequel directions as a master screenwriter."""
    cast_text = (allowed_characters or project.recurring_characters or "").strip()
    loc_text = (allowed_locations or project.recurring_locations or "").strip()

    strict_rules = ""
    if strict_cast_location and (cast_text or loc_text):
        rule_lines = ["\n【实拍成本硬性红线（必须严格遵守）】"]
        if cast_text:
            rule_lines.append(
                f"- 本集允许出镜的人物仅限：{cast_text}。严禁安排任何名单之外的新演员/陌生人/路人/意外访客出镜！如剧情需要外部信息，只能通过手机消息、电话免提、单据道具或人物口述带出。"
            )
        if loc_text:
            rule_lines.append(
                f"- 本集允许拍摄的环境/场景仅限：{loc_text}。严禁转场到名单之外的新场地或外景！"
            )
        strict_rules = "\n".join(rule_lines) + "\n"

    system_prompt = (
        "你是顶级短视频剧情编剧大师，擅长强情绪张力、克制写实、高完播率与强反转的现实向短剧。\n"
        "请基于上一集的剧情、结尾钩子与道具状态，为下一集构思 3 个截然不同的续集走向：\n"
        "1. 方向一：悬念/道具反转线（直接接住上一集留下的关键道具或未解谜团）\n"
        "2. 方向二：人物关系升级/情感拉扯线（深挖现有角色内心或新旧账碰撞）\n"
        "3. 方向三：爽感破局/新筹码反转线（利用现有角色与道具/信息差打破僵局的强反转）\n"
        f"{strict_rules}\n"
        "严格只输出合法的纯 JSON 对象，格式如下：\n"
        '{"ideas": [{"angle": "悬念反转线", "title": "本集标题（不带书名号）", '
        '"core_conflict": "核心冲突与看点（1-2句）", "summary": "剧情梗概（80-120字）", '
        '"ending_hook": "本集结尾留下的新钩子（1句）"}]}\n'
    )

    plan = prev_episode.get("plan") or {}
    cont = plan.get("continuity") or {}
    prev_lbl = prev_episode.get("episode_label") or "EP01"
    prev_title = prev_episode.get("episode_title") or ""

    memory_block = format_series_memory_block(series_memory)
    user_prompt = (
        f"【项目设定】\n"
        f"- 系列名：{project.name}\n"
        f"- 本集限定拍摄环境：{loc_text or '延续前作'}\n"
        f"- 本集限定出镜人物：{cast_text or '延续前作'}\n"
        f"- 风格定位：{project.style_reference or '克制写实、强潜台词、生活流高张力'}\n\n"
        f"{memory_block}"
        f"【紧邻上一集回顾：{prev_lbl}《{prev_title}》】\n"
        f"- 剧情摘要：{cont.get('episode_summary') or '见原剧本'}\n"
        f"- 结尾钩子：{cont.get('ending_hook') or '见原剧本结尾'}\n"
        f"- 人物状态：{'；'.join(cont.get('character_states') or []) or '见原剧本'}\n"
        f"- 关键道具去向：{'；'.join(cont.get('key_props_state') or []) or '见原剧本'}\n"
        f"- 上一集原剧本节选：\n{(prev_episode.get('raw_script') or '')[:1500]}\n\n"
        f"【防重复与推进要求】严禁重复前几集已经演过的冲突套路，必须严格遵守上述全剧记忆归档中的人物状态与道具归属，把主线关系往前推进一步。\n"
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
    allowed_characters: str = "",
    allowed_locations: str = "",
    strict_cast_location: bool = True,
    series_memory: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Build prompts for writing a full ready-to-shoot sequel script matching the user's format."""
    cast_text = (allowed_characters or project.recurring_characters or "").strip()
    loc_text = (allowed_locations or project.recurring_locations or "").strip()

    extra_constraint = ""
    if strict_cast_location and (cast_text or loc_text):
        parts = []
        if cast_text:
            parts.append(
                f"5. 【出镜人物硬红线】本集出镜角色严格限定在「{cast_text}」以内，严禁出现任何额外出镜演员或路人；外部信息一律用手机消息/电话免提/口述处理。"
            )
        if loc_text:
            parts.append(
                f"6. 【拍摄场景硬红线】全片场景严格限定在「{loc_text}」以内，严禁切去任何未授权的新场地。"
            )
        extra_constraint = "\n" + "\n".join(parts)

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
        f"{extra_constraint}"
    )

    plan = prev_episode.get("plan") or {}
    cont = plan.get("continuity") or {}
    prev_lbl = prev_episode.get("episode_label") or "EP01"
    prev_title = prev_episode.get("episode_title") or ""
    mins, secs = divmod(max(30, target_duration_sec), 60)

    memory_block = format_series_memory_block(series_memory)
    user_prompt = (
        f"【项目档案】\n"
        f"- 系列名：{project.name}\n"
        f"- 集数：{next_episode_label}（目标时长约 {mins} 分 {secs} 秒）\n"
        f"- 本集限定拍摄环境：{loc_text or '延续前作'}\n"
        f"- 本集限定出镜人物：{cast_text or '延续前作'}\n"
        f"- 风格定位：{project.style_reference or '克制写实、强潜台词'}\n\n"
        f"{memory_block}"
        f"【紧邻上一集回顾：{prev_lbl}《{prev_title}》】\n"
        f"- 剧情摘要：{cont.get('episode_summary') or ''}\n"
        f"- 结尾钩子：{cont.get('ending_hook') or ''}\n"
        f"- 人物状态：{'；'.join(cont.get('character_states') or [])}\n"
        f"- 关键道具去向：{'；'.join(cont.get('key_props_state') or [])}\n"
        f"- 上一集原剧本参考：\n{(prev_episode.get('raw_script') or '')[:1800]}\n\n"
        f"【本集剧情方向 / 创作者要求】\n"
        f"{user_idea.strip() or '请自由发挥，紧接上一集结尾钩子写出最具张力和反转的续集。'}\n\n"
        f"请严格遵守全剧定稿记忆归档（不穿帮、不重复前集冲突），直接输出 {next_episode_label} 的完整剧本："
    )
    return system_prompt, user_prompt
