"""上游脚本 / 剧情 / 纯文案 → 代码视频工程（brief.md + script.json）转译器。

当前阶段（T4.1）实现 Script Studio（GeneratedScriptPlan）转译，
后续 T4.2 / T4.5 将依次补充 Drama Studio 多角色转译与独立纯文案拆镜。
"""

from __future__ import annotations

import re
from typing import Any

from .schemas import ScriptLineItem


def _is_silent_text(text: str) -> bool:
    """判断台词字段是否为无台词/静默占位。"""
    clean = (text or "").strip()
    if not clean:
        return True
    markers = ("无台词", "静默", "纯画面", "无旁白", "（无）", "(无)", "无")
    return clean in markers or (clean.startswith("（无") and clean.endswith("）"))


def translate_script_plan_to_code_video(
    plan: Any,
    *,
    voice: str = "zh-CN-XiaoxiaoNeural",
    bgm: str | bool = "bright",
    style_fingerprint: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """将 Script Studio 的 GeneratedScriptPlan 转译为 (brief_md, script_json_dict)。"""
    data = plan.model_dump() if hasattr(plan, "model_dump") else dict(plan)
    titles = data.get("title_suggestions") or ["未命名脚本视频"]
    main_title = str(titles[0]).strip()
    hook_plan = data.get("hook_plan") or {}
    shots = data.get("shots") or []

    lines: list[ScriptLineItem] = []
    brief_facts: list[str] = [
        f"# {main_title}",
        "",
        "## 事实与视觉要点（供 --check 事实核查溯源）",
        f"- 标题备选：{' / '.join(str(t) for t in titles)}",
        f"- 目标时长：{data.get('target_duration_sec', 60)} 秒",
    ]
    if style_fingerprint:
        avg_ms = style_fingerprint.get("avg_shot_duration_ms", 3000)
        hook_ms = style_fingerprint.get("hook_avg_shot_ms", 1800)
        brief_facts.append(
            f"- 目标节奏 DNA：前 30 秒均值 {hook_ms}ms/镜，主体均值 {avg_ms}ms/镜"
        )

    brief_copy: list[str] = ["", "## 文案与分镜逐镜对应"]

    opening_line = str(hook_plan.get("opening_line", "")).strip()
    if opening_line and not _is_silent_text(opening_line):
        lines.append(
            ScriptLineItem(
                id="shot_00_hook",
                text=opening_line,
                chapter="开篇钩子",
                pause_after=0.4,
            )
        )
        brief_copy.append(f"- [shot_00_hook] {opening_line}")

    last_location = ""
    for idx, shot in enumerate(shots, start=1):
        shot_id = f"shot_{idx:02d}"
        loc_id = str(shot.get("location_id", "")).strip()
        chapter = loc_id if (loc_id and loc_id != last_location and loc_id != "TRANSIT") else ""
        if chapter:
            last_location = chapter

        spoken = str(shot.get("spoken_or_vo", "")).strip()
        visual = str(shot.get("visual_action", "")).strip()
        est_dur = float(shot.get("estimated_duration_sec", 3.0) or 3.0)

        if _is_silent_text(spoken):
            lines.append(
                ScriptLineItem(
                    id=shot_id,
                    text="",
                    chapter=chapter,
                    silence=round(max(0.8, min(est_dur, 4.0)), 2),
                )
            )
            brief_copy.append(f"- [{shot_id}] （静默画面 {est_dur:.1f}s）{visual}")
        else:
            lines.append(
                ScriptLineItem(
                    id=shot_id,
                    text=spoken,
                    chapter=chapter,
                )
            )
            brief_copy.append(f"- [{shot_id}] {spoken}｜画面：{visual}")

    if not lines:
        lines.append(ScriptLineItem(id="shot_01", text=main_title, chapter="开篇"))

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


def translate_drama_episode_to_code_video(
    episode: Any,
    *,
    characters: list[Any] | None = None,
    voice_map: dict[str, str] | None = None,
    bgm: str | bool = "calm",
) -> tuple[str, dict[str, Any]]:
    """将 Drama Studio 的单集分镜与角色表转译为多音色 (brief_md, script_json_dict)。"""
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

    brief_lines: list[str] = [f"# {title}", "", "## 出场人物与音色映射"]
    if characters:
        for ch in characters:
            cd = ch.model_dump() if hasattr(ch, "model_dump") else dict(ch)
            cname = str(cd.get("name", "")).strip()
            if cname:
                v = _voice_for(cname)
                role = cd.get("role", "配角")
                style = cd.get("speaking_style", "")
                brief_lines.append(f"- {cname}（{role}，音色：{v}）{f'：{style}' if style else ''}")

    brief_lines.extend(["", "## 逐镜台词与表演调度"])

    lines: list[ScriptLineItem] = []
    last_block = ""
    for idx, shot in enumerate(shots, start=1):
        shot_id = f"shot_{idx:02d}"
        block = str(shot.get("scene_block", "")).strip()
        chapter = block if (block and block != last_block) else ""
        if chapter:
            last_block = chapter

        speaker = str(shot.get("speaker", "")).strip()
        dialogue = str(shot.get("dialogue", "")).strip()
        acting = str(shot.get("acting_cue") or shot.get("visual_and_acting") or "").strip()
        est_dur = float(shot.get("estimated_duration_sec", 3.0) or 3.0)

        if _is_silent_text(dialogue):
            lines.append(
                ScriptLineItem(
                    id=shot_id,
                    text="",
                    chapter=chapter,
                    speaker=speaker,
                    silence=round(max(0.8, min(est_dur, 4.0)), 2),
                )
            )
            brief_lines.append(f"- [{shot_id}] （静默 {est_dur:.1f}s）{acting}")
        else:
            v = _voice_for(speaker)
            lines.append(
                ScriptLineItem(
                    id=shot_id,
                    text=dialogue,
                    chapter=chapter,
                    speaker=speaker,
                    voice=v,
                )
            )
            prefix = f"{speaker}：" if speaker else ""
            brief_lines.append(f"- [{shot_id}] {prefix}{dialogue}｜表演：{acting}")

    if not lines:
        lines.append(ScriptLineItem(id="shot_01", text=title, chapter="开场"))

    script_json: dict[str, Any] = {
        "voice": _DRAMA_VOICE_POOL[0],
        "rate": "+0%",
        "lead_in": 1.2,
        "gap": 0.28,
        "tail": 1.5,
        "bgm": bgm,
        "lines": [item.to_bb_dict() for item in lines],
    }
    return "\n".join(brief_lines) + "\n", script_json


_MD_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+)$")
_MD_LIST_PREFIX_RE = re.compile(r"^(?:[-*+]\s+|\d+[.、)]\s+)")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?])\s*")


def translate_raw_copy_to_code_video(
    raw_text: str,
    *,
    title: str = "",
    voice: str = "zh-CN-XiaoxiaoNeural",
    bgm: str | bool = "bright",
    max_chars_per_shot: int = 58,
) -> tuple[str, dict[str, Any]]:
    """将纯文本或 Markdown 文案直接拆镜转译为 (brief_md, script_json_dict)。"""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("导入的文案内容不能为空")

    inferred_title = title.strip()
    pending_chapter = ""
    raw_segments: list[tuple[str, str]] = []  # (chapter, sentence)

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        hm = _MD_HEADING_RE.match(line)
        if hm:
            level = len(hm.group(1))
            heading_text = hm.group(2).strip()
            if level == 1 and not inferred_title:
                inferred_title = heading_text
            else:
                pending_chapter = heading_text[:12]
            continue

        clean_line = _MD_LIST_PREFIX_RE.sub("", line).strip()
        if not clean_line:
            continue

        if len(clean_line) <= max_chars_per_shot:
            raw_segments.append((pending_chapter, clean_line))
            pending_chapter = ""
        else:
            # 超长段落按句末标点拆分成节奏更紧凑的独立镜头
            parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(clean_line) if p.strip()]
            buf = ""
            for p in parts:
                if buf and len(buf) + len(p) > max_chars_per_shot:
                    raw_segments.append((pending_chapter, buf))
                    pending_chapter = ""
                    buf = p
                else:
                    buf = f"{buf}{p}" if buf else p
            if buf:
                raw_segments.append((pending_chapter, buf))
                pending_chapter = ""

    if not raw_segments:
        raise ValueError("未能从文案中解析出有效旁白句子")

    final_title = inferred_title or raw_segments[0][1][:18]
    lines: list[ScriptLineItem] = []
    brief_lines: list[str] = [
        f"# {final_title}",
        "",
        "## 导入文案拆镜清单（供 --check 事实核查溯源）",
    ]

    for idx, (chapter, sentence) in enumerate(raw_segments, start=1):
        shot_id = f"shot_{idx:02d}"
        lines.append(
            ScriptLineItem(
                id=shot_id,
                text=sentence,
                chapter=chapter,
            )
        )
        ch_tag = f"【{chapter}】" if chapter else ""
        brief_lines.append(f"- [{shot_id}] {ch_tag}{sentence}")

    script_json: dict[str, Any] = {
        "voice": voice.strip() or "zh-CN-XiaoxiaoNeural",
        "rate": "+0%",
        "lead_in": 1.6,
        "gap": 0.35,
        "tail": 1.5,
        "bgm": bgm,
        "lines": [item.to_bb_dict() for item in lines],
    }
    return "\n".join(brief_lines) + "\n", script_json
