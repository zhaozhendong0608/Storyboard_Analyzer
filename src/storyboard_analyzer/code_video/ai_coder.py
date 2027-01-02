"""代码视频 AI 代码生成与局部微创修复 Prompt 编排模块。

T4.3：定义可局部修复的 @shot 代码锚点规范与纯函数时间铁律；
后续 T4.4 / T5.2 将在此基础上扩展初始代码生成与按时间片段局部修复 Prompt 组装。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .env_check import get_bb_video_root
from .schemas import BaseImageAsset
from .styles import get_style

SHOT_ANCHOR_START_FMT = "// @shot:start id={shot_id}"
SHOT_ANCHOR_END_FMT = "// @shot:end id={shot_id}"

# 供所有代码视频生成与局部修复 Prompt 复用的硬性工程规范
SHOT_ANCHOR_SPEC_MD = """## 代码视频工程硬性规范（必须严格遵守）

1. **纯函数时间铁律**：
   - 每一帧必须由 `window.renderFrame(t)` 确定性计算，严禁使用 `requestAnimationFrame`、`Date.now()`、非固定种子 `Math.random()` 或 CSS `transition/animation`。
   - 需要随机数时必须使用 `EV.rng(seed)`；所有元素入场与动画时间点必须锚定 `T.start("<id>")` / `T.word("<id>", "关键词")` / `T.end("<id>")`，严禁写死秒数。

2. **可局部修复的 `@shot` 锚点规范（极其重要）**：
   - `script.json` 中每一条 `lines[i].id` 对应的画面编排代码，**必须**严格包裹在成对注释锚点内：
     ```js
     // @shot:start id=shot_01
     ...仅属于 shot_01 的绘制、镜头移动与动效代码...
     // @shot:end id=shot_01
     ```
   - 锚点内的代码必须尽量自包含（不要在两个锚点之间交叉声明未闭合的括号或共享可变全局状态），以便后续可以按单个时间片段安全替换而不影响前后镜头。

3. **事实核查与信息密度**：
   - 画面上出现的每一段关键文字与数字都必须能在 `brief.md` 中找到出处，避免触发 `--check` 事实核查警告。
   - 每句旁白都应有信息增量的视觉元素（图示、对比卡片、图表、圈注高亮或基础图片），避免全屏只有枯燥纯文字。

4. **基础图片素材引用规范**：
   - 若项目提供了基础图片（已通过 `assets.mjs` 生成 `assets/manifest.js`），请优先在对应绑定镜头的 `@shot` 块中引用这些图片，并结合当前风格的推拉运镜、边框、标注或转场进行动效化呈现。

5. **严禁臆造 API 签名与未定义变量**：
   - 所有绘制方法必须严格以 `STYLE.md` 文档中的真实签名为准，绝不臆造回调写法（例如 `whiteboard` 的 `b.sketch(ds, opts)` 只接收 SVG 路径字符串或 `{ d, color, width, fill }` 数组，绝不接收回调）。
   - 若使用 `b.figure(spec, opts)` 等人物 API，必须在 `index.html` 的 `build` 内直接定义 `const CAST = { ... }`（每个角色含完整属性对象），严禁直接引用未定义的外部 `CAST.xxx` 变量；同时确保 `<head>` 引入对应风格的 CSS（如 `ink` 风格需引入 `lib/ink.css` 与 `lib/fonts-ink.css`）。

6. **防重叠与安全区排版铁律**：
   - 使用竖排书法（`vertical: true`）时，两句诗或双列文字必须横向错开 `x` 坐标（列间距至少 `160px`，例如左列 `x=150`、右列 `x=330`），严禁把横排文字放在竖排文字相同的 `x` 坐标区域内造成压字；
   - 所有文字的 `y` 坐标须控制在画面安全区内（16:9 横屏底部留出至少 `140px` 字幕区），避免超出画框（`outside the frame`）；
   - 水墨/白板切换新段落（`b.section`）时，首元素入场时间应使用 `Math.max(s.ready, T.start(...))`，避免镜头尚未平移到位就开始绘制。

7. **入口函数铁律（`PROMO.compose` 严禁误写为 `EV.composition`）**：
   - 凡是 `<head>` 中引入了 `lib/promo.js` 的风格（如 `chat`、`parable`、`pencil`、`dossier`、`manga`、`shadow`、`qinglu`、`swiss`、`launch`、`blueprint` 等），入口**必须**严格使用 `PROMO.compose({ bpm: 100, offset: 0, grain: false, tail: 1.5, theme: { bg, fg, ink, paper, accent, muted, fonts: { display, sans, serif, mono } }, build: async (F) => { ... } })`，并在 `build` 内通过 `const T = F.T` 获取旁白时间 `T.start('shot_01')` / `T.end('shot_01')`；
   - **严禁**对 `PROMO.*` 风格使用 `EV.composition(...)`（`EV.composition` 不会初始化 `F.theme.fonts`、`F.layer()` 与 `F.T`，必然导致 `Cannot read properties of undefined (reading 'fonts')` 崩溃）；
   - 以 `chat` 风格为例，`C.stage(L)` 的参数 `L` 必须是 `const L = F.layer('', 1);` 创建的图层节点（绝不能传数字 `0`），请严格对照下方官方范例骨架调用。

8. **数值坐标与 `Board.overview` 防护铁律（严禁产生 `NaN`）**：
   - 所有绘制 API（`b.text` / `b.rect` / `b.circle` / `b.arrow` / `b.box` / `b.sketch` 等）的 `x`、`y`、`w`、`h`、`size`、`at`、`dur` 必须为合法有限数字，**严禁**传入 `undefined`、`null` 或可能算出 `NaN` 的表达式（如未检查的 `obj.x + 100`）；
   - `whiteboard` 风格调用 `b.overview(...)` 前，必须确保画板上已绘制至少一个合法元素，且传入的 `at` / `dur` / `pad` 均为有限数字；若不确定或容易触发 `best is not iterable`，可直接省略 `b.overview()` 或改用普通的镜头缩放/总结卡片收尾。
"""


def format_shot_anchor_block(shot_id: str, code_body: str) -> str:
    """将单镜代码体标准化包裹在成对 // @shot 锚点注释内。"""
    sid = shot_id.strip()
    if not sid:
        raise ValueError("shot_id 不能为空")
    start_tag = SHOT_ANCHOR_START_FMT.format(shot_id=sid)
    end_tag = SHOT_ANCHOR_END_FMT.format(shot_id=sid)
    body = code_body.strip("\n")
    return f"{start_tag}\n{body}\n{end_tag}"


def _load_style_md_excerpt(style_id: str, max_chars: int = 28000) -> str:
    """读取指定风格的 STYLE.md 内容，超长时保留核心前半部分。"""
    style = get_style(style_id)
    if not style or not style.get("style_md_path"):
        return f"（未找到风格 {style_id} 的 STYLE.md，请遵循标准 BB-Video core.js 规范）"
    path = Path(style["style_md_path"])
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8", errors="ignore")
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n\n...（STYLE.md 后续章节已省略，请优先遵守上述核心 API 与布局规范）"


def _format_assets_section(assets: list[BaseImageAsset] | list[dict[str, Any]] | None) -> str:
    """将基础图片资产列表格式化为 Prompt 说明段落。"""
    if not assets:
        return "（当前未导入基础图片，请纯用当前风格的矢量/画布代码绘制画面。）"
    lines = ["项目已导入以下基础图片（已通过 assets.mjs 预处理至 assets/manifest.js）："]
    for item in assets:
        d = item.model_dump() if hasattr(item, "model_dump") else dict(item)
        fname = d.get("filename", "")
        caption = d.get("caption", "") or "无补充说明"
        bound = d.get("bound_shot_ids") or []
        bind_str = f"绑定镜头：{', '.join(bound)}" if bound else "全局素材（请根据文案语境自动安排入画）"
        lines.append(f"- `{fname}`（{bind_str}）｜说明：{caption}")
    return "\n".join(lines)


def _load_style_official_example_html(
    style_id: str,
    workflow_mode: str = "explainer",
    max_chars: int = 4200,
) -> str:
    """按制作模式读取指定风格的 BB-Video 官方范例 HTML，供 AI 学习高级组件与布局写法。"""
    bb_root = get_bb_video_root()
    clean = (style_id or "").strip().lower()
    if not clean:
        return ""
    is_promo = str(workflow_mode or "").strip().lower() == "promo"
    candidates: list[Path] = []
    if not is_promo:
        candidates.extend([
            bb_root / "explainer" / "templates" / f"{clean}.html",
            bb_root / "styles" / clean / "explain.html",
        ])
    candidates.append(bb_root / "styles" / clean / "index.html")

    sample_path = next((p for p in candidates if p.is_file()), None)
    if sample_path is None:
        return ""
    try:
        text = sample_path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ""
    if not text:
        return ""
    if len(text) > max_chars:
        text = text[:max_chars] + "\n<!-- ...（官方范例后续代码省略） -->"
    return text


def build_generation_context(
    *,
    style_id: str,
    workflow_mode: str = "explainer",
    brief_md: str = "",
    timeline_data: dict[str, Any] | None = None,
    starter_html: str = "",
    assets: list[BaseImageAsset] | list[dict[str, Any]] | None = None,
    extra_instruction: str = "",
    motion_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """统一构建初次生成、零 API 导出、流式生成、续写与局改共用的标准上下文。"""
    clean_style = (style_id or "").strip().lower() or "whiteboard"
    mode = "promo" if str(workflow_mode or "").strip().lower() == "promo" else "explainer"
    if clean_style == "supercut" and mode != "promo":
        raise ValueError("风格 supercut 仅支持宣传片模式（promo），请切换制作模式或更换其他视觉风格。")

    style = get_style(clean_style) or {"id": clean_style, "name_zh": clean_style}
    style_md = _load_style_md_excerpt(clean_style)
    official_example = _load_style_official_example_html(clean_style, workflow_mode=mode)

    tl = timeline_data or {}
    compact_lines: list[dict[str, Any]] = []
    for l in (tl.get("lines") or []):
        item: dict[str, Any] = {
            "id": l.get("id"),
            "start": l.get("start"),
            "end": l.get("end"),
            "text": l.get("text", ""),
        }
        if l.get("silence"):
            item["silence"] = True
        # 保留解说模式下的词级时间锚点摘要，供动作精准对词
        raw_words = l.get("words") or []
        if mode == "explainer" and raw_words:
            item["words"] = [
                {"text": w.get("text", ""), "start": w.get("start"), "end": w.get("end")}
                for w in raw_words[:32]
            ]
        compact_lines.append(item)

    return {
        "style_id": clean_style,
        "style": style,
        "workflow_mode": mode,
        "style_md": style_md,
        "official_example": official_example,
        "brief_md": brief_md.strip(),
        "timeline_duration": tl.get("duration", 0),
        "compact_lines": compact_lines,
        "assets_section": _format_assets_section(assets),
        "starter_html": starter_html.strip(),
        "extra_instruction": (extra_instruction or "").strip(),
        "motion_plan": motion_plan,
    }


def build_initial_code_prompt(
    *,
    style_id: str,
    brief_md: str,
    timeline_data: dict[str, Any],
    starter_html: str,
    assets: list[BaseImageAsset] | list[dict[str, Any]] | None = None,
    extra_instruction: str = "",
    workflow_mode: str = "explainer",
    motion_plan: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """组装 AI 初始视频代码生成所需的 (system_prompt, user_prompt)。"""
    ctx = build_generation_context(
        style_id=style_id,
        workflow_mode=workflow_mode,
        brief_md=brief_md,
        timeline_data=timeline_data,
        starter_html=starter_html,
        assets=assets,
        extra_instruction=extra_instruction,
        motion_plan=motion_plan,
    )
    style = ctx["style"]
    style_md = ctx["style_md"]
    official_example = ctx["official_example"]
    is_promo = ctx["workflow_mode"] == "promo"

    # 解说模式与宣传片模式使用严格分离的时钟规范，避免提示词内部冲突
    base_spec = SHOT_ANCHOR_SPEC_MD
    if is_promo:
        base_spec = base_spec.replace(
            "所有元素入场与动画时间点必须锚定 `T.start(\"<id>\")` / `T.word(\"<id>\", \"关键词\")` / `T.end(\"<id>\")`，严禁写死秒数。",
            "宣传片模式严格使用 `F.beat(n)` / `bpm` / `offset` 驱动节奏，严禁依赖 `timeline.js` 或 `T.start()`。",
        )

    mode_spec = (
        "\n\n## 当前为「宣传片模式（Promo · 无旁白 BPM 踩点）」\n"
        "- 请使用 `PROMO.compose({ bpm: 100, offset: 0.3, duration: <总秒数>, ... })` 与 `F.beat(n)` 强踩节拍推进画面，**不要依赖 `timeline.js` / `T.start()`**；\n"
        "- 仍需用 `// @shot:start id=<id>` 与 `// @shot:end id=<id>` 包裹每个节奏段落，以便后续支持局部微创修复；\n"
        "- 画面文字极简大字冲击，充分利用该风格专属动效与 `sound.js` 音效卡点。\n"
        if is_promo
        else "\n\n## 当前为「解说模式（Explainer · 旁白与词级时间轴驱动）」\n"
        "- 严格通过 `T.start(\"<id>\")` / `T.word(\"<id>\", \"关键词\")` / `T.end(\"<id>\")`（`PROMO.compose` 中使用 `const T = F.T`）驱动镜头与动作触发；\n"
        "- 请充分调用该风格 `STYLE.md` 中的标志性高级组件（例如：`chat` 风格优先使用 `theme: 'im'`、`C.cast` 的代码人物 `look` 头像、`T.card` 与 `A.focus()`；`parable` 运用双人对比动作；`ink` 运用竖排书法与印章），严禁退化成枯燥纯文字卡片。\n"
    )

    system_prompt = (
        "你是 FrameMind 代码视频首席动效工程师，精通 BB-Video 纯函数时间驱动渲染引擎（window.renderFrame(t)）。\n"
        "你的任务是根据用户提供的事实清单、词级时间轴、基础图片素材、官方风格范例与风格规范，"
        "编写一个完整、可直接运行且能通过 `render.mjs --check` 的 `index.html` 文件。\n"
        "请直接输出完整的 HTML 代码（包裹在 ```html ... ``` 代码块中），不要省略任何既有脚本引用。\n\n"
        f"{base_spec}"
        f"{mode_spec}"
    )

    compact_lines = ctx["compact_lines"]

    user_parts = [
        f"## 1. 目标视觉风格：{style.get('name_zh', style_id)} (`{ctx['style_id']}`)",
        style_md,
        "\n## 2. 项目事实与文案清单（brief.md）",
        ctx["brief_md"] or "（无）",
        "\n## 3. 配音时间轴（timeline.json 精简版，总时长 "
        f"{ctx['timeline_duration']} 秒）",
        "```json\n" + json.dumps(compact_lines, ensure_ascii=False, indent=2) + "\n```",
        "\n## 4. 已导入的基础图片素材",
        ctx["assets_section"],
    ]
    if official_example:
        user_parts.extend([
            f"\n## 5. 官方 `{ctx['style_id']}` 风格范例代码参考（请学习其组件调用方式与高级质感，但内容必须 100% 替换为本项目文案）",
            "```html\n" + official_example + "\n```",
        ])
    if ctx["motion_plan"]:
        user_parts.extend([
            "\n## 5.5 已批准的逐镜运动计划（motion_plan.json，请严格按已解析的时间区间与目标对象执行，严禁擅自更改受保护文字）",
            "```json\n" + json.dumps(ctx["motion_plan"], ensure_ascii=False, indent=2) + "\n```",
        ])
    user_parts.extend([
        "\n## 6. 底部字幕安全区硬约束（防字幕与画面文字重叠）",
        "- 画面底部 18% 区域（16:9 画布 y > 885px，9:16 画布 y > 1570px）为字幕专用安全区，禁止放置任何公式、正文文字、图例或卡片底边。",
        "- 所有核心图形、推导步骤与标注文字请整体上移并居中排布在画面顶部 8%–80% 区域内。",
        "\n## 7. 当前项目起始模板（index.html）",
        "请保留模板中的 `lib/*.js`、`importmap`、`timeline.js`（宣传片模式可不引入）以及有图片时的 `assets/manifest.js` 引入，仅完善/重写核心绘制逻辑，并严格使用 `// @shot:start id=<id>` 与 `// @shot:end id=<id>` 包裹每个镜头：",
        "```html\n" + ctx["starter_html"] + "\n```",
    ])
    if ctx["extra_instruction"]:
        user_parts.append(f"\n## 8. 额外创作要求\n{ctx['extra_instruction']}")

    return system_prompt, "\n".join(user_parts)


def export_zero_api_prompt(system_prompt: str, user_prompt: str) -> str:
    """将 (system_prompt, user_prompt) 合并为单份可复制文本（供 Google AI Studio 网页版零 API 使用）。"""
    return f"{system_prompt.strip()}\n\n---\n\n{user_prompt.strip()}\n"


_HTML_FENCE_RE = re.compile(r"```(?:html)?\s*(<!DOCTYPE\s+html[\s\S]*?</html>)\s*```", re.IGNORECASE)
_RAW_HTML_RE = re.compile(r"(<!DOCTYPE\s+html[\s\S]*?</html>)", re.IGNORECASE)
_FALLBACK_HTML_RE = re.compile(r"(<html\b[\s\S]*?</html>)", re.IGNORECASE)


def extract_html_from_llm_response(raw_text: str) -> str:
    """从大模型返回文本中精准提取完整 HTML 文档，提取失败时抛出 ValueError。"""
    text = (raw_text or "").strip()
    m = _HTML_FENCE_RE.search(text)
    if m:
        return m.group(1).strip() + "\n"
    m2 = _RAW_HTML_RE.search(text)
    if m2:
        return m2.group(1).strip() + "\n"
    m3 = _FALLBACK_HTML_RE.search(text)
    if m3:
        return "<!DOCTYPE html>\n" + m3.group(1).strip() + "\n"
    raise ValueError("未能从模型返回内容中提取到完整的 <!DOCTYPE html> ... </html> 代码")


def build_segment_patch_prompt(
    *,
    style_id: str,
    shot_id: str,
    current_shot_code: str,
    timeline_data: dict[str, Any],
    instruction: str,
    assets: list[BaseImageAsset] | list[dict[str, Any]] | None = None,
    lint_errors: list[str] | None = None,
    still_paths: list[str] | None = None,
) -> tuple[str, str]:
    """打包按时间片段 AI 局部微创修复所需的精简上下文 (system_prompt, user_prompt)。"""
    style = get_style(style_id) or {"id": style_id, "name_zh": style_id}
    lines = timeline_data.get("lines") or []
    target_idx = next((i for i, l in enumerate(lines) if str(l.get("id")) == shot_id), -1)
    target_line = lines[target_idx] if target_idx >= 0 else {"id": shot_id}
    prev_line = lines[target_idx - 1] if target_idx > 0 else None
    next_line = lines[target_idx + 1] if 0 <= target_idx < len(lines) - 1 else None

    system_prompt = (
        "你是 FrameMind 代码视频局部微创修复专家。\n"
        "你的任务是**仅重写指定单个镜头锚点内的 JS 代码体**，严禁输出整个 HTML 文件，也严禁修改其他镜头。\n"
        "请直接将修改后的代码体包裹在 ```js ... ``` 中返回，并严格遵守纯函数时间铁律（使用 T.start / T.word，禁止硬编码秒数）。"
    )

    neighbor_lines: list[str] = []
    if prev_line:
        neighbor_lines.append(
            f"- 上一镜 `{prev_line.get('id')}` ({prev_line.get('start')}s–{prev_line.get('end')}s)：{prev_line.get('text', '（静默）')}"
        )
    if next_line:
        neighbor_lines.append(
            f"- 下一镜 `{next_line.get('id')}` ({next_line.get('start')}s–{next_line.get('end')}s)：{next_line.get('text', '（静默）')}"
        )

    user_parts = [
        f"## 1. 目标片段与风格",
        f"- 视觉风格：{style.get('name_zh', style_id)} (`{style_id}`)",
        f"- 锁定镜头锚点：`{shot_id}`（{target_line.get('start', 0)}s – {target_line.get('end', 0)}s）",
        f"- 本镜台词：{target_line.get('text', '（静默）')}",
        "\n## 2. 本镜词级时间轴（可精准锚定 T.word）",
        "```json\n" + json.dumps(target_line, ensure_ascii=False, indent=2) + "\n```",
    ]
    if neighbor_lines:
        user_parts.append("\n## 3. 前后镜头衔接参考\n" + "\n".join(neighbor_lines))

    user_parts.extend([
        "\n## 4. 本镜可用基础图片素材",
        _format_assets_section(assets),
        "\n## 5. 当前锁定片段代码",
        "```js\n" + current_shot_code.strip() + "\n```",
        "\n## 6. 用户修改指令（请严格按此重构本镜）",
        instruction.strip() or "优化本镜视觉呈现与信息密度",
    ])
    if still_paths:
        user_parts.append(f"\n（已附带该片段当前关键帧截图：{', '.join(still_paths)}）")
    if lint_errors:
        user_parts.append(
            "\n## 7. 上一轮 --check 质检报错（本次必须全部修复）\n"
            + "\n".join(f"- {err}" for err in lint_errors)
        )

    return system_prompt, "\n".join(user_parts)


_HEAD_BLOCK_RE = re.compile(r"(<head\b[^>]*>)([\s\S]*?)(</head>)", re.IGNORECASE)
_TITLE_TAG_RE = re.compile(r"<title\b[^>]*>[\s\S]*?</title>", re.IGNORECASE)
_META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_STYLE_TAG_RE = re.compile(r"<style\b[^>]*>[\s\S]*?</style>", re.IGNORECASE)
_LINK_TAG_RE = re.compile(r"<link\b[^>]*>", re.IGNORECASE)
_IMPORTMAP_TAG_RE = re.compile(
    r"""<script\b[^>]*\btype\s*=\s*["']importmap["'][^>]*>[\s\S]*?</script>""",
    re.IGNORECASE,
)
_SCRIPT_SRC_TAG_RE = re.compile(r"""<script\b[^>]*\bsrc\s*=\s*["']([^"']+)["'][^>]*>\s*</script>""", re.IGNORECASE)


def _resolve_style_template_html(style_id: str) -> str:
    """读取指定视觉风格对应的 BB-Video 官方模板 index.html 内容。"""
    bb_root = get_bb_video_root()
    clean = (style_id or "whiteboard").strip().lower()
    candidates = [
        bb_root / "explainer" / "templates" / clean / "index.html",
        bb_root / "styles" / clean / "index.html",
        bb_root / "promo" / "templates" / "project" / "index.html",
    ]
    for fp in candidates:
        if fp.is_file():
            return fp.read_text(encoding="utf-8", errors="ignore")
    return ""


def ensure_style_head_tags(
    html: str,
    style_id: str,
    *,
    project_dir: Path | None = None,
) -> str:
    """源头防呆：校验并同步 index.html 的 <head> 依赖标签与当前 style_id 一致。

    - 自动清除旧风格残留的 lib/<old>.css 与 lib/<old>.js，替换为当前风格官方模板所需的依赖；
    - 保留原文档的 <title>、<meta> 与自定义内联 <style>；
    - 自动补齐 assets/manifest.js 与 timeline.js（若项目存在对应文件或原文档已引用）。
    """
    if not html or not style_id:
        return html

    head_match = _HEAD_BLOCK_RE.search(html)
    if not head_match:
        return html

    tpl_html = _resolve_style_template_html(style_id)
    tpl_head_match = _HEAD_BLOCK_RE.search(tpl_html) if tpl_html else None
    if not tpl_head_match:
        return html

    cur_head = head_match.group(2)
    tpl_head = tpl_head_match.group(2)

    # 1. 保留原文档的 <meta> 与 <title>
    metas = _META_TAG_RE.findall(cur_head) or ['<meta charset="utf-8">']
    title_m = _TITLE_TAG_RE.search(cur_head)
    title_tag = title_m.group(0) if title_m else "<title>FrameMind Code Video</title>"

    # 2. 提取官方模板中的 <link>、<script type="importmap"> 与 <script src="...">
    tpl_links = _LINK_TAG_RE.findall(tpl_head)
    tpl_importmaps = _IMPORTMAP_TAG_RE.findall(tpl_head) or _IMPORTMAP_TAG_RE.findall(cur_head)
    tpl_scripts: list[tuple[str, str]] = [
        (m.group(1).strip(), m.group(0))
        for m in _SCRIPT_SRC_TAG_RE.finditer(tpl_head)
    ]

    # 3. 保留原文档内联 <style>；若原文档无 <style> 且模板有，则继承模板 <style>
    styles = _STYLE_TAG_RE.findall(cur_head) or _STYLE_TAG_RE.findall(tpl_head)

    # 4. 确保 assets/manifest.js、characters.js、timeline.js 正确挂接（去重且不重复引入）
    ordered_scripts: list[str] = []
    seen_src: set[str] = set()

    def _add_script(src: str, tag: str | None = None) -> None:
        key = src.strip()
        if not key or key in seen_src:
            return
        seen_src.add(key)
        ordered_scripts.append(tag or f'<script src="{key}"></script>')

    for src, tag in tpl_scripts:
        # 若模板引用了本地不存在的 characters.js，先按项目实际存在情况决定
        if src == "characters.js" and project_dir and not (project_dir / "characters.js").is_file():
            continue
        _add_script(src, tag)

    # 若项目包含 assets/manifest.js 或原文档已引入，则确保引入
    has_manifest = (
        (project_dir is not None and (project_dir / "assets" / "manifest.js").is_file())
        or "assets/manifest.js" in cur_head
    )
    if has_manifest:
        _add_script("assets/manifest.js")

    # 旁白驱动模式（存在 timeline.js）确保引入 timeline.js
    has_timeline = (
        (project_dir is not None and (project_dir / "timeline.js").is_file())
        or "timeline.js" in cur_head
    )
    if has_timeline:
        _add_script("timeline.js")

    new_head_lines = [
        *metas,
        title_tag,
        *tpl_links,
        *styles,
        *tpl_importmaps,
        *ordered_scripts,
    ]
    new_head_block = f"{head_match.group(1)}\n" + "\n".join(new_head_lines) + f"\n{head_match.group(3)}"
    return html[: head_match.start()] + new_head_block + html[head_match.end() :]


def _build_runtime_error_hints(error_message: str) -> str:
    """将常见 BB-Video 底层引擎报错翻译为 AI 可直接执行的根因诊断与修复指令。"""
    msg = (error_message or "").strip()
    if not msg:
        return ""
    hints: list[str] = []
    if "best is not iterable" in msg or "Board.overview" in msg:
        hints.append(
            "- **根因诊断（`best is not iterable` at `Board.overview`）**："
            "`whiteboard.js` 在计算总览徽章位置时，因画板上某个绘制元素的坐标/尺寸（`x/y/w/h`）出现 `NaN`/`undefined`，或 `b.overview(...)` 传入了非法数值参数，导致避让评分全部为 `NaN`、`best` 为 `null` 进而解构报错。\n"
            "  **必做修复**：(1) 全面检查所有绘制调用（`b.text`/`b.rect`/`b.box`/`b.circle`/`b.arrow`/`b.sketch`）的坐标与尺寸，杜绝 `undefined`/`NaN`；"
            "(2) 检查 `b.overview(...)` 所在行，确保 `at`/`dur` 为有效有限数字，或直接移除有问题的 `b.overview(...)` 改用普通总结画面。"
        )
    if "reading 'fonts'" in msg or "EV.composition" in msg:
        hints.append(
            "- **根因诊断（`Cannot read properties of undefined (reading 'fonts')`）**："
            "使用了 `lib/promo.js` 的风格却误用了 `EV.composition` 入口，请立刻改为 `PROMO.compose({ ..., build: async (F) => { ... } })`。"
        )
    if "parent.appendChild is not a function" in msg or ("manga.js" in msg and ("shape" in msg or "shaded" in msg or "line" in msg)):
        hints.append(
            "- **根因诊断（`parent.appendChild is not a function` at `manga.js`）**："
            "在 `panel.draw((g, k) => { ... })` 中调用 `k.shape` 或 `k.line` 时漏传了第 1 个 SVG 容器参数 `g`，或传了非法对象 `{ ellipse: [...] }`。\n"
            "  **真实签名与必做修复**：\n"
            "  1) `k.shape(g, d, o)`：第 1 参必须是 `g`，第 2 参必须是 SVG path 字符串（如 `k.ellipseD(k.X(0.5), k.Y(0.5), k.w*0.2, k.h*0.2)` 或 `k.ptsD([[k.X(0.1), k.Y(0.1)], ...])`），绝不能传 `{ ellipse/rect }` 对象；\n"
            "  2) `k.line(g, pts, w, o)`：第 1 参必须是 `g`，第 2 参是像素坐标数组 `[[k.X(x1), k.Y(y1)], [k.X(x2), k.Y(y2)]]`，第 3 参是像素线宽数字（如 `4`）；\n"
            "  3) `k.sv('rect', { x: k.X(0.1), y: k.Y(0.1), width: k.w*0.2, height: k.h*0.2, fill: k.paper, stroke: k.ink, 'stroke-width': 3 }, g)` 也可直接绘制基础几何图形。\n"
            "  请全面检查整份 `index.html` 中所有 `.draw((g, k) => ...)` 回调，把所有 `k.shape` / `k.line` / `k.sparkle` 全部修正为真实签名！"
        )
    if "is not a function" in msg:
        hints.append(
            "- **根因诊断（`is not a function`）**："
            "调用了当前风格引擎不存在的方法名或传错了参数类型（例如回调而非数据对象），请严格对照 `STYLE.md` 与下方官方范例替换。"
        )
    if not hints:
        return ""
    return "### 引擎底层报错精准诊断（请优先按以下根因定位修复）\n" + "\n".join(hints)


def build_global_fix_prompt(
    *,
    style_id: str,
    current_html: str,
    brief_md: str,
    timeline_data: dict[str, Any],
    error_message: str = "",
    lint_issues: list[str] | None = None,
    extra_instruction: str = "",
) -> tuple[str, str]:
    """组装浏览器运行时报错 / 质检错误的一键 AI 全局修复 Prompt。"""
    style = get_style(style_id) or {"id": style_id, "name_zh": style_id}
    style_md = _load_style_md_excerpt(style_id, max_chars=20000)
    official_example = _load_style_official_example_html(style_id)

    system_prompt = (
        "你是 FrameMind 代码视频首席排错与自愈工程师，精通 BB-Video 渲染引擎与 --check 自动质检规范。\n"
        "你的任务是根据浏览器运行时报错堆栈与 --check 质检问题，**对整份 index.html（包括 <head> 依赖、入口函数 PROMO.compose、全局布局与所有 @shot 片段）进行精准修复**。\n"
        "如果发现当前代码用错了入口函数（例如误用 `EV.composition` 而非 `PROMO.compose`）或 API 签名与官方范例不符，**必须直接按官方范例骨架重构修复**。\n"
        "必须严格保留所有 `// @shot:start id=<id>` 与 `// @shot:end id=<id>` 锚点，修复所有报错与重叠/出画/缺参问题，并直接输出完整的 HTML 文档（包裹在 ```html ... ``` 中）。\n\n"
        f"{SHOT_ANCHOR_SPEC_MD}"
    )

    compact_lines = [
        {
            "id": l.get("id"),
            "start": l.get("start"),
            "end": l.get("end"),
            "text": l.get("text", ""),
        }
        for l in (timeline_data.get("lines") or [])
    ]

    diag_blocks: list[str] = []
    if (error_message or "").strip():
        diag_blocks.append("### 浏览器/渲染运行时报错\n```text\n" + error_message.strip()[:3000] + "\n```")
        runtime_hints = _build_runtime_error_hints(error_message)
        if runtime_hints:
            diag_blocks.append(runtime_hints)
    if lint_issues:
        diag_blocks.append(
            "### render.mjs --check 自动质检问题列表\n"
            + "\n".join(f"- {item}" for item in lint_issues[:30])
        )
        if any("@shot:start" in str(item) or "锚点" in str(item) for item in lint_issues):
            diag_blocks.append(
                "### 锚点补齐强制指令\n"
                "- 当前 `index.html` 缺少成对的 `// @shot:start id=shot_XX` 与 `// @shot:end id=shot_XX` 注释标记。\n"
                "- 请严格对照下方 `timeline.json` 中的每一个 `id`（如 `shot_01`、`shot_02`…），在 `build` 函数内把对应镜头的代码段完整包裹在 `// @shot:start id=<id>` 和 `// @shot:end id=<id>` 之间，一个都不能漏。"
            )
    if not diag_blocks:
        diag_blocks.append("（未提供具体报错堆栈，请全面检查语法、API 签名、T.word 参数、排版重叠与画面安全区。）")

    user_parts = [
        f"## 1. 目标视觉风格：{style.get('name_zh', style_id)} (`{style_id}`)",
        style_md,
        "\n## 2. 本次必须全部修复的报错与质检问题",
        "\n\n".join(diag_blocks),
        "\n## 3. 配音时间轴（timeline.json 精简版）",
        "```json\n" + json.dumps(compact_lines, ensure_ascii=False, indent=2) + "\n```",
        "\n## 4. 项目事实与文案（brief.md）",
        brief_md.strip() or "（无）",
    ]
    if official_example:
        user_parts.extend([
            f"\n## 5. 官方 `{style_id}` 风格正确入口与调用范例（排错时请严格以此校验入口函数与 API 签名）",
            "```html\n" + official_example + "\n```",
        ])
    user_parts.extend([
        "\n## 6. 当前待修复的完整 index.html",
        "```html\n" + current_html.strip() + "\n```",
    ])
    if (extra_instruction or "").strip():
        user_parts.append(f"\n## 7. 用户补充修复要求\n{extra_instruction.strip()}")

    return system_prompt, "\n".join(user_parts)


def build_chat_edit_prompt(
    *,
    style_id: str,
    current_html: str,
    brief_md: str,
    timeline_data: dict[str, Any],
    messages: list[dict[str, str]],
    selected_shot_ids: list[str] | None = None,
    assets: list[BaseImageAsset] | list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """组装多镜头 / 全局 AI 对话式修改 Prompt（支持多轮对话上下文与限定镜头范围）。"""
    style = get_style(style_id) or {"id": style_id, "name_zh": style_id}
    style_md = _load_style_md_excerpt(style_id, max_chars=18000)
    official_example = _load_style_official_example_html(style_id, max_chars=3600)
    shot_ids = [s.strip() for s in (selected_shot_ids or []) if s and s.strip()]

    if shot_ids:
        scope_rule = (
            f"本次用户**仅选中了以下 {len(shot_ids)} 个镜头**：`{', '.join(shot_ids)}`。\n"
            "你必须**只修改这些选中镜头对应的 `// @shot:start` ~ `// @shot:end` 区域**（以及与之直接相关的局部参数），"
            "**严格保持其余未选中镜头的代码、时序与画面原封不动**。"
        )
    else:
        scope_rule = (
            "本次为**全片全局修改模式**，你可以按用户要求统筹调整全片布局、人物大小、文字位置、配色、留白、动效与多个镜头。"
        )

    system_prompt = (
        "你是 FrameMind 代码视频工坊的首席视觉导演与 BB-Video 工程师。\n"
        "用户正在预览画面，并通过多轮对话向你提出视觉布局、构图避让、节奏留白、文字精简、风格配色等多镜头或全局修改需求。\n"
        f"{scope_rule}\n"
        "硬性规范：\n"
        "1. 必须严格保留所有 `// @shot:start id=<id>` 与 `// @shot:end id=<id>` 锚点，不得删减或重命名锚点 ID。\n"
        "2. 严格遵守目标风格的真实 API 签名（例如 `manga.js` 中 `k.line(g, pts, widthPx, opts)`、`k.shape(g, k.ptsD(...), opts)` 的第一个参数必须是 SVG 容器 `g`，坐标必须用 `k.X(...)` / `k.Y(...)`）。\n"
        "3. 避免文字/旁白框遮挡人物头部或主体，必要时缩小人物 `size`、错开 `x/y` 位置或精简文字。\n"
        "4. 输出格式：先用 **1~3 句简洁中文** 总结你本次具体改了哪些位置，随后紧跟完整的最新 HTML 代码（必须包裹在 ```html ... ``` 中）。\n\n"
        f"{SHOT_ANCHOR_SPEC_MD}"
    )

    compact_lines = [
        {
            "id": l.get("id"),
            "start": l.get("start"),
            "end": l.get("end"),
            "text": l.get("text", ""),
        }
        for l in (timeline_data.get("lines") or [])
    ]

    history_lines: list[str] = []
    for m in messages[-12:]:
        role = "用户" if m.get("role") == "user" else "AI 导演"
        content = (m.get("content") or "").strip()
        if content:
            history_lines.append(f"**{role}**：{content}")

    user_parts = [
        f"## 1. 目标视觉风格：{style.get('name_zh', style_id)} (`{style_id}`)",
        style_md,
        "\n## 2. 本次修改范围",
        f"- 选中镜头：{', '.join(shot_ids)}" if shot_ids else "- 全片全局（所有镜头均可按需统筹修改）",
        "\n## 3. 配音时间轴（timeline.json 精简版）",
        "```json\n" + json.dumps(compact_lines, ensure_ascii=False, indent=2) + "\n```",
    ]
    assets_sec = _format_assets_section(assets)
    if assets_sec:
        user_parts.extend(["\n## 4. 已上传基础图片资产", assets_sec])
    if official_example:
        user_parts.extend([
            f"\n## 5. 官方 `{style_id}` 风格调用范例（请严格遵循其 API 签名）",
            "```html\n" + official_example + "\n```",
        ])
    user_parts.extend([
        "\n## 6. 当前完整 index.html",
        "```html\n" + current_html.strip() + "\n```",
        "\n## 7. 多轮对话修改需求（请以最后一条用户消息为核心指令）",
        "\n\n".join(history_lines) if history_lines else "（无）",
    ])
    if (brief_md or "").strip():
        user_parts.append("\n## 8. 项目文案参考（brief.md）\n" + brief_md.strip()[:2000])

    return system_prompt, "\n".join(user_parts)
