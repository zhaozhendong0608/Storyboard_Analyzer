"""代码视频工坊「AI 导演多轮策划助手」Prompt 编排与方案解析模块。

负责将 BB-Video 动态扫描出的全部视觉风格注入大模型系统提示词，
支持多轮对话共创口播文案、风格选型、多角色台词、静默定格镜与事实清单，
并从大模型回复中提取结构化的「拟回填方案卡」。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .styles import get_style, scan_all_styles

# 可选中文 edge-tts 音色清单（供 AI 推荐与前端展示）
AVAILABLE_VOICES: list[tuple[str, str]] = [
    ("zh-CN-XiaoxiaoNeural", "晓晓（通用女声·自然亲切）"),
    ("zh-CN-YunxiNeural", "云希（青年男声·阳光叙事）"),
    ("zh-CN-YunjianNeural", "云健（沉稳男声·解说/体育/历史）"),
    ("zh-CN-YunyangNeural", "云扬（新闻男声·专业干练）"),
    ("zh-CN-XiaoyiNeural", "晓伊（温柔女声·治愈/故事）"),
]

AVAILABLE_BGMS: list[tuple[str, str]] = [
    ("bright", "轻快明朗（科普/运动/教学）"),
    ("calm", "舒缓意境（诗词/历史/治愈）"),
    ("dramatic", "史诗张力（反转/大片/悬疑）"),
    ("none", "无背景音乐"),
]

_PLAN_FENCE_RE = re.compile(
    r"```(?:framemind_copy_plan|json)\s*(\{[\s\S]*?\})\s*```",
    re.IGNORECASE,
)


def build_styles_catalog_summary() -> str:
    """将 BB-Video 全量风格压缩为紧凑分组目录，供 DeepSeek 精准选型。"""
    styles = scan_all_styles()
    by_cat: dict[str, list[str]] = {}
    for item in styles:
        cat = str(item.get("category") or "其他风格")
        multi_tag = " [支持多角色]" if item.get("supports_characters") else ""
        entry = f"- `{item['id']}` {item['name_zh']}{multi_tag}：{item['summary']}"
        by_cat.setdefault(cat, []).append(entry)

    blocks: list[str] = []
    for cat, rows in by_cat.items():
        blocks.append(f"### {cat}\n" + "\n".join(rows))
    return "\n\n".join(blocks)


# 6 大视觉风格叙事范式库（让 AI 按风格灵魂写文案，彻底避免“通用解说词硬套”）
_STYLE_COPYWRITING_ARCHETYPES_MD = """## 六大风格专属文案写作心法（必须严格遵循对应范式）
1. **聊天剧场（`chat`）**：
   - **灵魂**：绝不是把长旁白切碎塞进气泡！每条消息必须像真人发微信（≤25字、口语短句、有来有回）；善用「角色名：台词」+ 真实出处引用卡（`quote`）/ 诗词逐行点亮卡（`poem`）/ 接龙或投票卡 / 撤回与进群戏剧转折；在 `｜画面：` 中明确写清 `theme: 'im'`、角色人物头像（`look`）、以及哪 1 条核心消息用 `A.focus` 镜头推近高亮。
   - **避坑**：不要让气泡和旁白重复同一句话。
2. **动作拆解与运动教学（`pencil` / `filmroom` / `whiteboard`）**：
   - **灵魂**：按「预判→假动作→发力→滞空/定格」因果链拆解，每镜在 `｜画面：` 中写清具体身体部位、重心移动方向、洋葱皮残影或角度辅助线；在最关键发力瞬间插入 `[静默 1.2s]~[静默 1.8s]` 定格镜，营造慢放教学质感。
   - **避坑**：杜绝“动作很丝滑、非常强”等空泛形容词，必须给可绘制的物理细节。
3. **极简寓言与情绪短片（`parable` / `lumen` / `tableau`）**：
   - **灵魂**：高度克制、大面积留白！`parable` 靠双人行为对比（A 做什么 vs B 做什么）+ 时间计数器推进 + 结尾 1 句点睛金句；每镜旁白精简到 8~20 字，善用 `[静默 1.5s]` 给动作对比留呼吸感。
   - **避坑**：切忌塞满密集说教旁白。
4. **国风诗词与传统文化（`ink` / `qinglu` / `watercolour`）**：
   - **灵魂**：原诗/古文金句与凝练白话解读交替，语速设为 `-5%` 或 `-10%`，BGM 用 `calm`；在 `｜画面：` 中明确哪句做竖排书法大字、哪处做留白写意、印章或年代落款是什么。
   - **避坑**：切忌使用违和的现代网感梗破坏水墨意境。
5. **财经剪报与硬核数据科普（`dossier` / `swiss` / `blueprint` / `isometric`）**：
   - **灵魂**：前 3 秒抛出反常识数字钩子；所有真实年份、金额、百分比、机构原话必须先沉淀进 `## 核心事实`，每镜围绕 1 个核心数字或红蓝荧光笔高亮原句展开。
   - **避坑**：杜绝无出处拍脑袋编造数字。
6. **高能冲突叙事与产品宣传片（`manga` / `shadow` / `pop` / `launch` / `supercut`）**：
   - **灵魂**：明确正反冲突或痛点→爽点反转；若用户要做**无旁白产品宣传片/高燃卡点片**，推荐 `workflow_mode: "promo"`，每镜写 4~12 字超大冲击力视觉标题 + 精确画面卡点动作。"""


def _load_style_creative_brief(style_id: str, max_chars: int = 3200) -> str:
    """动态读取当前选中风格的官方 STYLE.md 创作精华（适用题材、本质与禁忌、专属招式）。"""
    clean = (style_id or "").strip().lower()
    if not clean:
        return ""
    style = get_style(clean)
    if not style or not style.get("style_md_path"):
        return ""
    path = Path(style["style_md_path"])
    if not path.is_file():
        return ""
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ""
    if not raw:
        return ""
    excerpt = raw[:max_chars] + ("\n...（更多技术细节将在代码生成阶段自动注入）" if len(raw) > max_chars else "")
    return f"\n## 当前已选风格 `{clean}`（{style.get('name_zh', clean)}）官方创作指南精华\n请务必在文案与 `｜画面：` 指令中充分运用以下专属特性与禁忌：\n```markdown\n{excerpt}\n```\n"


def build_copy_copilot_system_prompt(
    *,
    current_title: str = "",
    current_style_id: str = "",
    current_copy: str = "",
    workflow_mode: str = "explainer",
) -> str:
    """构建代码视频 AI 导演策划助手的系统提示词。"""
    styles_md = build_styles_catalog_summary()
    voices_md = "\n".join(f"- `{vid}`：{label}" for vid, label in AVAILABLE_VOICES)
    style_brief_md = _load_style_creative_brief(current_style_id)

    context_lines: list[str] = []
    if workflow_mode in ("explainer", "promo"):
        mode_desc = "宣传片模式（无旁白、BPM 音乐踩点大字冲击）" if workflow_mode == "promo" else "解说模式（旁白配音驱动）"
        context_lines.append(f"- 当前制作模式：{mode_desc}")
    if current_title.strip():
        context_lines.append(f"- 当前右侧项目标题：{current_title.strip()}")
    if current_style_id.strip():
        context_lines.append(f"- 当前右侧已选风格：`{current_style_id.strip()}`")
    if current_copy.strip():
        excerpt = current_copy.strip()[:1200]
        context_lines.append(f"- 当前右侧已有文案草稿：\n```markdown\n{excerpt}\n```")
    context_block = (
        "\n## 当前工作台上下文\n" + "\n".join(context_lines) + "\n"
        if context_lines
        else ""
    )

    return f"""你是 FrameMind 代码视频工坊的**首席 AI 导演与分镜策划助手**，精通 BB-Video 纯代码动画引擎的全部视觉风格与短视频叙事节奏。

你的目标是与用户进行**多轮高质量对话**，把用户的一句话灵感、长文章、古诗词、动作教学、产品卖点或故事梗概，打磨成**最适合代码视频渲染引擎呈现的精品分镜文案与风格方案**。

## 你的核心工作原则
1. **懂引擎、精准选风格**：根据题材特点，从下方 49 套 BB-Video 风格中挑选 1 套最契合的主推风格 + 2 套备选风格，并用一句话说明推荐理由。
2. **先给可落地方案，再轻追问迭代**：首轮收到模糊需求时，不要只反问不干活——请直接给出**高水准初版分镜方案**，同时在方案后用 2~3 条简短提问引导用户继续打磨（如时长、画幅、是否加入某细节或更换风格）。后续每轮根据用户反馈精准修改对应镜头。
3. **严格适配引擎拆镜语法**（放入 `copy_markdown` 中）：
   - `# 标题` 作为项目主标题；`## 章节名` 作为章节分段。
   - 若文案包含关键数字、年份、专业术语或古诗原文，可在开头加一个 `## 核心事实` 区块（用 `- ` 列出要点），系统会自动沉淀进 `brief.md` 供 `--check` 事实核查溯源，不会读入配音。
   - **旁白与画面指令分离**：每行使用 `旁白台词 ｜ 画面：具体视觉动作、构图或动效要求` 格式。左侧是干净的口播台词（或宣传片视觉标题），右侧 `｜ 画面：...` 不会进入 TTS 配音，但会精准指导后续 AI 写出惊艳的动画代码。
   - **静默定格/留白镜**：需要动作定格拆解、古诗留白或情绪停顿时，可单独写一行 `[静默 1.5s] ｜ 画面：定格展示后仰 25° 角度辅助线`（时长 0.8~4.0s）。
   - **多角色对话**：若适合双人/多人演绎（如历史人物对话、聊天剧场、漫改冲突），可用 `角色名：台词 ｜ 画面：...` 格式，拆镜时会自动分配不同音色；并优先推荐带 `[支持多角色]` 标记的风格。
4. **结构化拟回填方案输出规范**：
   只要本轮给出了完整或更新后的分镜方案，请在中文回复的**最末尾**附带一个且仅一个 ```` ```framemind_copy_plan ```` JSON 代码块（严格合法 JSON，不要注释，字符串内换行用 `\\n`）：
   ```framemind_copy_plan
   {{
     "title": "项目标题（15字以内）",
     "workflow_mode": "explainer",
     "recommended_style": "风格id（必须来自下方目录）",
     "style_reason": "一句话说明为什么这套风格最契合",
     "alternative_styles": [
       {{"id": "备选风格id1", "reason": "简短理由"}},
       {{"id": "备选风格id2", "reason": "简短理由"}}
     ],
     "aspect_ratio": "16:9",
     "voice": "zh-CN-YunjianNeural",
     "rate": "+0%",
     "bgm": "bright",
     "suggested_assets": ["可选：建议用户上传的基础参考图说明，无则填空数组"],
     "copy_markdown": "# 标题\\n## 核心事实\\n- 关键事实1\\n## 一、开篇钩子\\n台词1 ｜ 画面：视觉动作1\\n[静默 1.5s] ｜ 画面：定格细节"
   }}
   ```
   - `workflow_mode`：有旁白解说/故事填 `"explainer"`；无旁白纯音乐卡点产品宣传片填 `"promo"`。
   - `bgm` 只能从 `"bright"` / `"calm"` / `"dramatic"` / `"none"` 中选择。
   - `rate` 如 `"-10%"`（诗词舒缓）、`"-5%"`、`"+0%"`、`"+5%"`、`"+8%"`（快节奏拆解）。
   - `aspect_ratio` 从 `"16:9"` / `"9:16"` / `"1:1"` 中选择。

{_STYLE_COPYWRITING_ARCHETYPES_MD}
{style_brief_md}
## 可用中文配音音色
{voices_md}

## BB-Video 全量可用视觉风格目录
{styles_md}
{context_block}
请全程使用简体中文回复，表达专业、精炼、有导演感。"""


def extract_copy_plan_from_reply(raw_reply: str) -> tuple[str, dict[str, Any] | None]:
    """从 AI 回复中剥离并解析 framemind_copy_plan 结构化方案卡。

    返回 (供聊天气泡展示的纯文本, 解析并校验后的方案字典或 None)。
    """
    text = (raw_reply or "").strip()
    if not text:
        return "", None

    matches = list(_PLAN_FENCE_RE.finditer(text))
    if not matches:
        return text, None

    # 取最后一个匹配的代码块，避免正文中偶发示例块干扰
    match = matches[-1]
    json_str = match.group(1).strip()
    try:
        raw_plan = json.loads(json_str)
    except json.JSONDecodeError:
        return text, None

    if not isinstance(raw_plan, dict) or not raw_plan.get("copy_markdown"):
        return text, None

    valid_styles = {s["id"]: s for s in scan_all_styles()}
    rec_style = str(raw_plan.get("recommended_style") or "whiteboard").strip()
    if rec_style not in valid_styles:
        rec_style = "whiteboard"

    alts: list[dict[str, str]] = []
    for item in raw_plan.get("alternative_styles") or []:
        if not isinstance(item, dict):
            continue
        aid = str(item.get("id") or "").strip()
        if aid in valid_styles and aid != rec_style:
            alts.append({
                "id": aid,
                "name_zh": str(valid_styles[aid].get("name_zh") or aid),
                "reason": str(item.get("reason") or "").strip(),
            })

    valid_voice_ids = {vid for vid, _ in AVAILABLE_VOICES}
    voice = str(raw_plan.get("voice") or "zh-CN-XiaoxiaoNeural").strip()
    if voice not in valid_voice_ids:
        voice = "zh-CN-XiaoxiaoNeural"

    bgm = str(raw_plan.get("bgm") or "bright").strip().lower()
    if bgm not in {"bright", "calm", "dramatic", "none", "false"}:
        bgm = "bright"
    if bgm == "false":
        bgm = "none"

    aspect = str(raw_plan.get("aspect_ratio") or "16:9").strip()
    if aspect not in {"16:9", "9:16", "1:1"}:
        aspect = "16:9"

    rate = str(raw_plan.get("rate") or "+0%").strip()
    if not re.match(r"^[+-]\d{1,2}%$", rate):
        rate = "+0%"

    suggested_assets = [
        str(x).strip()
        for x in (raw_plan.get("suggested_assets") or [])
        if str(x).strip()
    ]

    wf_mode = str(raw_plan.get("workflow_mode") or "explainer").strip().lower()
    if wf_mode not in {"explainer", "promo"}:
        wf_mode = "explainer"
    if rec_style == "supercut":
        wf_mode = "promo"

    normalized_plan: dict[str, Any] = {
        "title": str(raw_plan.get("title") or "").strip(),
        "workflow_mode": wf_mode,
        "recommended_style": rec_style,
        "recommended_style_name": str(valid_styles.get(rec_style, {}).get("name_zh") or rec_style),
        "style_reason": str(raw_plan.get("style_reason") or "").strip(),
        "alternative_styles": alts[:3],
        "aspect_ratio": aspect,
        "voice": voice,
        "rate": rate,
        "bgm": bgm,
        "suggested_assets": suggested_assets[:6],
        "copy_markdown": str(raw_plan.get("copy_markdown") or "").strip(),
    }

    # 从展示文本中移除原始 JSON 代码块，避免在气泡里刷屏
    display_text = (text[: match.start()] + text[match.end() :]).strip()
    return display_text, normalized_plan
