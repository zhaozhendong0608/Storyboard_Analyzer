"""代码视频运动时序与精确触发点计算模块（P0-02）。

职责边界：
- 解说模式：按行内 `words` 正规化匹配关键词，支持重复词 `nth`（从 0 计数），严格区分
  `exact_word / estimated / ratio / unresolved` 来源；
- 宣传片模式：按 `offset + beat * (60 / bpm)` 计算精确拍位秒数，拍位未知禁止声明精准对拍；
- 阶段区间编排：将预备、伸手、接触保持、恢复、停稳对齐至触发点，空间不足自动压缩，极短镜自动降级，绝不越界。
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal

TriggerSource = Literal["exact_word", "exact_beat", "estimated", "ratio", "unresolved"]

_PUNCT_RE = re.compile(r"[\s，。！？、；：,.!?;:\"'“”‘’（）()\[\]【】]+")


def _norm_token(text: str) -> str:
    """去除标点与空白并小写化，用于词级稳健匹配。"""
    return _PUNCT_RE.sub("", str(text or "")).lower()


def resolve_explainer_trigger(
    line_entry: dict[str, Any] | None,
    *,
    keyword: str = "",
    nth: int = 0,
    fallback_ratio: float = 0.45,
) -> dict[str, Any]:
    """解析解说模式单镜的动作触发时点，返回触发秒数与精确来源标记。"""
    if not line_entry:
        return {
            "at": None,
            "source": "unresolved",
            "reason": "缺少时间轴镜头条目，保留草稿待解析",
        }

    start = float(line_entry.get("start", 0.0))
    end = float(line_entry.get("end", start))
    dur = max(0.0, end - start)
    is_silent = bool(line_entry.get("silence")) or not str(line_entry.get("text") or "").strip()

    if is_silent:
        ratio = max(0.0, min(1.0, float(fallback_ratio)))
        return {
            "at": round(start + dur * ratio, 4),
            "source": "ratio",
            "reason": "静默镜头按声明时长比例计算触发点",
        }

    target_norm = _norm_token(keyword)
    words = line_entry.get("words") or []
    if target_norm and words:
        # 1. 先尝试单词匹配或连续词拼接匹配，收集所有命中
        hits: list[tuple[float, float]] = []
        n = len(words)
        for i in range(n):
            acc = ""
            for j in range(i, min(n, i + 6)):
                w_txt = _norm_token(words[j].get("text", ""))
                if not w_txt:
                    continue
                acc += w_txt
                if acc == target_norm:
                    w_start = float(words[i].get("start", start))
                    w_end = float(words[j].get("end", w_start))
                    hits.append((w_start, w_end))
                    break
                if len(acc) > len(target_norm):
                    break

        if 0 <= nth < len(hits):
            hit_start, hit_end = hits[nth]
            return {
                "at": round(hit_start, 4),
                "word_end": round(hit_end, 4),
                "source": "exact_word",
                "reason": f"精确命中第 {nth + 1} 次出现的关键词「{keyword}」",
            }
        return {
            "at": round(start + dur * max(0.0, min(1.0, float(fallback_ratio))), 4),
            "source": "ratio",
            "reason": f"行内词轴未找到第 {nth + 1} 次出现的「{keyword}」，已回退至相对比例 {fallback_ratio:.2f}",
        }

    ratio = max(0.0, min(1.0, float(fallback_ratio)))
    return {
        "at": round(start + dur * ratio, 4),
        "source": "ratio" if not words else "estimated",
        "reason": "行内缺少词级时间轴 words，已回退至相对比例" if not words else "未指定关键词，按相对比例计算",
    }


def resolve_promo_trigger(
    *,
    bpm: float | None,
    offset: float = 0.0,
    beat: float | None = None,
    shot_start: float = 0.0,
    shot_end: float = 2.0,
    fallback_ratio: float = 0.4,
) -> dict[str, Any]:
    """解析宣传片模式拍位触发时点：offset + beat * (60 / bpm)。"""
    if bpm is not None and bpm > 0 and beat is not None:
        sec = float(offset) + float(beat) * (60.0 / float(bpm))
        clamped = max(shot_start, min(shot_end, sec))
        return {
            "at": round(clamped, 4),
            "raw_at": round(sec, 4),
            "source": "exact_beat",
            "reason": f"按 BPM={bpm}、offset={offset}、beat={beat} 精确换算",
        }
    dur = max(0.0, shot_end - shot_start)
    return {
        "at": round(shot_start + dur * max(0.0, min(1.0, float(fallback_ratio))), 4),
        "source": "ratio",
        "reason": "未提供有效 BPM 或拍位，禁止声明精准对拍，已回退至镜头比例",
    }


def quantize_time(t: float, fps: float = 30.0) -> float:
    """按适配器实际画格频率量化时间（避免帧间抖动）。"""
    if fps <= 0:
        return round(t, 4)
    return round(math.floor(t * fps + 1e-6) / fps, 4)


def compute_phase_intervals(
    *,
    shot_start: float,
    shot_end: float,
    trigger_at: float,
    phase_ratios: dict[str, float] | None = None,
    fps: float = 30.0,
    min_complex_dur: float = 0.45,
) -> dict[str, Any]:
    """将动作各阶段编排为左闭右开、绝不越出 [shot_start, shot_end) 的确定性区间。

    接触阶段（contact_hold）首帧严格对齐 trigger_at；前后空间不足时自动压缩非关键阶段，
    极短镜（< min_complex_dur）自动降级为单动作。
    """
    s0 = float(shot_start)
    s1 = float(shot_end)
    dur = max(0.0, s1 - s0)
    if dur <= 1e-6:
        return {
            "mode": "bypass",
            "reason": "镜头时长为 0，已旁路",
            "phases": {},
            "degraded": True,
        }

    trig = max(s0, min(s1, float(trigger_at)))
    if dur < min_complex_dur:
        return {
            "mode": "single_action",
            "reason": f"镜头过短（{dur:.2f}s < {min_complex_dur:.2f}s），缩减为单阶段动作",
            "degraded": True,
            "phases": {
                "action": [quantize_time(s0, fps), quantize_time(s1, fps)],
            },
        }

    ratios = phase_ratios or {
        "anticipate": 0.16,
        "reach": 0.22,
        "contact_hold": 0.18,
        "recover": 0.24,
        "settle": 0.20,
    }
    pre_keys = [k for k in ("anticipate", "reach") if k in ratios]
    post_keys = [k for k in ("contact_hold", "recover", "settle") if k in ratios]

    # 仅 2~3 段风格（如白板/瑞士排版）走简化分配
    if not pre_keys or "contact_hold" not in ratios:
        ordered = list(ratios.keys())
        phases: dict[str, list[float]] = {}
        cur = s0
        total_r = sum(max(0.0, float(ratios[k])) for k in ordered) or 1.0
        for idx, k in enumerate(ordered):
            nxt = s1 if idx == len(ordered) - 1 else min(s1, cur + dur * (float(ratios[k]) / total_r))
            phases[k] = [quantize_time(cur, fps), quantize_time(nxt, fps)]
            cur = nxt
        return {"mode": "simple", "degraded": False, "phases": phases}

    # 标准 5 段：接触阶段首帧对齐 trig，前后空间分别夹紧，绝不越界
    avail_pre = max(0.0, trig - s0)
    avail_post = max(0.0, s1 - trig)

    pre_sum = sum(float(ratios[k]) for k in pre_keys) or 1.0
    post_sum = sum(float(ratios[k]) for k in post_keys) or 1.0

    want_pre = min(avail_pre, dur * pre_sum)
    want_post = min(avail_post, dur * post_sum)
    degraded = (want_pre < dur * pre_sum * 0.75) or (want_post < dur * post_sum * 0.75)

    phases = {}
    # 前置段（从 trig - want_pre 推进至 trig）
    cur = max(s0, trig - want_pre)
    for idx, k in enumerate(pre_keys):
        seg = want_pre * (float(ratios[k]) / pre_sum)
        nxt = trig if idx == len(pre_keys) - 1 else min(trig, cur + seg)
        phases[k] = [quantize_time(cur, fps), quantize_time(nxt, fps)]
        cur = nxt

    # 后置段（从 trig 推进至 min(s1, trig + want_post)）
    cur = trig
    for idx, k in enumerate(post_keys):
        seg = want_post * (float(ratios[k]) / post_sum)
        nxt = min(s1, trig + want_post) if idx == len(post_keys) - 1 else min(s1, cur + seg)
        phases[k] = [quantize_time(cur, fps), quantize_time(nxt, fps)]
        cur = nxt

    return {
        "mode": "five_phase",
        "degraded": degraded,
        "trigger_at": quantize_time(trig, fps),
        "phases": phases,
    }
