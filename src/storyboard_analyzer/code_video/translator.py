"""上游脚本 / 剧情 / 纯文案 → 代码视频工程（brief.md + script.json）转译器。

当前阶段（T4.1）实现 Script Studio（GeneratedScriptPlan）转译，
后续 T4.2 / T4.5 将依次补充 Drama Studio 多角色转译与独立纯文案拆镜。
"""

from __future__ import annotations

import math
import re
from typing import Any

from .schemas import ScriptLineItem, SourcePlan, SourcePlanShot

MAX_SILENCE_SEC = 120.0
DEFAULT_SILENCE_SEC = 2.0


def _validate_duration_sec(
    raw_val: Any,
    *,
    field_name: str = "静默时长",
    default_sec: float = DEFAULT_SILENCE_SEC,
    max_sec: float = MAX_SILENCE_SEC,
) -> tuple[float, bool]:
    """校验时长合法性：缺值返回 (default_sec, False)；零/负数/非有限/超限明确抛出 ValueError。"""
    if raw_val is None or (isinstance(raw_val, str) and not raw_val.strip()):
        return round(default_sec, 3), False
    if isinstance(raw_val, bool):
        raise ValueError(f"{field_name}非法：{raw_val!r}")
    try:
        val = float(raw_val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name}无法解析为数字：{raw_val!r}") from exc
    if not math.isfinite(val):
        raise ValueError(f"{field_name}必须为有限数值：{raw_val!r}")
    if val <= 0:
        raise ValueError(f"{field_name}必须大于 0 秒，当前为：{val}")
    if val > max_sec:
        raise ValueError(f"{field_name}超过上限（{max_sec:.0f}s），当前为：{val}s")
    return round(val, 3), True


def _is_silent_text(text: str) -> bool:
    """判断台词字段是否为无台词/静默占位。"""
    clean = (text or "").strip()
    if not clean:
        return True
    markers = ("无台词", "静默", "纯画面", "无旁白", "（无）", "(无)", "无")
    return clean in markers or (clean.startswith("（无") and clean.endswith("）"))


def normalize_script_plan_to_source_plan(
    plan: Any,
    *,
    voice: str = "zh-CN-XiaoxiaoNeural",
    style_id: str = "whiteboard",
    workflow_mode: str = "explainer",
) -> SourcePlan:
    """将 Script Studio 的 GeneratedScriptPlan 标准化为版本化 SourcePlan。"""
    data = plan.model_dump() if hasattr(plan, "model_dump") else dict(plan)
    titles = data.get("title_suggestions") or ["未命名脚本视频"]
    main_title = str(titles[0]).strip() or "未命名脚本视频"
    hook_plan = data.get("hook_plan") or {}
    shots = data.get("shots") or []
    warnings: list[str] = []
    norm_shots: list[SourcePlanShot] = []

    opening_line = str(hook_plan.get("opening_line", "")).strip()
    first_shot_spoken = str((shots[0] if shots else {}).get("spoken_or_vo", "")).strip()
    if opening_line and not _is_silent_text(opening_line):
        if first_shot_spoken and opening_line == first_shot_spoken:
            warnings.append("opening_line 与首镜台词完全重复，已自动去重避免重复配音")
        else:
            norm_shots.append(
                SourcePlanShot(
                    source_shot_id="hook",
                    line_id="shot_00_hook",
                    order=1,
                    chapter="开篇钩子",
                    estimated_duration_sec=3.0,
                    duration_known=False,
                    spoken_or_vo=opening_line,
                    voice=voice.strip() or "zh-CN-XiaoxiaoNeural",
                    style_reference_note=str(hook_plan.get("hook_editing_note", "")).strip(),
                )
            )

    last_location = ""
    for idx, shot in enumerate(shots, start=1):
        line_id = f"shot_{idx:02d}"
        raw_sid = shot.get("shot_id")
        source_sid: int | str = raw_sid if raw_sid is not None and str(raw_sid).strip() != "" else idx
        loc_id = str(shot.get("location_id", "")).strip()
        chapter = loc_id if (loc_id and loc_id != last_location and loc_id != "TRANSIT") else ""
        if chapter:
            last_location = chapter

        spoken = str(shot.get("spoken_or_vo", "")).strip()
        visual = str(shot.get("visual_action", "")).strip()
        is_silent = _is_silent_text(spoken)
        est_dur, dur_known = _validate_duration_sec(
            shot.get("estimated_duration_sec"),
            field_name=f"镜头 {source_sid} 时长",
            default_sec=DEFAULT_SILENCE_SEC if is_silent else 3.0,
        )

        norm_shots.append(
            SourcePlanShot(
                source_shot_id=source_sid,
                line_id=line_id,
                order=len(norm_shots) + 1,
                chapter=chapter,
                estimated_duration_sec=est_dur,
                silence_sec=est_dur if is_silent else None,
                is_silent=is_silent,
                duration_known=dur_known,
                shot_size=str(shot.get("shot_size", "")).strip(),
                camera_angle=str(shot.get("camera_angle", "")).strip(),
                camera_movement=str(shot.get("camera_movement", "")).strip(),
                composition_guide=str(shot.get("composition_guide", "")).strip(),
                visual_action=visual,
                spoken_or_vo="" if is_silent else spoken,
                voice=voice.strip() or "zh-CN-XiaoxiaoNeural",
                audio_and_sfx=str(shot.get("audio_and_sfx", "")).strip(),
                transition_out=str(shot.get("transition_out", "")).strip(),
                paired_transition_shot_id=shot.get("paired_transition_shot_id"),
                style_reference_note=str(shot.get("style_reference_note", "")).strip(),
                locked_fields=list(shot.get("locked_fields") or []),
            )
        )

    target_dur = data.get("target_duration_sec")
    return SourcePlan(
        source_type="script_studio",
        title=main_title,
        target_duration_sec=float(target_dur) if target_dur is not None else None,
        style_id=style_id.strip() or "whiteboard",
        workflow_mode="promo" if workflow_mode == "promo" else "explainer",
        warnings=warnings,
        shots=norm_shots,
    )


def translate_script_plan_with_source_plan(
    plan: Any,
    *,
    voice: str = "zh-CN-XiaoxiaoNeural",
    bgm: str | bool = "bright",
    style_fingerprint: dict[str, Any] | None = None,
    style_id: str = "whiteboard",
) -> tuple[str, dict[str, Any], SourcePlan]:
    """将 Script Studio 的 GeneratedScriptPlan 转译为 (brief_md, script_json_dict, source_plan)。"""
    data = plan.model_dump() if hasattr(plan, "model_dump") else dict(plan)
    titles = data.get("title_suggestions") or ["未命名脚本视频"]
    source_plan = normalize_script_plan_to_source_plan(plan, voice=voice, style_id=style_id)

    lines: list[ScriptLineItem] = []
    brief_facts: list[str] = [
        f"# {source_plan.title}",
        "",
        "## 事实与视觉要点（供 --check 事实核查溯源）",
        f"- 标题备选：{' / '.join(str(t) for t in titles)}",
        f"- 目标时长：{data.get('target_duration_sec', 60)} 秒",
    ]
    if style_fingerprint:
        avg_ms = style_fingerprint.get("avg_shot_duration_ms", 3000)
        hook_ms = style_fingerprint.get("hook_avg_shot_ms", 1800)
        body_ms = style_fingerprint.get("body_avg_shot_ms", 0)
        if body_ms and float(body_ms) > 0:
            brief_facts.append(
                f"- 目标节奏 DNA：前 30 秒均值 {hook_ms}ms/镜，主体均值 {body_ms}ms/镜，全片均值 {avg_ms}ms/镜"
            )
        else:
            brief_facts.append(
                f"- 目标节奏 DNA：前 30 秒均值 {hook_ms}ms/镜，全片均值 {avg_ms}ms/镜"
            )
    for w in source_plan.warnings:
        brief_facts.append(f"- 提示：{w}")

    brief_copy: list[str] = ["", "## 文案与分镜逐镜对应"]

    for shot in source_plan.shots:
        if shot.is_silent:
            sil = shot.silence_sec or DEFAULT_SILENCE_SEC
            lines.append(
                ScriptLineItem(
                    id=shot.line_id,
                    text="",
                    chapter=shot.chapter,
                    silence=sil,
                )
            )
            brief_copy.append(f"- [{shot.line_id}] （静默画面 {sil:.1f}s）{shot.visual_action}")
        else:
            pause_after = 0.4 if shot.line_id == "shot_00_hook" else 0.0
            lines.append(
                ScriptLineItem(
                    id=shot.line_id,
                    text=shot.spoken_or_vo,
                    chapter=shot.chapter,
                    pause_after=pause_after,
                )
            )
            if shot.visual_action:
                brief_copy.append(f"- [{shot.line_id}] {shot.spoken_or_vo}｜画面：{shot.visual_action}")
            else:
                brief_copy.append(f"- [{shot.line_id}] {shot.spoken_or_vo}")

    if not lines:
        lines.append(ScriptLineItem(id="shot_01", text=source_plan.title, chapter="开篇"))

    script_json: dict[str, Any] = {
        "voice": voice.strip() or "zh-CN-XiaoxiaoNeural",
        "rate": "+0%",
        "lead_in": 1.6,
        "gap": 0.35,
        "tail": 1.5,
        "bgm": bgm,
        "lines": [item.to_bb_dict() for item in lines],
    }
    brief_md = "\n".join(brief_facts + brief_copy) + "\n"
    return brief_md, script_json, source_plan


def translate_script_plan_to_code_video(
    plan: Any,
    *,
    voice: str = "zh-CN-XiaoxiaoNeural",
    bgm: str | bool = "bright",
    style_fingerprint: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """将 Script Studio 的 GeneratedScriptPlan 转译为 (brief_md, script_json_dict)。"""
    brief_md, script_json, _ = translate_script_plan_with_source_plan(
        plan,
        voice=voice,
        bgm=bgm,
        style_fingerprint=style_fingerprint,
    )
    return brief_md, script_json


# 剧情工坊多角色自动分配的中文音色池
_DRAMA_VOICE_POOL = [
    "zh-CN-XiaoxiaoNeural",
    "zh-CN-YunxiNeural",
    "zh-CN-XiaoyiNeural",
    "zh-CN-YunjianNeural",
    "zh-CN-YunyangNeural",
    "zh-CN-liaoning-XiaobeiNeural",
]


def normalize_drama_episode_to_source_plan(
    episode: Any,
    *,
    characters: list[Any] | None = None,
    voice_map: dict[str, str] | None = None,
    style_id: str = "chat",
) -> SourcePlan:
    """将 Drama Studio 的单集分镜标准化为版本化 SourcePlan（完整保留剧情三字段与原镜号）。"""
    ep = episode.model_dump() if hasattr(episode, "model_dump") else dict(episode)
    title = str(ep.get("episode_title") or ep.get("title") or "未命名剧情短片").strip()
    shots = ep.get("shots") or []

    assigned_voices: dict[str, str] = dict(voice_map or {})
    pool_idx = 0

    def _voice_for(speaker_name: str) -> str:
        nonlocal pool_idx
        sp = speaker_name.strip()
        if not sp or sp in ("无台词", "旁白", "画外音"):
            return _DRAMA_VOICE_POOL[0]
        if sp not in assigned_voices:
            assigned_voices[sp] = _DRAMA_VOICE_POOL[pool_idx % len(_DRAMA_VOICE_POOL)]
            pool_idx += 1
        return assigned_voices[sp]

    if characters:
        for ch in characters:
            cd = ch.model_dump() if hasattr(ch, "model_dump") else dict(ch)
            cname = str(cd.get("name", "")).strip()
            if cname:
                _voice_for(cname)

    norm_shots: list[SourcePlanShot] = []
    last_block = ""
    for idx, shot in enumerate(shots, start=1):
        line_id = f"shot_{idx:02d}"
        raw_sid = shot.get("shot_id")
        source_sid: int | str = raw_sid if raw_sid is not None and str(raw_sid).strip() != "" else idx
        block = str(shot.get("scene_block", "")).strip()
        chapter = block if (block and block != last_block) else ""
        if chapter:
            last_block = chapter

        speaker = str(shot.get("speaker", "")).strip()
        dialogue = str(shot.get("dialogue", "")).strip()
        cam_move = str(shot.get("camera_angle_and_movement", "")).strip()
        vis_act = str(shot.get("visual_and_acting", "")).strip()
        act_cue = str(shot.get("acting_cue", "")).strip()
        is_silent = _is_silent_text(dialogue)
        est_dur, dur_known = _validate_duration_sec(
            shot.get("estimated_duration_sec"),
            field_name=f"剧情镜头 {source_sid} 时长",
            default_sec=DEFAULT_SILENCE_SEC if is_silent else 3.0,
        )

        norm_shots.append(
            SourcePlanShot(
                source_shot_id=source_sid,
                line_id=line_id,
                order=idx,
                chapter=chapter,
                estimated_duration_sec=est_dur,
                silence_sec=est_dur if is_silent else None,
                is_silent=is_silent,
                duration_known=dur_known,
                shot_size=str(shot.get("shot_size", "")).strip(),
                camera_angle=str(shot.get("camera_angle", "")).strip(),
                camera_movement=str(shot.get("camera_movement", "")).strip(),
                camera_angle_and_movement=cam_move,
                visual_action=vis_act or act_cue,
                visual_and_acting=vis_act,
                acting_cue=act_cue,
                spoken_or_vo="" if is_silent else dialogue,
                speaker=speaker,
                voice="" if is_silent else _voice_for(speaker),
                audio_and_sfx=str(shot.get("audio_and_sfx", "")).strip(),
                transition_out=str(shot.get("transition_out", "")).strip(),
                paired_transition_shot_id=shot.get("paired_transition_shot_id"),
                style_reference_note=str(shot.get("style_reference_note", "")).strip(),
                locked_fields=list(shot.get("locked_fields") or []),
            )
        )

    return SourcePlan(
        source_type="drama_studio",
        title=title,
        style_id=style_id.strip() or "chat",
        workflow_mode="explainer",
        shots=norm_shots,
    )


def translate_drama_episode_with_source_plan(
    episode: Any,
    *,
    characters: list[Any] | None = None,
    voice_map: dict[str, str] | None = None,
    bgm: str | bool = "calm",
    style_id: str = "chat",
) -> tuple[str, dict[str, Any], SourcePlan]:
    """将 Drama Studio 的单集分镜与角色表转译为多音色 (brief_md, script_json_dict, source_plan)。"""
    source_plan = normalize_drama_episode_to_source_plan(
        episode,
        characters=characters,
        voice_map=voice_map,
        style_id=style_id,
    )

    brief_lines: list[str] = [f"# {source_plan.title}", "", "## 出场人物与音色映射"]
    seen_speakers: dict[str, str] = {}
    for s in source_plan.shots:
        if s.speaker and s.voice and s.speaker not in seen_speakers:
            seen_speakers[s.speaker] = s.voice
    if characters:
        for ch in characters:
            cd = ch.model_dump() if hasattr(ch, "model_dump") else dict(ch)
            cname = str(cd.get("name", "")).strip()
            if cname:
                v = seen_speakers.get(cname, _DRAMA_VOICE_POOL[0])
                role = cd.get("role", "配角")
                style = cd.get("speaking_style", "")
                brief_lines.append(f"- {cname}（{role}，音色：{v}）{f'：{style}' if style else ''}")

    brief_lines.extend(["", "## 逐镜台词与表演调度"])

    lines: list[ScriptLineItem] = []
    for shot in source_plan.shots:
        acting = shot.acting_cue or shot.visual_and_acting or shot.visual_action
        if shot.is_silent:
            sil = shot.silence_sec or DEFAULT_SILENCE_SEC
            lines.append(
                ScriptLineItem(
                    id=shot.line_id,
                    text="",
                    chapter=shot.chapter,
                    speaker=shot.speaker,
                    silence=sil,
                )
            )
            brief_lines.append(f"- [{shot.line_id}] （静默 {sil:.1f}s）{acting}")
        else:
            lines.append(
                ScriptLineItem(
                    id=shot.line_id,
                    text=shot.spoken_or_vo,
                    chapter=shot.chapter,
                    speaker=shot.speaker,
                    voice=shot.voice or _DRAMA_VOICE_POOL[0],
                )
            )
            prefix = f"{shot.speaker}：" if shot.speaker else ""
            brief_lines.append(f"- [{shot.line_id}] {prefix}{shot.spoken_or_vo}｜表演：{acting}")

    if not lines:
        lines.append(ScriptLineItem(id="shot_01", text=source_plan.title, chapter="开场"))

    script_json: dict[str, Any] = {
        "voice": _DRAMA_VOICE_POOL[0],
        "rate": "+0%",
        "lead_in": 1.2,
        "gap": 0.28,
        "tail": 1.5,
        "bgm": bgm,
        "lines": [item.to_bb_dict() for item in lines],
    }
    return "\n".join(brief_lines) + "\n", script_json, source_plan


def translate_drama_episode_to_code_video(
    episode: Any,
    *,
    characters: list[Any] | None = None,
    voice_map: dict[str, str] | None = None,
    bgm: str | bool = "calm",
) -> tuple[str, dict[str, Any]]:
    """将 Drama Studio 的单集分镜与角色表转译为多音色 (brief_md, script_json_dict)。"""
    brief_md, script_json, _ = translate_drama_episode_with_source_plan(
        episode,
        characters=characters,
        voice_map=voice_map,
        bgm=bgm,
    )
    return brief_md, script_json


_MD_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+)$")
_MD_LIST_PREFIX_RE = re.compile(r"^(?:[-*+]\s+|\d+[.、)]\s+)")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?])\s*")
_VISUAL_CUE_SPLIT_RE = re.compile(r"\s*[｜|]\s*(?:画面|视觉|动效|镜头)\s*[:：]\s*")
_SILENCE_MARKER_RE = re.compile(
    r"^(?:\[|【|\(|（)\s*(?:静默|定格|留白|空镜|停顿)\s*(\d+(?:\.\d+)?)\s*(?:s|秒)?\s*(?:\]|】|\)|）)$",
    re.IGNORECASE,
)
_SPEAKER_LINE_RE = re.compile(r"^([^\s:：，。！？!?【】\[\]()（）]{1,10})\s*[:：]\s*(.+)$")
_FACTS_HEADING_KEYWORDS = ("核心事实", "事实清单", "事实与数据", "数据来源", "事实核查")
_NON_SPEAKER_PREFIXES = {
    "第一步", "第二步", "第三步", "第四步", "第五步",
    "步骤一", "步骤二", "步骤三", "注意", "提示", "总结",
    "结论", "核心", "要点", "背景", "解析", "赏析", "译文",
    "原诗", "原文", "例子", "例如", "比如", "重点", "时间",
    "数据", "地点", "说明", "备注", "画外", "场景", "字幕",
}


def _parse_speaker_prefix(text: str) -> tuple[str, str]:
    """尝试从台词行中提取「角色名：台词」，过滤常见非角色前缀。"""
    m = _SPEAKER_LINE_RE.match(text)
    if not m:
        return "", text
    cand = m.group(1).strip()
    body = m.group(2).strip()
    if not cand or not body:
        return "", text
    if cand in _NON_SPEAKER_PREFIXES or re.match(r"^(?:第[一二三四五六七八九十\d]+[步镜幕节集]?|\d+)$", cand):
        return "", text
    return cand, body


def translate_raw_copy_to_code_video(
    raw_text: str,
    *,
    title: str = "",
    voice: str = "zh-CN-XiaoxiaoNeural",
    rate: str = "+0%",
    bgm: str | bool = "bright",
    max_chars_per_shot: int = 58,
) -> tuple[str, dict[str, Any]]:
    """将纯文本或 Markdown 文案拆镜转译为 (brief_md, script_json_dict)。

    支持扩展语法：
    - `# 标题` / `## 章节名`：提取主标题与章节分段
    - `## 核心事实` 区块：直接沉淀到 `brief.md` 供 `--check` 溯源，不拆为 TTS 镜头
    - `旁白 ｜ 画面：视觉动作`：旁白进 `script.json`，画面指令进 `brief.md`
    - `[静默 1.5s] ｜ 画面：动作定格`：生成静默/定格镜头（`silence`）
    - `角色名：台词`：当检测到 >= 2 个角色时自动分配多音色
    """
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("导入的文案内容不能为空")

    inferred_title = title.strip()
    pending_chapter = ""
    in_facts_section = False
    fact_items: list[str] = []
    # (chapter, speaker, text, visual_cue, silence_sec)
    parsed_items: list[tuple[str, str, str, str, float | None]] = []

    for raw_line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        hm = _MD_HEADING_RE.match(line)
        if hm:
            level = len(hm.group(1))
            heading_text = hm.group(2).strip()
            if level == 1 and not inferred_title:
                inferred_title = heading_text
                in_facts_section = False
            elif any(kw in heading_text for kw in _FACTS_HEADING_KEYWORDS):
                in_facts_section = True
            else:
                in_facts_section = False
                pending_chapter = heading_text[:12]
            continue

        clean_line = _MD_LIST_PREFIX_RE.sub("", line).strip()
        if not clean_line:
            continue

        if in_facts_section:
            fact_items.append(clean_line)
            continue

        # 1. 分离「｜画面：...」视觉指令
        parts_vc = _VISUAL_CUE_SPLIT_RE.split(clean_line, maxsplit=1)
        spoken_part = parts_vc[0].strip()
        visual_cue = parts_vc[1].strip() if len(parts_vc) > 1 else ""

        # 1.5 独立画面行（仅有「｜画面：...」或「画面：...」而无旁白）：附着到上一条有效镜头，无前条时明确报错
        if not spoken_part and visual_cue:
            if parsed_items and not pending_chapter:
                prev_ch, prev_sp, prev_txt, prev_vc, prev_sil = parsed_items[-1]
                merged_vc = f"{prev_vc}；{visual_cue}" if prev_vc else visual_cue
                parsed_items[-1] = (prev_ch, prev_sp, prev_txt, merged_vc, prev_sil)
                continue
            raise ValueError(f"第 {raw_line_no} 行存在孤立的画面指令（无前置有效镜头或跨章节）：{clean_line}")

        # 2. 检查是否为静默 / 定格 / 留白镜头
        sm = _SILENCE_MARKER_RE.match(spoken_part)
        if sm:
            dur, _ = _validate_duration_sec(sm.group(1), field_name="文案静默时长")
            parsed_items.append((pending_chapter, "", "", visual_cue, dur))
            pending_chapter = ""
            continue

        if not spoken_part:
            continue

        # 3. 检查是否带「角色名：台词」前缀
        speaker, dialogue_text = _parse_speaker_prefix(spoken_part)

        if len(dialogue_text) <= max_chars_per_shot:
            parsed_items.append((pending_chapter, speaker, dialogue_text, visual_cue, None))
            pending_chapter = ""
        else:
            # 超长段落按句末标点拆分成节奏更紧凑的独立镜头
            parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(dialogue_text) if p.strip()]
            buf = ""
            first_chunk = True
            for p in parts:
                if buf and len(buf) + len(p) > max_chars_per_shot:
                    parsed_items.append((pending_chapter, speaker, buf, visual_cue if first_chunk else "", None))
                    pending_chapter = ""
                    first_chunk = False
                    buf = p
                else:
                    buf = f"{buf}{p}" if buf else p
            if buf:
                parsed_items.append((pending_chapter, speaker, buf, visual_cue if first_chunk else "", None))
                pending_chapter = ""

    if not parsed_items:
        raise ValueError("未能从文案中解析出有效旁白句子")

    # 仅当文案中出现 >= 2 个不同角色时启用多角色音色分配，避免普通解说文案误判
    distinct_speakers: list[str] = []
    for _, sp, _, _, _ in parsed_items:
        if sp and sp not in distinct_speakers:
            distinct_speakers.append(sp)
    enable_multi_voice = len(distinct_speakers) >= 2

    default_voice = voice.strip() or "zh-CN-XiaoxiaoNeural"
    speaker_voice_map: dict[str, str] = {}
    if enable_multi_voice:
        voice_pool = [default_voice] + [v for v in _DRAMA_VOICE_POOL if v != default_voice]
        for idx_sp, sp in enumerate(distinct_speakers):
            speaker_voice_map[sp] = voice_pool[idx_sp % len(voice_pool)]

    first_spoken = next((t for _, _, t, _, sil in parsed_items if t and sil is None), "")
    final_title = inferred_title or (first_spoken[:18] if first_spoken else "导入文案项目")

    lines: list[ScriptLineItem] = []
    brief_lines: list[str] = [f"# {final_title}", ""]

    if fact_items:
        brief_lines.append("## 核心事实与数据（供 --check 事实核查溯源）")
        for fi in fact_items:
            brief_lines.append(f"- {fi}")
        brief_lines.append("")

    if enable_multi_voice:
        brief_lines.append("## 出场角色与音色映射")
        for sp, v in speaker_voice_map.items():
            brief_lines.append(f"- {sp}（音色：{v}）")
        brief_lines.append("")

    brief_lines.append("## 导入文案拆镜清单（供 --check 事实核查溯源）")

    for idx, (chapter, speaker, sentence, visual_cue, silence_sec) in enumerate(parsed_items, start=1):
        shot_id = f"shot_{idx:02d}"
        ch_tag = f"【{chapter}】" if chapter else ""
        vc_suffix = f"｜画面：{visual_cue}" if visual_cue else ""

        if silence_sec is not None:
            lines.append(
                ScriptLineItem(
                    id=shot_id,
                    text="",
                    chapter=chapter,
                    silence=silence_sec,
                )
            )
            brief_lines.append(f"- [{shot_id}] {ch_tag}（静默 {silence_sec:.1f}s）{vc_suffix}".strip())
        elif enable_multi_voice and speaker:
            lines.append(
                ScriptLineItem(
                    id=shot_id,
                    text=sentence,
                    chapter=chapter,
                    speaker=speaker,
                    voice=speaker_voice_map[speaker],
                )
            )
            brief_lines.append(f"- [{shot_id}] {ch_tag}{speaker}：{sentence}{vc_suffix}")
        else:
            # 单角色或未触发多角色模式：保留原文本（若有未触发多角色的冒号前缀则还原）
            full_sentence = f"{speaker}：{sentence}" if (speaker and not enable_multi_voice) else sentence
            lines.append(
                ScriptLineItem(
                    id=shot_id,
                    text=full_sentence,
                    chapter=chapter,
                )
            )
            brief_lines.append(f"- [{shot_id}] {ch_tag}{full_sentence}{vc_suffix}")

    normalized_bgm: str | bool = False if (bgm is False or str(bgm).strip().lower() in ("false", "none", "")) else str(bgm).strip()
    normalized_rate = rate.strip() if re.match(r"^[+-]\d{1,2}%$", (rate or "").strip()) else "+0%"

    script_json: dict[str, Any] = {
        "voice": default_voice,
        "rate": normalized_rate,
        "lead_in": 1.6,
        "gap": 0.35,
        "tail": 1.5,
        "bgm": normalized_bgm,
        "lines": [item.to_bb_dict() for item in lines],
    }
    return "\n".join(brief_lines) + "\n", script_json


def translate_raw_copy_with_source_plan(
    raw_text: str,
    *,
    title: str = "",
    voice: str = "zh-CN-XiaoxiaoNeural",
    rate: str = "+0%",
    bgm: str | bool = "bright",
    style_id: str = "whiteboard",
    workflow_mode: str = "explainer",
    max_chars_per_shot: int = 58,
) -> tuple[str, dict[str, Any], SourcePlan]:
    """将纯文本或 Markdown 文案转译为 (brief_md, script_json_dict, source_plan)。
    单次解析同源构造 brief / script / source_plan，确保逐镜 visual_action 不丢失。
    """
    if style_id.strip() == "supercut" and workflow_mode != "promo":
        raise ValueError("风格 supercut 仅支持宣传片模式（promo），请切换制作模式或更换其他视觉风格。")

    brief_md, script_json = translate_raw_copy_to_code_video(
        raw_text,
        title=title,
        voice=voice,
        rate=rate,
        bgm=bgm,
        max_chars_per_shot=max_chars_per_shot,
    )
    # 从同源 brief_md 拆镜清单中提取每个 shot_id 对应的画面指令（精确按 [shot_XX] 匹配）
    visual_cue_by_shot: dict[str, str] = {}
    for b_line in brief_md.splitlines():
        m_shot = re.match(r"^\s*-\s*\[(shot_\d+)\]\s*(.+)$", b_line)
        if not m_shot:
            continue
        sid = m_shot.group(1)
        rest = m_shot.group(2)
        parts_vc = _VISUAL_CUE_SPLIT_RE.split(rest, maxsplit=1)
        if len(parts_vc) > 1 and parts_vc[1].strip():
            visual_cue_by_shot[sid] = parts_vc[1].strip()

    final_title = title.strip() or (brief_md.splitlines()[0].lstrip("# ").strip() if brief_md else "导入文案项目")
    shots: list[SourcePlanShot] = []
    for idx, line in enumerate(script_json.get("lines") or [], start=1):
        line_id = str(line.get("id") or f"shot_{idx:02d}")
        is_sil = "silence" in line and not str(line.get("text", "")).strip()
        sil_val = float(line["silence"]) if is_sil else None
        shots.append(
            SourcePlanShot(
                source_shot_id=idx,
                line_id=line_id,
                order=idx,
                chapter=str(line.get("chapter") or ""),
                estimated_duration_sec=sil_val,
                silence_sec=sil_val,
                is_silent=is_sil,
                duration_known=is_sil,
                spoken_or_vo="" if is_sil else str(line.get("text") or ""),
                visual_action=visual_cue_by_shot.get(line_id, ""),
                voice=str(line.get("voice") or script_json.get("voice") or ""),
            )
        )
    source_plan = SourcePlan(
        source_type="raw_copy",
        title=final_title,
        style_id=style_id.strip() or "whiteboard",
        workflow_mode="promo" if workflow_mode == "promo" else "explainer",
        shots=shots,
    )
    return brief_md, script_json, source_plan
