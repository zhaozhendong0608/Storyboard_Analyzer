"""FrameMind 自管纯函数运动求值运行库与 A 批三风格场景适配器（P0-04）。

职责边界：
- 提供零外部依赖、纯函数确定性的 `FM_MOTION_RUNTIME_JS`（仅依赖绝对时间 t 与已解析运动计划），
  供浏览器 iframe 预览与 BB-Video `render.mjs` 离线渲染共享同一份计算逻辑；
- 提供 A 批三种风格（rubberhose / whiteboard / swiss）的同源 A/B 场景生成器，
  确保 A（原版旁路）与 B（增强版）共享完全相同的场景、素材、配音、时间轴与种子。
"""

from __future__ import annotations

import json
from typing import Any

# FrameMind 自管纯函数确定性运动求值运行库（写入工程 lib/fm_motion_runtime.js）
FM_MOTION_RUNTIME_JS = r"""
/* FrameMind 自管纯函数确定性运动求值运行库 v1.0.0 */
(function (global) {
  function clamp01(v) {
    return v < 0 ? 0 : v > 1 ? 1 : v;
  }
  function easeOutCubic(u) {
    const x = 1 - clamp01(u);
    return 1 - x * x * x;
  }
  function easeInOutQuad(u) {
    const x = clamp01(u);
    return x < 0.5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2;
  }
  function quantizeT(t, fps) {
    if (!fps || fps <= 0) return t;
    return Math.floor(t * fps + 1e-6) / fps;
  }

  /**
   * A1 橡皮管卡通：纯函数求值「预备 -> 弧线伸手 -> 接触压身 -> 回弹复原」
   * 保证脚底锚点 (footX, footY) 零滑移、未接触前数字不变、末帧精确回中性态。
   */
  function evalRubberhose(t, cfg) {
    const enabled = Boolean(cfg && cfg.enabled);
    const intensity = enabled ? clamp01((cfg.effective_intensity || 68) / 100) : 0;
    const drawFps = (cfg && cfg.draw_fps) || 12;
    const qt = quantizeT(t, drawFps);
    const trig = (cfg && cfg.trigger_at) || 3.2;
    const t0 = (cfg && cfg.shot_start) || 0.0;
    const tEnd = (cfg && cfg.shot_end) || 6.0;

    if (!enabled || intensity <= 0) {
      // 原版 A 旁路：无预备/弧线/压身，仅在接触后切换时间显示
      const pressed = t >= trig;
      return {
        mode: "bypass",
        qt: qt,
        eyeLook: pressed ? 1 : 0,
        shoulderBack: 0,
        reachU: pressed ? 1 : 0,
        arcLift: 0,
        buttonDown: pressed ? 2 : 0,
        sq: 1.0,
        sx: 1.0,
        showImpactLines: false,
        clockText: t >= (cfg.reveal_at || trig + 0.8) ? "07:05" : "07:00",
        footDrift: 0,
      };
    }

    // 5 阶段确定性时间窗口（对齐接触触发点 trig）
    const pAnt0 = Math.max(t0, trig - 0.55);
    const pReach0 = Math.max(t0, trig - 0.32);
    const pHoldEnd = Math.min(tEnd, trig + 0.18);
    const pRecEnd = Math.min(tEnd, trig + 0.58);
    const pSettleEnd = Math.min(tEnd, trig + 0.95);

    let eyeLook = 0;
    let shoulderBack = 0;
    let reachU = 0;
    let arcLift = 0;
    let buttonDown = 0;
    let sq = 1.0;
    let showImpactLines = false;

    if (qt >= pAnt0 && qt < pReach0) {
      const u = easeInOutQuad((qt - pAnt0) / Math.max(0.05, pReach0 - pAnt0));
      eyeLook = u;
      shoulderBack = 14 * intensity * u;
      sq = 1 - 0.05 * intensity * u;
    } else if (qt >= pReach0 && qt < trig) {
      const u = easeOutCubic((qt - pReach0) / Math.max(0.05, trig - pReach0));
      eyeLook = 1;
      shoulderBack = 14 * intensity * (1 - u);
      reachU = u;
      arcLift = Math.sin(u * Math.PI) * 72 * intensity;
      sq = 1 - 0.04 * intensity * (1 - u);
    } else if (qt >= trig && qt < pHoldEnd) {
      // 接触保持 1~2 画格：指尖贴键下沉、主体沿脚底锚点轻压
      eyeLook = 1;
      reachU = 1;
      buttonDown = 14 * intensity;
      sq = 1 - 0.10 * intensity;
      showImpactLines = true;
    } else if (qt >= pHoldEnd && qt < pRecEnd) {
      const u = easeOutCubic((qt - pHoldEnd) / Math.max(0.05, pRecEnd - pHoldEnd));
      eyeLook = 1 - 0.5 * u;
      reachU = 1 - u;
      arcLift = Math.sin(u * Math.PI) * 28 * intensity;
      buttonDown = 14 * intensity * (1 - u);
      // 一次主回弹
      sq = 1 + Math.sin(u * Math.PI) * 0.06 * intensity;
    } else if (qt >= pRecEnd && qt < pSettleEnd) {
      const u = clamp01((qt - pRecEnd) / Math.max(0.05, pSettleEnd - pRecEnd));
      eyeLook = 0.5 * (1 - u);
      // 幅度更小的余振并精确收敛到 1.0
      sq = 1 + Math.sin(u * Math.PI * 2) * 0.02 * intensity * (1 - u);
    }

    const clampedSq = Math.max(0.88, Math.min(1.10, sq));
    const sx = Number((1 / clampedSq).toFixed(4));
    const clockText = t >= (cfg.reveal_at || pHoldEnd + 0.35) ? "07:05" : "07:00";

    return {
      mode: "enhanced",
      qt: qt,
      eyeLook: eyeLook,
      shoulderBack: shoulderBack,
      reachU: reachU,
      arcLift: arcLift,
      buttonDown: buttonDown,
      sq: Number(clampedSq.toFixed(4)),
      sx: sx,
      showImpactLines: showImpactLines,
      clockText: clockText,
      footDrift: 0,
    };
  }

  /**
   * A2 白板手绘：纯函数求值「先移镜 -> 画闹钟 -> 沿箭头推进 -> 触发词圈注 -> 静默镜写 07:05」
   */
  function evalWhiteboard(t, cfg) {
    const enabled = Boolean(cfg && cfg.enabled);
    const trig = (cfg && cfg.trigger_at) || 3.2;
    const rev = (cfg && cfg.reveal_at) || 5.0;
    const t0 = (cfg && cfg.shot_start) || 0.0;

    if (!enabled) {
      // 原版 A 旁路：基础直接显现，无笔顺路径推进与圈注节奏
      return {
        mode: "bypass",
        cameraReady: 1,
        clockDraw: t >= t0 ? 1 : 0,
        arrowDraw: t >= trig - 0.5 ? 1 : 0,
        circleDraw: t >= trig ? 1 : 0,
        resultDraw: t >= rev ? 1 : 0,
        penX: null,
        penY: null,
      };
    }

    const camU = easeOutCubic((t - t0) / 0.35);
    const clockDraw = camU >= 0.99 ? easeOutCubic((t - (t0 + 0.35)) / 0.9) : 0;
    const arrowDraw = easeOutCubic((t - Math.max(t0 + 1.2, trig - 0.85)) / 0.65);
    const circleDraw = easeOutCubic((t - (trig - 0.12)) / 0.36);
    const resultDraw = easeOutCubic((t - rev) / 0.55);

    return {
      mode: "enhanced",
      cameraReady: camU,
      clockDraw: clamp01(clockDraw),
      arrowDraw: clamp01(arrowDraw),
      circleDraw: clamp01(circleDraw),
      resultDraw: clamp01(resultDraw),
    };
  }

  /**
   * A3 瑞士动态排版：沿栅格基线精确移入强调条、无过冲停稳、数字不弹不变形
   */
  function evalSwiss(t, cfg) {
    const enabled = Boolean(cfg && cfg.enabled);
    const trig = (cfg && cfg.trigger_at) || 3.2;
    const rev = (cfg && cfg.reveal_at) || 5.0;

    if (!enabled) {
      return {
        mode: "bypass",
        barProgress: t >= trig ? 1 : 0,
        reveal0705: t >= rev ? 1 : 0,
        staggerMeta: t >= rev ? 1 : 0,
      };
    }

    // 强调条沿栅格减速并在触发点精确对齐停住（零过冲）
    const barU = easeOutCubic((t - (trig - 0.45)) / 0.45);
    const revU = easeOutCubic((t - rev) / 0.32);
    const metaU = easeOutCubic((t - (rev + 0.12)) / 0.28);

    return {
      mode: "enhanced",
      barProgress: clamp01(barU),
      reveal0705: clamp01(revU),
      staggerMeta: clamp01(metaU),
    };
  }

  global.FMMotionRuntime = {
    version: "1.0.0",
    evalRubberhose: evalRubberhose,
    evalWhiteboard: evalWhiteboard,
    evalSwiss: evalSwiss,
  };
})(typeof window !== "undefined" ? window : globalThis);
"""


def build_ab_scene_html(
    *,
    style_id: str,
    title: str,
    timeline_data: dict[str, Any],
    motion_cfg: dict[str, Any],
) -> str:
    """生成可直接被 BB-Video render.mjs 离线渲染的同源 A/B 场景 HTML。

    严格遵守：
    - 暴露 `window.renderFrame(t)` 确定性渲染接口与 `window.__BB_DURATION`；
    - 包含完整 `// @shot:start id=shot_01` ~ `// @shot:end id=shot_03` 锚点；
    - 底部保留 18% 字幕安全区并同步渲染真实台词字幕。
    """
    duration = float(timeline_data.get("duration") or 6.5)
    lines = timeline_data.get("lines") or []
    safe_cfg_json = json.dumps(motion_cfg, ensure_ascii=False)
    safe_lines_json = json.dumps(
        [
            {
                "id": l.get("id", ""),
                "start": float(l.get("start", 0.0)),
                "end": float(l.get("end", 0.0)),
                "text": str(l.get("text", "")),
            }
            for l in lines
        ],
        ensure_ascii=False,
    )

    if style_id == "rubberhose":
        bg_color = "#f6f1e3"
        draw_fn = r"""
        const st = FMMotionRuntime.evalRubberhose(t, CFG);
        ctx.fillStyle = "#f6f1e3";
        ctx.fillRect(0, 0, W, H);
        // 复古纸张轻纹理横线
        ctx.strokeStyle = "rgba(24,22,18,0.06)";
        ctx.lineWidth = 1;
        for (let y = 40; y < H; y += 36) {
          ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
        }
        // 标题与徽标（受保护区域，不形变）
        ctx.fillStyle = "#181612";
        ctx.font = "700 26px 'PingFang SC', sans-serif";
        ctx.fillText("A1 橡皮管卡通 · " + (CFG.enabled ? "增强版 B" : "原版 A"), 64, 72);

        // 地面参考线与固定脚底锚点（footY = 580，严禁漂移）
        const footX = 520, footY = 580;
        const btnX = 830, btnBaseY = 470;
        ctx.strokeStyle = "#181612";
        ctx.lineWidth = 4;
        ctx.beginPath(); ctx.moveTo(220, footY); ctx.lineTo(1060, footY); ctx.stroke();

        // @shot:start id=shot_01
        // 贪睡按钮底座与可下沉键帽
        const btnY = btnBaseY + st.buttonDown;
        ctx.fillStyle = "#2b2620";
        ctx.fillRect(btnX - 68, btnBaseY + 26, 136, 84);
        ctx.fillStyle = st.buttonDown > 4 ? "#d94b38" : "#181612";
        ctx.beginPath();
        ctx.roundRect(btnX - 52, btnY, 104, 34, 12);
        ctx.fill();
        ctx.fillStyle = "#f6f1e3";
        ctx.font = "700 18px monospace";
        ctx.textAlign = "center";
        ctx.fillText("SNOOZE", btnX, btnY + 23);
        ctx.textAlign = "left";
        // @shot:end id=shot_01

        // @shot:start id=shot_02
        // 闹钟角色（脚底锚点固定，压身时按 sx/sq 绕脚底变形）
        ctx.save();
        ctx.translate(footX, footY);
        ctx.scale(st.sx, st.sq);
        // 双脚（始终贴地）
        ctx.fillStyle = "#181612";
        ctx.beginPath(); ctx.ellipse(-38, -8, 26, 10, 0, 0, Math.PI * 2); ctx.fill();
        ctx.beginPath(); ctx.ellipse(38, -8, 26, 10, 0, 0, Math.PI * 2); ctx.fill();
        // 闹钟身体
        ctx.fillStyle = "#ffffff";
        ctx.strokeStyle = "#181612";
        ctx.lineWidth = 8;
        ctx.beginPath(); ctx.arc(0, -155, 118, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
        // 顶部双铃铛
        ctx.fillStyle = "#181612";
        ctx.beginPath(); ctx.arc(-84, -252, 28, 0, Math.PI * 2); ctx.fill();
        ctx.beginPath(); ctx.arc(84, -252, 28, 0, Math.PI * 2); ctx.fill();
        // 眼睛（眼神先看向右侧按钮）
        const eyeShift = st.eyeLook * 12;
        ctx.fillStyle = "#181612";
        ctx.beginPath(); ctx.ellipse(-32 + eyeShift, -190, 12, 18, 0, 0, Math.PI * 2); ctx.fill();
        ctx.beginPath(); ctx.ellipse(32 + eyeShift, -190, 12, 18, 0, 0, Math.PI * 2); ctx.fill();
        // 受保护时间显示（未接触前不变化）
        ctx.fillStyle = "#181612";
        ctx.font = "700 44px monospace";
        ctx.textAlign = "center";
        ctx.fillText(st.clockText, 0, -110);
        ctx.textAlign = "left";
        ctx.restore();

        // 橡皮管曲线手臂（肩端点 -> 弧线控制点 -> 精确手腕/指尖握点）
        const shoulderX = footX + 98 - st.shoulderBack;
        const shoulderY = footY - 155 * st.sq;
        const handRestX = footX + 145;
        const handRestY = footY - 115;
        const handTargetX = btnX - 8;
        const handTargetY = btnY - 6;
        const hx = handRestX + (handTargetX - handRestX) * st.reachU;
        const hy = handRestY + (handTargetY - handRestY) * st.reachU - st.arcLift;
        const ctrlX = (shoulderX + hx) * 0.5;
        const ctrlY = Math.min(shoulderY, hy) - 45 - st.arcLift * 0.6;
        ctx.strokeStyle = "#181612";
        ctx.lineWidth = 14;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(shoulderX, shoulderY);
        ctx.quadraticCurveTo(ctrlX, ctrlY, hx, hy);
        ctx.stroke();
        // 白色卡通手套
        ctx.fillStyle = "#ffffff";
        ctx.lineWidth = 5;
        ctx.beginPath(); ctx.arc(hx, hy, 18, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
        // @shot:end id=shot_02

        // @shot:start id=shot_03
        // 接触瞬间短促放射线
        if (st.showImpactLines) {
          ctx.strokeStyle = "#d94b38";
          ctx.lineWidth = 4;
          for (let i = 0; i < 6; i++) {
            const ang = -Math.PI + (i * Math.PI) / 5;
            ctx.beginPath();
            ctx.moveTo(btnX + Math.cos(ang) * 42, btnY + Math.sin(ang) * 28);
            ctx.lineTo(btnX + Math.cos(ang) * 68, btnY + Math.sin(ang) * 48);
            ctx.stroke();
          }
        }
        // @shot:end id=shot_03
        """
    elif style_id == "whiteboard":
        bg_color = "#fbfbf9"
        draw_fn = r"""
        const st = FMMotionRuntime.evalWhiteboard(t, CFG);
        ctx.fillStyle = "#fbfbf9";
        ctx.fillRect(0, 0, W, H);
        // 轻淡方格白板底纹
        ctx.strokeStyle = "rgba(30,41,59,0.05)";
        ctx.lineWidth = 1;
        for (let x = 0; x < W; x += 40) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
        for (let y = 0; y < H; y += 40) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }

        ctx.fillStyle = "#1e293b";
        ctx.font = "700 26px 'PingFang SC', sans-serif";
        ctx.fillText("A2 白板手绘 · " + (CFG.enabled ? "增强版 B" : "原版 A"), 64, 72);

        ctx.save();
        // 先移镜到位再动笔
        const camOffsetX = (1 - st.cameraReady) * 48;
        ctx.translate(camOffsetX, 0);

        // @shot:start id=shot_01
        // 手绘闹钟外圆按路径长度推进
        if (st.clockDraw > 0) {
          ctx.strokeStyle = "#1e293b";
          ctx.lineWidth = 6;
          ctx.lineCap = "round";
          ctx.beginPath();
          ctx.arc(330, 340, 108, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * st.clockDraw);
          ctx.stroke();
          if (st.clockDraw > 0.65) {
            ctx.fillStyle = "#1e293b";
            ctx.font = "700 42px monospace";
            ctx.textAlign = "center";
            ctx.fillText("07:00", 330, 355);
            ctx.textAlign = "left";
          }
        }
        // @shot:end id=shot_01

        // @shot:start id=shot_02
        // 从表盘沿箭头画到贪睡键
        if (st.arrowDraw > 0) {
          const ax0 = 465, ax1 = 685, ay = 340;
          const curX = ax0 + (ax1 - ax0) * st.arrowDraw;
          ctx.strokeStyle = "#2563eb";
          ctx.lineWidth = 6;
          ctx.beginPath(); ctx.moveTo(ax0, ay); ctx.lineTo(curX, ay); ctx.stroke();
          if (st.arrowDraw > 0.9) {
            ctx.beginPath();
            ctx.moveTo(ax1 - 18, ay - 14); ctx.lineTo(ax1, ay); ctx.lineTo(ax1 - 18, ay + 14);
            ctx.stroke();
          }
        }
        // 贪睡键框体 + 在“按下”处圈注
        ctx.strokeStyle = "#1e293b";
        ctx.lineWidth = 4;
        ctx.strokeRect(705, 300, 180, 80);
        ctx.fillStyle = "#1e293b";
        ctx.font = "700 26px 'PingFang SC', sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("贪睡键", 795, 350);
        ctx.textAlign = "left";

        if (st.circleDraw > 0) {
          ctx.strokeStyle = "#dc2626";
          ctx.lineWidth = 6;
          ctx.beginPath();
          ctx.ellipse(795, 340, 112, 62, -0.06, -Math.PI, -Math.PI + Math.PI * 2 * st.circleDraw);
          ctx.stroke();
        }
        // @shot:end id=shot_02

        // @shot:start id=shot_03
        // 静默镜写出 07:05，保留 07:00 对照
        if (st.resultDraw > 0) {
          ctx.save();
          ctx.globalAlpha = st.resultDraw;
          ctx.fillStyle = "#15803d";
          ctx.font = "700 54px monospace";
          ctx.fillText("→ 07:05", 930, 358);
          ctx.restore();
        }
        // @shot:end id=shot_03
        ctx.restore();
        """
    else:
        bg_color = "#f4f3ef"
        draw_fn = r"""
        const st = FMMotionRuntime.evalSwiss(t, CFG);
        ctx.fillStyle = "#f4f3ef";
        ctx.fillRect(0, 0, W, H);
        // 瑞士国际主义 12 列参考栅格线（极淡）
        ctx.strokeStyle = "rgba(17,17,17,0.06)";
        ctx.lineWidth = 1;
        for (let i = 1; i < 12; i++) {
          const gx = (W / 12) * i;
          ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, H); ctx.stroke();
        }

        // 顶部信息栏
        ctx.fillStyle = "#111111";
        ctx.font = "700 22px 'Helvetica Neue', 'PingFang SC', sans-serif";
        ctx.fillText("A3 SWISS TYPOGRAPHY · " + (CFG.enabled ? "增强版 B" : "原版 A"), 80, 76);

        const baseY = 390;
        // @shot:start id=shot_01
        // 左侧基线精确对齐 07:00（严禁形变与晃动）
        ctx.fillStyle = "#111111";
        ctx.font = "700 132px 'Helvetica Neue', monospace";
        ctx.fillText("07:00", 80, baseY);
        ctx.fillStyle = "#666666";
        ctx.font = "500 20px 'PingFang SC', sans-serif";
        ctx.fillText("原定闹钟时间 / BASELINE", 84, baseY + 42);
        // @shot:end id=shot_01

        // @shot:start id=shot_02
        // 仅让一条瑞士红强调线沿栅格向右减速停住（零过冲）
        const barX = 480;
        const barMaxW = 240;
        ctx.fillStyle = "#e11d2e";
        ctx.fillRect(barX, baseY - 46, barMaxW * st.barProgress, 16);
        // @shot:end id=shot_02

        // @shot:start id=shot_03
        // 沿相同基线 baseY 干净显现 07:05（数字不弹不变形）
        if (st.reveal0705 > 0) {
          ctx.save();
          ctx.globalAlpha = st.reveal0705;
          ctx.fillStyle = "#e11d2e";
          ctx.font = "700 132px 'Helvetica Neue', monospace";
          ctx.fillText("07:05", 760, baseY);
          ctx.globalAlpha = st.staggerMeta;
          ctx.fillStyle = "#111111";
          ctx.font = "600 20px 'PingFang SC', sans-serif";
          ctx.fillText("贪睡顺延 +5 MIN", 764, baseY + 42);
          ctx.restore();
        }
        // @shot:end id=shot_03
        """

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <title>{title}</title>
  <style>
    html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; background: {bg_color}; }}
    canvas {{ display: block; width: 100vw; height: 100vh; }}
  </style>
  <script src="lib/core.js"></script>
  <script src="lib/fm_motion_runtime.js"></script>
</head>
<body>
  <canvas id="stage" width="1280" height="720"></canvas>
  <script>
    const CFG = {safe_cfg_json};
    const LINES = {safe_lines_json};
    const DURATION = {duration:.3f};
    const canvas = document.getElementById("stage");
    const ctx = canvas.getContext("2d");
    const W = 1280, H = 720;

    function drawSubtitle(t) {{
      const cur = LINES.find(l => l.text && t >= l.start && t <= l.end);
      if (!cur) return;
      ctx.save();
      ctx.fillStyle = "rgba(17, 17, 19, 0.84)";
      ctx.beginPath();
      ctx.roundRect(180, H - 96, W - 360, 56, 12);
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.font = "600 26px 'PingFang SC', sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(cur.text, W / 2, H - 59);
      ctx.restore();
    }}

    EV.composition({{
      duration: DURATION,
      build() {{
        return {{
          render(t) {{
            ctx.clearRect(0, 0, W, H);
            {draw_fn}
            drawSubtitle(t);
          }},
        }};
      }},
    }});
  </script>
</body>
</html>
"""
