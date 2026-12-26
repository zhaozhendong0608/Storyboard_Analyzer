"""简约工作台（/workspace/simple#video）多模态视频拆解 Prompt 与结构化 Schema。"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field

PROMPT_VERSION = "simple_video_v4"


class VideoContentSegment(BaseModel):
    """视频内容脉络段落（支持简约模式代表性时间点与专业模式精确时间范围）。"""

    title: str = Field(default="")
    description: str = Field(default="")
    start_time: float = Field(default=0.0)
    end_time: float | None = Field(default=None)
    time_type: str = Field(default="representative_point", description="representative_point | exact_range")
    evidence_frame_ids: list[int] = Field(default_factory=list)


class VideoOverview(BaseModel):
    """视频整体内容摘要。"""

    content: str = Field(default="未知", description="2~3句话描述视频主要讲了什么")
    theme: str = Field(default="未知", description="视频核心主题")


class VideoVisualStyle(BaseModel):
    """画面视觉风格分析。"""

    overall: str = Field(default="未知", description="整体视觉风格")
    color: str = Field(default="未知", description="色彩与色调")
    lighting: str = Field(default="未知", description="光线特点")
    composition: str = Field(default="未知", description="构图特点")


class VideoEditingStyle(BaseModel):
    """剪辑风格分析。"""

    pace: str = Field(default="未知", description="整体剪辑节奏")
    transition: str = Field(default="未知", description="镜头切换与转场方式")
    rhythm: str = Field(default="无法判断（未接入音轨）", description="音乐与剪辑节奏关系")
    structure: str = Field(default="未知", description="开头、中间、结尾组织方式")


class VideoAudioStyle(BaseModel):
    """音乐与声音分析（无音轨时严禁编造）。"""

    music: str = Field(default="无法判断（当前仅分析画面，未接入音轨）")
    emotion: str = Field(default="无法判断（未接入音轨）")
    ambient_sound: str = Field(default="无法判断（未接入音轨）")
    dialogue: str = Field(default="无法判断（未接入音轨）")
    sound_effects: str = Field(default="无法判断（未接入音轨）")


class VideoShotItem(BaseModel):
    """单个镜头拆解条目。"""

    shot_number: int = Field(default=1)
    start_time: float = Field(default=0.0)
    end_time: float = Field(default=0.0)
    description: str = Field(default="")
    shot_size: str = Field(default="未知")
    camera_angle: str = Field(default="未知")
    camera_movement: str = Field(default="未知")
    action: str = Field(default="")
    audio: str = Field(default="无法判断（未接入音轨）")


class SimpleVideoAnalysisReport(BaseModel):
    """简约模式视频智能拆解统一结构化报告。"""

    prompt_version: str = Field(default=PROMPT_VERSION)
    model: str = Field(default="")
    overview: VideoOverview = Field(default_factory=VideoOverview)
    content_segments: list[VideoContentSegment] = Field(default_factory=list)
    visual_style: VideoVisualStyle = Field(default_factory=VideoVisualStyle)
    editing_style: VideoEditingStyle = Field(default_factory=VideoEditingStyle)
    audio_style: VideoAudioStyle = Field(default_factory=VideoAudioStyle)
    shots: list[VideoShotItem] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _fmt_mmss(sec: float) -> str:
    s = max(0.0, float(sec or 0.0))
    m = int(s // 60)
    rem = s - m * 60
    return f"{m:02d}:{rem:04.1f}"


def build_simple_video_analysis_prompt(
    *,
    video_name: str,
    duration_sec: float,
    scene_count: int,
    frame_times: list[float],
    user_highlights: str = "",
    has_audio_track: bool = False,
) -> str:
    """构建简约模式多模态视频理解主 Prompt（版本：simple_video_v3，高质量技巧 + 真实切镜数据 + 严格反幻觉）。"""
    avg_sec = round(duration_sec / scene_count, 1) if duration_sec > 0 and scene_count > 0 else 0
    indexed_times = (
        "、".join(f"#{i + 1} {_fmt_mmss(t)}" for i, t in enumerate(frame_times[:9]))
        if frame_times
        else "按拼图每格左上角编号与时间码"
    )

    lines = [
        "你是一位务实、克制的短视频与 Vlog 剪辑顾问。你的目标是让普通用户在 30 秒内看懂这条参考视频的拍摄与组织方法。",
        "",
        "【输入边界声明（必须严格遵守）】",
        "1. 你看到的**仅仅是 9 张静态关键帧拼图**（编号 #1~#9，每格左上角印有精确时间码），**不是完整视频，也没有任何音频**。",
        f"2. 拼图各格精确编号与时间戳：{indexed_times}（严禁引用不存在的编号或篡改时间戳）。",
        f"3. 前端真实检测到的客观切镜数据：总时长 {round(duration_sec, 1)} 秒，检测到 {scene_count} 次明显画面切换"
        + (f"，平均切镜间隔约 {avg_sec} 秒/次" if avg_sec else "")
        + "。剪辑频率必须严格引用这组真实数据，严禁根据 9 张图自行编造切镜次数或平均间隔。",
        "",
        "【严禁幻觉与空泛套话红线】",
        "- 严禁根据静态图片断言无法确认的摄影参数与设备：长时间曝光、快门速度、ISO、光圈数值、具体焦距、三脚架、稳定器、特定相机/手机型号。",
        "- 严禁根据静态图片推测或编造：具体动态转场效果（淡入淡出、叠化、遮罩、缩放转场）、摄影机运动（推/拉/摇/移/跟拍）、慢动作/快放、音乐卡点、背景音乐、乐器、音效或对白。无法确认的内容必须标注「无法判断」。",
        "- 严禁使用「画面优美」「构图和谐」「节奏流畅」「代入感强」「视觉冲击力强」等无依据的空泛套话。",
        "- 「内容脉络」（content_segments）：按实际观察顺序动态划分为 2~5 段（不写逐帧流水账、不编造未观察到的事件、不重复概述），每段必须提供简短标题、1~2句描述、代表性时间点 start_time（秒，取自对应关键帧）、end_time 填 null、evidence_frame_ids 填对应格子编号数组（如 [1, 2]）。",
        "- 「值得学习的技巧」（highlights）：严禁只描述画面内容，也严禁编造摄影参数！每条必须包含「技巧名称 + 为什么有用的解释 + 对应关键帧编号和时间戳」，不超过两句话，不足 3 条有依据的技巧允许少于 3 条：",
        "  - 错误示例：「#2 01:17.9 显示了一个人在海边跑步。」或「通过长时间曝光展现自然美景。」",
        "  - 正确示例：「用人物动作增加画面活力：海边跑步的画面通过人物活动增强旅行参与感。（#2 01:17.9）」",
        "- 不要求输出逐镜头拆解，shots 字段直接留空数组 []。",
        "",
        "请严格输出一个合法的 JSON 对象（不要输出多余解释）：",
        """{
  "overview": {
    "content": "1~2句大白话说明视频主要讲了什么、出现了哪些具体人物与场景（不编造身份与背景）",
    "theme": "一句话核心主题"
  },
  "content_segments": [
    {
      "title": "简短段落标题（如：海边活动）",
      "description": "1~2句说明该部分实际观察到的人物、场景、动作或事件",
      "start_time": 15.0,
      "end_time": null,
      "time_type": "representative_point",
      "evidence_frame_ids": [1, 2]
    }
  ],
  "visual_style": {
    "overall": "整体视觉风格（通俗表达，不堆砌术语）",
    "color": "色彩与色调（结合具体画面颜色）",
    "lighting": "光线特点（如自然日光/室内暖光，无法判断写无法判断）",
    "composition": "构图与景别分布特点（结合具体 #编号 说明远景/中景/特写搭配）"
  },
  "editing_style": {
    "pace": "严格基于真实切镜数据区分「平均切镜间隔」与「整体节奏初步判断」（无足够证据则写初步判断/无法确定）",
    "transition": "仅说明静态画面可见的场景/景别跨度；具体动态转场效果标注无法判断",
    "rhythm": "未分析（仅基于 9 张静态关键帧，无音轨）",
    "structure": "开头(#1~#2)、中段(#3~#7)、结尾(#8~#9)的画面组织方式"
  },
  "audio_style": {
    "music": "未分析",
    "emotion": "未分析",
    "ambient_sound": "未分析",
    "dialogue": "未分析",
    "sound_effects": "未分析"
  },
  "shots": [],
  "highlights": [
    "技巧名称：说明这样拍或组织画面为什么有用。（#编号 MM:SS.s）",
    "技巧名称：说明这样拍或组织画面为什么有用。（#编号 MM:SS.s）",
    "技巧名称：说明这样拍或组织画面为什么有用。（#编号 MM:SS.s）"
  ]
}""",
    ]
    if user_highlights.strip():
        lines.append(f"\n用户自己标出的重点关注：\n{user_highlights.strip()}")
    return "\n".join(lines)


def _extract_json_text(raw: str) -> str:
    text = (raw or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


_VAGUE_PHRASES = ("画面优美", "构图和谐", "节奏流畅", "极具代入感", "视觉冲击力强", "令人印象深刻")
_DYNAMIC_HALLUCINATIONS = ("淡入淡出", "叠化", "缩放转场", "遮罩转场", "运动匹配", "慢动作", "快放", "推轨", "跟拍", "推镜", "拉镜", "摇镜", "移镜", "踩点", "卡点")
_CAMERA_PARAM_HALLUCINATIONS = ("长时间曝光", "长曝光", "快门速度", "ISO", "光圈", "焦距", "三脚架", "稳定器")


def parse_simple_video_analysis(
    raw_text: str,
    *,
    model: str,
    duration_sec: float,
    scene_count: int = 0,
    frame_times: list[float] | None = None,
    has_audio_track: bool = False,
) -> SimpleVideoAnalysisReport:
    """解析并执行 Schema 校验与质量检查（内容脉络校验、真实切镜频率锁定、编号校验、防参数/动态/音频幻觉）。"""
    cleaned = _extract_json_text(raw_text)
    warnings: list[str] = []
    ft_list = list(frame_times or [])
    max_frame_idx = len(ft_list) if ft_list else 9

    try:
        parsed: dict[str, Any] = json.loads(cleaned)
        if not isinstance(parsed, dict):
            raise ValueError("顶层 JSON 非对象")
    except Exception:
        warnings.append("模型未返回严格 JSON，已自动降级为文本摘要展示。")
        return SimpleVideoAnalysisReport(
            model=model,
            overview=VideoOverview(content=(raw_text or "").strip()[:400] or "解析失败", theme="参考视频分析"),
            warnings=warnings,
        )

    # 1. 校验 content_segments（内容脉络）
    raw_segs = parsed.get("content_segments")
    clean_segs: list[dict[str, Any]] = []
    if isinstance(raw_segs, list):
        for seg in raw_segs[:6]:
            if not isinstance(seg, dict):
                continue
            title = str(seg.get("title") or "").strip()
            desc = str(seg.get("description") or "").strip()
            if not title and not desc:
                continue
            raw_ids = seg.get("evidence_frame_ids")
            valid_ids: list[int] = []
            if isinstance(raw_ids, list):
                for fid in raw_ids:
                    try:
                        n = int(fid)
                        if 1 <= n <= max_frame_idx and n not in valid_ids:
                            valid_ids.append(n)
                    except Exception:
                        continue
            # 简约模式优先用首个有效证据帧的真实时间戳，避免模型虚构时间
            st = float(seg.get("start_time") or 0.0)
            if not has_audio_track and valid_ids and ft_list and valid_ids[0] - 1 < len(ft_list):
                st = float(ft_list[valid_ids[0] - 1])
            elif duration_sec > 0:
                st = max(0.0, min(st, duration_sec))
            clean_segs.append(
                {
                    "title": title or "内容段落",
                    "description": desc,
                    "start_time": round(st, 1),
                    "end_time": None if not has_audio_track else (round(float(seg["end_time"]), 1) if seg.get("end_time") is not None else None),
                    "time_type": "representative_point" if not has_audio_track else "exact_range",
                    "evidence_frame_ids": valid_ids,
                }
            )
        clean_segs.sort(key=lambda x: x["start_time"])
    parsed["content_segments"] = clean_segs

    # 2. 限制 highlights 最多 3 条，并校验关键帧编号、摄影参数幻觉与空泛词
    raw_hl = parsed.get("highlights")
    clean_hl: list[str] = []
    if isinstance(raw_hl, list):
        for item in raw_hl:
            txt = str(item).strip()
            if not txt:
                continue
            for m in re.finditer(r"#(\d+)", txt):
                idx_num = int(m.group(1))
                if idx_num < 1 or idx_num > max_frame_idx:
                    warnings.append(f"技巧中引用了不存在的关键帧编号 #{idx_num}，已提示注意核对。")
            if any(vp in txt for vp in _VAGUE_PHRASES):
                warnings.append("检测到部分空泛描述词汇，建议结合具体画面微调。")
            if not has_audio_track and any(cp in txt for cp in _CAMERA_PARAM_HALLUCINATIONS):
                warnings.append("检测到静态画面无法确认的摄影参数/设备推测，已提示核对。")
            clean_hl.append(txt)
            if len(clean_hl) >= 3:
                break
    parsed["highlights"] = clean_hl

    # 3. 简约模式（无音轨、仅 9 帧静态拼图）：真实切镜频率锁定 + 严格防幻觉
    if not has_audio_track:
        parsed["audio_style"] = {
            "music": "未分析",
            "emotion": "未分析",
            "ambient_sound": "未分析",
            "dialogue": "未分析",
            "sound_effects": "未分析",
        }
        es = parsed.get("editing_style") if isinstance(parsed.get("editing_style"), dict) else {}

        # 用真实检测数据构建客观切镜频率，防止模型自行编造
        if duration_sec > 0 and scene_count > 0:
            avg_sec = round(duration_sec / scene_count, 1)
            es["pace"] = (
                f"全片约 {round(duration_sec, 1)} 秒，算法检测到 {scene_count} 次明显切换，平均约每 {avg_sec} 秒切换一次。"
                "整体节奏仅能初步判断，实际效果还与镜头内部动作和音乐有关。"
            )
        elif not es.get("pace"):
            es["pace"] = "无法确定（缺少切镜元数据）"

        # 拦截对动态转场/运镜/慢动作的不可靠推测
        trans_txt = str(es.get("transition") or "").strip()
        if not trans_txt or any(k in trans_txt for k in _DYNAMIC_HALLUCINATIONS):
            es["transition"] = "具体动态转场效果无法判断（仅基于 9 张静态关键帧，仅可见场景/景别切换）。"
        elif "无法判断" not in trans_txt:
            es["transition"] = f"{trans_txt}（注：具体动态转场效果无法判断）"

        es["rhythm"] = "未分析（仅基于 9 张静态关键帧，无音轨）"
        parsed["editing_style"] = es
        parsed["shots"] = []
        warnings.append("简约模式仅基于 9 张静态关键帧与算法切镜估计生成初步分析，音乐与动态运镜/转场未分析。")

    report = SimpleVideoAnalysisReport.model_validate(
        {
            "prompt_version": PROMPT_VERSION,
            "model": model,
            "overview": parsed.get("overview") if isinstance(parsed.get("overview"), dict) else {},
            "content_segments": parsed["content_segments"],
            "visual_style": parsed.get("visual_style") if isinstance(parsed.get("visual_style"), dict) else {},
            "editing_style": parsed.get("editing_style") if isinstance(parsed.get("editing_style"), dict) else {},
            "audio_style": parsed.get("audio_style") if isinstance(parsed.get("audio_style"), dict) else {},
            "shots": parsed.get("shots") if isinstance(parsed.get("shots"), list) else [],
            "highlights": parsed["highlights"],
            "warnings": list(dict.fromkeys(warnings)),
        }
    )
    return report


NATIVE_VIDEO_PROMPT_VERSION = "qwen_native_v2"

NATIVE_VIDEO_SYSTEM_PROMPT = """你是一位精通爆款短视频与 Vlog 拆解的视觉导演与计算影视学专家。
你的任务是将输入视频（含完整压缩画面、音轨及客观切镜统计）提炼为一份**极简、高信息密度、零幻觉**的双轨视听风格分析报告。

【核心反幻觉与工程约束】
1. **严禁逐镜流水账**：展示轨总字数严格控制在 600~800 字以内，只提炼全片逻辑与可复用规律。
2. **严禁脑补设备与百分比**：只陈述画面与音轨中真实观察到的信息。严禁把运动相机/高处自拍脑补成“无人机航拍”，严禁瞎猜“史诗管弦乐”等万能曲风，严禁凭空编造“占比 60%”等无依据百分比；无法确认时直接写“无法确认”。
3. **片尾 30 秒强制核查**：必须完整看到视频最后一秒，重点检查片尾最后 30 秒是否有快剪汇总、定格、黑屏字幕或题词收尾，严禁被前序画面覆盖而遗漏结尾。
4. **客观节奏对齐**：剪辑快慢节奏与平均镜长（ASL）必须严格以输入的【客观切镜统计】为基准，不得写反快慢分布。
5. **动态叙事结构路由**：自动识别视频类型并切换模块一的叙事框架：
   - 若为【旅行/生活/体验 Vlog】：采用「六幕式演进」（黄金钩子 → 破冰建立 → 体验升级 → 情绪收尾）。
   - 若为【知识科普/视觉叙事/口播】：采用「信息推进结构」（悬念钩子 → 问题/背景铺垫 → 核心论证与视觉化拆解 → 总结/升华收尾）。
6. **双轨输出**：先输出标准四维 Markdown 展示轨，再在文末附一段轻量级 ```json 数据轨（供自动化剪辑管线解析）。

【正反 Few-Shot 参考】
- 正确（克制、有据可查）：「开场 00:00-00:16 检测到 11 次切换（平均 1.5s/镜），用高能快剪建立期待；00:17-01:21 切镜放缓至 6.4s/镜，保留完整人物对话原声并压低 BGM。」
- 错误（严禁出现）：「全片采用无人机航拍占比 60%，搭配史诗感交响乐，画面优美、节奏流畅。」"""


def build_native_video_style_prompt(
    *,
    video_title: str,
    video_duration: str,
    extra_meta: str = "",
) -> str:
    """构建通义千问原生视频+音频双轨四维视听风格拆解 Prompt（qwen_native_v2）。"""
    meta_block = extra_meta.strip() or "（完整视频与音轨已随多模态输入附带）"
    return f"""请对目标视频（标题：{video_title or '未命名视频'}，总长：{video_duration or '未知'}）进行双轨视听风格拆解。

【预处理客观元数据（Input Context）】
{meta_block}

【输出轨道 1：展示轨（Markdown，总字数 600-800 字，四维固定结构）】

### 一、 视频内容与叙事结构（自动适配视频类型）
- **一句话定位**：概括核心人设/视角、主题与情绪主线。
- **叙事演进脉络**：根据视频类型自动选择「Vlog 六幕演进」或「科普/口播四段推进」，每段仅保留时间段、阶段名称及 1 句核心动作摘要（**必须完整覆盖至片尾最后 30 秒**）。

### 二、 画面与视觉包装风格
- **机位与视角**：基于真实画面概括主要视角（如第一人称手持/自拍、固定机位、空镜等）及视觉质感，不脑补未出现的器材。
- **图文包装风格**：提炼真实可见的视觉包装（如地标角标、字幕样式、定格框、价格贴纸、片尾题词等；无则写“极简无花字”）。

### 三、 核心剪辑手法
- **节奏呼吸感**：严格结合【预处理客观元数据】中的切镜次数与平均镜长（ASL），对比高频快剪区与长镜头留白区的分布规律。
- **转场逻辑**：概括实际观察到的转场方式（如硬切、叠化、动感模糊等）及其触发时机，无法确认的写“以硬切为主/无法确认”。

### 四、 音乐与声音设计
- **BGM 情绪分区**：基于真实音轨说明全片背景音乐分为几个阶段（曲风、能量变化及大致切换时间点；无 BGM 则明确说明）。
- **音画避让（Audio Ducking）与音效**：概括人声/对白出现时的 BGM 音量避让规律，以及纯画面段落的音乐节奏与关键音效（SFX）。

【输出轨道 2：数据轨（文末附加一段轻量 JSON 代码块，仅保留核心结构化字段）】
```json
{{
  "video_type": "travel_vlog | explainer_doc | talking_head | cinematic",
  "pacing_profile": "fast_slow_fast | steady | fast_cut | slow_cinematic",
  "avg_shot_length_sec": 0.0,
  "acts": [
    {{"name": "黄金钩子", "start": "00:00", "end": "00:16", "pacing_tag": "fast_cut"}}
  ],
  "bgm_segments": [
    {{"start": "00:00", "end": "02:47", "mood": "轻快松弛"}}
  ],
  "ducking_rules": "人声/互动原声出现时 BGM 自动下潜，空镜/快剪段推满 BGM"
}}
```"""

