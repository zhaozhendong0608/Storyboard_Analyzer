"""代码视频 AI 代码生成与局部微创修复 Prompt 编排模块。

T4.3：定义可局部修复的 @shot 代码锚点规范与纯函数时间铁律；
后续 T4.4 / T5.2 将在此基础上扩展初始代码生成与按时间片段局部修复 Prompt 组装。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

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


def build_initial_code_prompt(
    *,
    style_id: str,
    brief_md: str,
    timeline_data: dict[str, Any],
    starter_html: str,
    assets: list[BaseImageAsset] | list[dict[str, Any]] | None = None,
    extra_instruction: str = "",
) -> tuple[str, str]:
    """组装 AI 初始视频代码生成所需的 (system_prompt, user_prompt)。"""
    style = get_style(style_id) or {"id": style_id, "name_zh": style_id}
    style_md = _load_style_md_excerpt(style_id)

    system_prompt = (
        "你是 FrameMind 代码视频首席动效工程师，精通 BB-Video 纯函数时间驱动渲染引擎（window.renderFrame(t)）。\n"
        "你的任务是根据用户提供的事实清单、词级时间轴、基础图片素材与风格规范，"
        "编写一个完整、可直接运行且能通过 `render.mjs --check` 的 `index.html` 文件。\n"
        "请直接输出完整的 HTML 代码（包裹在 ```html ... ``` 代码块中），不要省略任何既有脚本引用。\n\n"
        f"{SHOT_ANCHOR_SPEC_MD}"
    )

    compact_lines = [
        {
            "id": l.get("id"),
            "start": l.get("start"),
            "end": l.get("end"),
            "text": l.get("text", ""),
            **({"silence": True} if l.get("silence") else {}),
        }
        for l in (timeline_data.get("lines") or [])
    ]

    user_parts = [
        f"## 1. 目标视觉风格：{style.get('name_zh', style_id)} (`{style_id}`)",
        style_md,
        "\n## 2. 项目事实与文案清单（brief.md）",
        brief_md.strip() or "（无）",
        "\n## 3. 配音时间轴（timeline.json 精简版，总时长 "
        f"{timeline_data.get('duration', 0)} 秒）",
        "```json\n" + json.dumps(compact_lines, ensure_ascii=False, indent=2) + "\n```",
        "\n## 4. 已导入的基础图片素材",
        _format_assets_section(assets),
        "\n## 5. 当前项目起始模板（index.html）",
        "请保留模板中的 `lib/*.js`、`timeline.js`（以及有图片时的 `assets/manifest.js`）引入，仅完善/重写核心绘制逻辑，并严格使用 `// @shot:start id=<id>` 与 `// @shot:end id=<id>` 包裹每个镜头：",
        "```html\n" + starter_html.strip() + "\n```",
    ]
    if extra_instruction.strip():
        user_parts.append(f"\n## 6. 额外创作要求\n{extra_instruction.strip()}")

    return system_prompt, "\n".join(user_parts)


def export_zero_api_prompt(system_prompt: str, user_prompt: str) -> str:
    """将 (system_prompt, user_prompt) 合并为单份可复制文本（供 Google AI Studio 网页版零 API 使用）。"""
    return f"{system_prompt.strip()}\n\n---\n\n{user_prompt.strip()}\n"


_HTML_FENCE_RE = re.compile(r"```(?:html)?\s*(<!DOCTYPE\s+html[\s\S]*?</html>)\s*```", re.IGNORECASE)
_RAW_HTML_RE = re.compile(r"(<!DOCTYPE\s+html[\s\S]*?</html>)", re.IGNORECASE)


def extract_html_from_llm_response(raw_text: str) -> str:
    """从大模型返回文本中精准提取完整 HTML 文档，提取失败时抛出 ValueError。"""
    text = (raw_text or "").strip()
    m = _HTML_FENCE_RE.search(text)
    if m:
        return m.group(1).strip() + "\n"
    m2 = _RAW_HTML_RE.search(text)
    if m2:
        return m2.group(1).strip() + "\n"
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
