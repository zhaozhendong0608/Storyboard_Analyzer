"""BB-Video 受控剪辑计划执行适配层（任务 11）。

负责：
1. 将 EditPlan + RenderDirectives 安全序列化为本地 plan_data.js（兼容 file:// 离线渲染，无 HTTP fetch 依赖）。
2. 生成基于 EV.composition({ build }) 的确定性受控 HTML 播放外壳，每帧仅依赖 t 与固定输入，支持随机跳转、倒序与并行抓帧。
3. 提供 verify_html_plan_binding 拦截忽略计划或摘要不匹配的自由 HTML。
4. 提供纯 Python 的 evaluate_frame_state，与 JS 播放层保持完全一致的无状态帧计算。
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from .edit_plan import EditPlan
from .env_check import get_bb_video_root
from .visual_mapping import RenderDirectives


def compute_plan_digest(edit_plan: EditPlan, directives: RenderDirectives) -> str:
    """计算 EditPlan + RenderDirectives 的稳定内容摘要（16 位十六进制）。"""
    payload = {
        "plan": edit_plan.model_dump(),
        "directives": directives.model_dump(),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def evaluate_frame_state(
    render_directives: RenderDirectives | dict[str, Any],
    t_ms: int,
) -> dict[str, Any]:
    """无状态计算任意时刻 t_ms 的活动镜头、主体几何与叠化透明度（与 JS 播放层完全等价）。"""
    rd = (
        render_directives
        if isinstance(render_directives, RenderDirectives)
        else RenderDirectives.model_validate(render_directives)
    )
    items = rd.directives
    if not items:
        return {"t_ms": t_ms, "active_slot_id": None, "prev_slot_id": None, "alpha": 1.0}

    t_clamped = max(0, int(t_ms))
    active_idx = len(items) - 1
    for idx, d in enumerate(items):
        if d.start_ms <= t_clamped < d.end_ms:
            active_idx = idx
            break

    cur = items[active_idx]
    span = max(1, cur.end_ms - cur.start_ms)
    progress = max(0.0, min(1.0, (t_clamped - cur.start_ms) / span))
    subj_w = cur.subject_width_start + (cur.subject_width_end - cur.subject_width_start) * progress

    prev_slot_id: str | None = None
    alpha = 1.0
    local_ms = t_clamped - cur.start_ms
    if cur.transition_in == "dissolve" and cur.transition_ms > 0 and active_idx > 0 and local_ms < cur.transition_ms:
        prev_slot_id = items[active_idx - 1].slot_id
        alpha = max(0.0, min(1.0, local_ms / cur.transition_ms))

    return {
        "t_ms": t_clamped,
        "active_slot_id": cur.slot_id,
        "prev_slot_id": prev_slot_id,
        "alpha": alpha,
        "progress": progress,
        "focus_x": cur.focus_x,
        "focus_y": cur.focus_y,
        "subject_width": subj_w,
        "subject_height": cur.subject_height,
    }


def verify_html_plan_binding(html_text: str, expected_digest: str) -> bool:
    """校验 HTML 是否正确绑定了 plan_data.js 与期望的计划摘要，拦截忽略节奏的自由 HTML。"""
    text = html_text or ""
    if "plan_data.js" not in text:
        return False
    if f'data-plan-digest="{expected_digest}"' not in text:
        return False
    if "EV.composition" not in text:
        return False
    return True


def _build_controlled_html(
    *,
    plan_digest: str,
    title: str,
    duration_sec: float,
    fps: int,
    aspect: str,
    diagnostic_mode: bool,
    include_timeline_js: bool,
) -> str:
    """生成由 FrameMind 计划驱动的确定性 BB-Video HTML 外壳。"""
    tl_tag = '<script src="./timeline.js"></script>\n  ' if include_timeline_js else ""
    diag_flag = "true" if diagnostic_mode else "false"
    safe_title = title.replace("<", "&lt;").replace(">", "&gt;")

    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-plan-digest="{plan_digest}" data-diagnostic="{diag_flag}">
<head>
  <meta charset="utf-8" />
  <title>{safe_title}</title>
  <style>
    html, body {{ margin: 0; padding: 0; background: #000; overflow: hidden; }}
    #stage {{ position: relative; background: #000; overflow: hidden; }}
    canvas#fm-canvas {{ display: block; width: 100%; height: 100%; }}
  </style>
  <script src="./lib/core.js"></script>
  {tl_tag}<script src="./plan_data.js"></script>
</head>
<body>
  <div id="stage"></div>
  <script>
    (function () {{
      const PLAN = window.FRAMEMIND_PLAN || {{ directives: [], duration_ms: {int(round(duration_sec * 1000))}, fps: {fps} }};
      const DIAGNOSTIC = {diag_flag};

      function evalState(tMs) {{
        const items = PLAN.directives || [];
        if (!items.length) return null;
        const clamped = Math.max(0, Math.round(tMs));
        let activeIdx = items.length - 1;
        for (let i = 0; i < items.length; i++) {{
          if (clamped >= items[i].start_ms && clamped < items[i].end_ms) {{
            activeIdx = i;
            break;
          }}
        }}
        const cur = items[activeIdx];
        const span = Math.max(1, cur.end_ms - cur.start_ms);
        const progress = Math.max(0, Math.min(1, (clamped - cur.start_ms) / span));
        const subjW = cur.subject_width_start + (cur.subject_width_end - cur.subject_width_start) * progress;
        let prev = null;
        let alpha = 1.0;
        const localMs = clamped - cur.start_ms;
        if (cur.transition_in === 'dissolve' && cur.transition_ms > 0 && activeIdx > 0 && localMs < cur.transition_ms) {{
          prev = items[activeIdx - 1];
          alpha = Math.max(0, Math.min(1, localMs / cur.transition_ms));
        }}
        return {{ tMs: clamped, cur, prev, alpha, progress, subjW }};
      }}

      function drawDirective(ctx, d, progress, W, H, alpha) {{
        const subjW = (d.subject_width_start + (d.subject_width_end - d.subject_width_start) * progress) * W;
        const subjH = d.subject_height * H;
        const cx = d.focus_x * W;
        const cy = d.focus_y * H;
        const x = cx - subjW / 2;
        const y = cy - subjH / 2;

        ctx.save();
        ctx.globalAlpha = alpha;
        if (DIAGNOSTIC) {{
          ctx.fillStyle = '#FFFFFF';
          ctx.fillRect(x, y, subjW, subjH);
        }} else {{
          const tokens = d.color_tokens || {{}};
          ctx.fillStyle = tokens.primary || '#2563EB';
          ctx.fillRect(x, y, subjW, subjH);
          ctx.strokeStyle = tokens.accent || '#F59E0B';
          ctx.lineWidth = 4;
          ctx.strokeRect(x, y, subjW, subjH);
          ctx.fillStyle = tokens.fg || '#FFFFFF';
          ctx.font = '600 28px sans-serif';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(d.slot_id, cx, cy);
        }}
        ctx.restore();
      }}

      window.__framemindDebug = function (tSec) {{
        const st = evalState((tSec || 0) * 1000);
        if (!st) return null;
        return {{
          t_ms: st.tMs,
          active_slot_id: st.cur.slot_id,
          prev_slot_id: st.prev ? st.prev.slot_id : null,
          alpha: st.alpha,
          focus_x: st.cur.focus_x,
          focus_y: st.cur.focus_y,
          subject_width: st.subjW,
        }};
      }};

      EV.composition({{
        aspect: '{aspect}',
        fps: PLAN.fps || {fps},
        duration: (PLAN.duration_ms || {int(round(duration_sec * 1000))}) / 1000,
        build: async ({{ stage, width, height }}) => {{
          stage.innerHTML = '';
          const canvas = document.createElement('canvas');
          canvas.id = 'fm-canvas';
          canvas.width = width;
          canvas.height = height;
          stage.appendChild(canvas);
          const ctx = canvas.getContext('2d');

          return {{
            duration: (PLAN.duration_ms || {int(round(duration_sec * 1000))}) / 1000,
            render(t) {{
              const st = evalState((t || 0) * 1000);
              ctx.save();
              ctx.globalAlpha = 1.0;
              ctx.fillStyle = '#000000';
              ctx.fillRect(0, 0, width, height);
              ctx.restore();
              if (!st) return;
              if (st.prev && st.alpha < 1.0) {{
                // 叠化：前镜按 (1 - alpha) 淡出，新镜按 alpha 淡入（等价于完整黑底图层线性混合）
                drawDirective(ctx, st.prev, 1.0, width, height, 1.0 - st.alpha);
                drawDirective(ctx, st.cur, st.progress, width, height, st.alpha);
              }} else {{
                drawDirective(ctx, st.cur, st.progress, width, height, 1.0);
              }}
            }},
          }};
        }},
      }});
    }})();
  </script>
</body>
</html>
"""


def export_plan_runtime_bundle(
    project_dir: Path,
    edit_plan: EditPlan,
    render_directives: RenderDirectives,
    *,
    title: str = "FrameMind 受控计划视频",
    diagnostic_mode: bool = False,
    include_timeline_js: bool = False,
) -> dict[str, Any]:
    """将 EditPlan、RenderDirectives、plan_data.js、lib/core.js 与受控 index.html 落盘到 project_dir。"""
    pdir = project_dir.resolve()
    pdir.mkdir(parents=True, exist_ok=True)

    # 同步 BB-Video 的 core.js 到 lib/core.js（不修改外部 BB-Video 仓库）
    bb_core = get_bb_video_root() / "core" / "runtime" / "core.js"
    lib_dir = pdir / "lib"
    lib_dir.mkdir(parents=True, exist_ok=True)
    if bb_core.is_file():
        shutil.copy2(bb_core, lib_dir / "core.js")

    digest = compute_plan_digest(edit_plan, render_directives)
    (pdir / "edit_plan.json").write_text(
        json.dumps(edit_plan.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (pdir / "render_directives.json").write_text(
        json.dumps(render_directives.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    plan_js_payload = {
        "plan_digest": digest,
        "duration_ms": render_directives.duration_ms,
        "fps": render_directives.fps,
        "aspect": render_directives.aspect,
        "directives": [d.model_dump() for d in render_directives.directives],
    }
    (pdir / "plan_data.js").write_text(
        "window.FRAMEMIND_PLAN = " + json.dumps(plan_js_payload, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )

    html = _build_controlled_html(
        plan_digest=digest,
        title=title,
        duration_sec=render_directives.duration_ms / 1000.0,
        fps=render_directives.fps,
        aspect=render_directives.aspect,
        diagnostic_mode=diagnostic_mode,
        include_timeline_js=include_timeline_js,
    )
    (pdir / "index.html").write_text(html, encoding="utf-8")

    return {
        "plan_digest": digest,
        "project_dir": str(pdir),
        "diagnostic_mode": diagnostic_mode,
    }
