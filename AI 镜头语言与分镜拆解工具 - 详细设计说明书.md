# AI 镜头语言与分镜拆解工具（Storyboard Analyzer）详细设计说明书

> **版本**：v1.1（纯本地预处理 + Google AI Studio 网页版协作架构，**无需接入任何大模型 API**）  
> **定位**：面向自媒体创作者与剪辑师的本地/在线视频分镜拆解工具。通过本地自动化预处理将视频降维打包，结合 **Google AI Studio 网页版** 完成多模态推理，再一键渲染归档为 Obsidian 知识库与 JSON 工程数据。

---

## 1. 核心架构思路（零 API 闭环）

本工具不依赖任何付费或免费大模型 API Key，而是采用 **“本地自动化预处理 → 网页版多模态推理 → 本地结构化归档”** 的极简三步闭环：

1. **本地预处理打包（`storyboard pack`）**：
   * 支持输入**本地视频**（MP4 / MOV / MKV）或**在线视频链接**（B站 / YouTube 等，通过 `yt-dlp` 拉取）。
   * 本地自动完成：切镜检测 + 边界转场识别 + 3x3 带时间戳拼图 + 16kHz 压缩音频 + 字幕/Whisper 逐字稿 + 组装好的 Prompt。
   * 全部产物整理到一个干净的拖放目录（Prompt Pack）。
2. **Google AI Studio 网页版推理（人工 10 秒拖放）**：
   * 打开 `aistudio.google.com`（免费网页版）。
   * **普通/长视频/本地视频**：把 Prompt Pack 里的拼图、音频、逐字稿和 Prompt 拖入网页，选择 `Gemini 2.5 Flash`（或 `Pro`）一键生成结构化 JSON。
   * **公开 YouTube 短视频捷径（≤ 10 分钟）**：甚至无需运行 `pack`，直接把 YouTube 链接粘贴进 AI Studio 网页版，配合本工具生成的标准 Prompt 即可直接出结果。
3. **本地校验与渲染归档（`storyboard render`）**：
   * 将网页版生成的 JSON 复制保存，运行 `render` 命令。
   * 本地自动用 `Pydantic` 校验时间轴完整度，并同时导出 **Obsidian Markdown 可视化分镜报告（`.md`）** 与 **机器可读时间轴数据（`.json`）**。

---

## 2. 系统总体数据流（Data Flow）

```mermaid
flowchart TD
    A["输入源 (--source 本地路径 / 在线 URL)"] --> B["统一接入层 Ingestor"]
    B -->|"在线 URL (B站/YouTube等)"| B1["yt-dlp 拉取低码率视频 + 字幕"]
    B -->|"本地视频"| B2["FFprobe 校验 + Content Hash 计算"]
    B1 --> C["预处理层 Preprocessor (支持哈希断点缓存)"]
    B2 --> C

    subgraph Preprocessor ["本地双模态降维预处理"]
        C --> C1["视觉流: PySceneDetect 切镜 + 边界亮度转场检测 + 3x3 时间戳拼图"]
        C --> C2["文本流: 现有字幕解析 或 Faster-Whisper / MLX-Whisper 转录"]
        C --> C3["音频流: FFmpeg 导出 16kHz 单声道 MP3"]
    end

    C1 & C2 & C3 --> D["打包器 Packer"]
    D --> E["输出 Prompt Pack 拖放目录\n(grids/ + audio.mp3 + 01_system_prompt.md + 02_user_prompt.md)"]
    E -->|"手动拖入 Google AI Studio 网页版"| F["网页版 Gemini 多模态推理\n(生成结构化 JSON)"]
    F -->|"保存为 raw_result.json 并执行 render"| G["校验与导出层 Exporter"]
    G --> G1["Obsidian Markdown 报告 (.md)"]
    G --> G2["机器可读时间轴数据 (.json)"]
```

---

## 3. 工程目录结构与模块职责

无需引入任何大模型 SDK，依赖极其轻量：

```text
storyboard_analyzer/
├── pyproject.toml              # 依赖管理与 CLI 入口注册（推荐 uv）
├── src/
│   └── storyboard_analyzer/
│       ├── __init__.py
│       ├── cli.py              # Typer CLI 入口：pack / render / prompt
│       ├── config.py           # 配置加载、硬件探测（auto/mlx/cpu/cuda）与日志规范
│       ├── schemas.py          # Pydantic 强类型数据契约（schema_version: 1.0.0）
│       ├── cache.py            # Content Hash 计算与中间产物断点缓存管理
│       ├── ingestor.py         # 本地校验、yt-dlp 在线下载（支持 Cookie 注入）
│       ├── preprocessor.py     # 切镜检测、边界转场检测、3x3 拼图、Whisper、音频压缩
│       ├── packer.py           # 组装 Prompt Pack 拖放目录与网页操作指引
│       ├── exporter.py         # JSON 校验、容错清洗与 Obsidian Markdown 模板渲染
│       └── prompts/
│           ├── base_system.md  # 通用分镜拆解 System Prompt（含 JSON 格式约束）
│           └── styles/         # 按 --style_focus 动态注入的风格偏重提示词
│               ├── explainer_doc.md
│               ├── travel_vlog.md
│               ├── talking_head.md
│               └── cinematic.md
└── tests/                      # 单元测试与 Schema 校验测试
```

---

## 4. 核心数据契约设计（`schemas.py`）

全流水线强制使用 **整型毫秒时间戳（`start_ms: int`, `end_ms: int`）**，并在 `01_system_prompt.md` 中将此 JSON Schema 自动注入，确保网页版 Gemini 输出结构高度规范。

```python
from typing import Literal
from pydantic import BaseModel, Field

class VideoMetadata(BaseModel):
    title: str
    source: str
    duration_ms: int
    total_shots: int
    avg_shot_duration_ms: int
    audiovisual_tone: str = Field(description="整体视听基调一句话总结")

class NarrativeAct(BaseModel):
    act_name: str = Field(description="如：开篇钩子 / 核心论证 / 结尾收束")
    start_ms: int
    end_ms: int
    summary: str

class PacingMetrics(BaseModel):
    hook_avg_shot_ms: int = Field(description="前 30 秒平均镜头时长（毫秒）")
    body_avg_shot_ms: int = Field(description="主体部分平均镜头时长（毫秒）")
    pacing_notes: str = Field(description="节奏呼吸感与张力变化分析")

class ShotItem(BaseModel):
    shot_id: int
    start_ms: int
    end_ms: int
    shot_size: Literal["ECU", "CU", "MCU", "MS", "MLS", "LS", "ELS", "GFX", "UNKNOWN"] = Field(
        description="景别：大特写/特写/中近景/中景/中全景/全景/远景/纯图形动效"
    )
    camera_movement: str = Field(description="运镜推测，如 Static / Dolly In / Pan / Zoom / Handheld")
    visual_description: str = Field(description="画面核心内容与构图描述")
    on_screen_text: str | None = Field(default=None, description="画面中出现的关键字幕、图表或地图标注")
    dialogue_and_audio: str = Field(description="对应台词及听觉特征（如 BGM 骤停、重音下潜、环境音）")
    transition_in: str = Field(default="Cut", description="入场转场类型，如 Cut / Dip to White / Fade In")
    editing_intent: str = Field(description="该镜头在此处的剪辑意图（如：制造悬念、信息具象化、情绪缓冲）")

class HeuristicEditingRule(BaseModel):
    rule_name: str
    trigger_condition: str
    action_description: str
    preset_params: dict | None = Field(
        default=None,
        description="面向 pyJianYingDraft 等下游的风格化启发式参数模板（非精确逆向测量值）"
    )

class StoryboardReport(BaseModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    style_focus: Literal["explainer_doc", "travel_vlog", "talking_head", "cinematic"]
    metadata: VideoMetadata
    narrative_structure: list[NarrativeAct]
    pacing_metrics: PacingMetrics
    shots: list[ShotItem]
    reusable_rules: list[HeuristicEditingRule]
```

---

## 5. 各核心模块详细设计

### 5.1 统一接入层（`ingestor.py`）
* **来源识别**：自动判断 `--source` 是本地文件路径还是在线 URL。
* **按体裁动态分辨率**：
  * `style_focus == "explainer_doc"` → `yt-dlp` 下载上限设为 `720p`（保障地图、图表、小字可读）。
  * 其他体裁 → 下载上限设为 `480p`（降低带宽与解码耗时）。
* **反爬与 Cookie 支持**：预留 `--cookies-from-browser chrome` 或 `--cookies /path/to/cookies.txt`，解决 B 站字幕登录态与 YouTube 风控。
* **字幕优先**：优先提取在线官方/自动字幕（`.srt`/`.vtt`），有字幕则跳过本地 Whisper。

### 5.2 哈希断点缓存层（`cache.py`）
* **缓存键**：本地文件取 `SHA256(头 1MB + 尾 1MB + 文件大小)`；在线 URL 取 `SHA256(标准化 URL + 分辨率)`。
* **缓存目录**：`./temp_workspace/{content_hash}/` 下分别持久化 `scenes.json`、`grids/`、`transcript.json`、`audio.mp3`。重跑同一视频时秒级跳过已完成步骤。

### 5.3 双模态降维预处理层（`preprocessor.py`）
1. **切镜与边界转场检测**：
   * 使用 `PySceneDetect` 的 `AdaptiveDetector` 获取切镜区间 `[(start_ms, end_ms), ...]`。
   * **边界亮度检测**：在切镜点前后 ±2 帧读取灰度均值，自动标记 `Dip to White`（均值 > 235）、`Fade from Black`（均值 < 15）或 `Cut`，弥补 0.3s 延迟抽帧的转场盲区。
2. **混合防重影抽帧与 3x3 拼图**：
   * 每个镜头在 `start_ms + 300ms` 抽第 1 帧；若镜头时长 `> 5000ms`，在 `50%` 处补抽 1 帧。
   * 使用 `Pillow` 将每 9 帧拼为 `1920×1080` 的 3x3 网格图（单格 `640×360`，JPEG 质量 85），每格左上角印上黑底白字水印：`#012 01:24.1`。
3. **听觉轨道处理**：
   * **逐字稿**：无字幕时按硬件自动路由：Apple Silicon 有 `mlx-whisper` 则走 Metal GPU，NVIDIA 走 `faster-whisper (cuda)`，否则走 `faster-whisper (cpu, int8)`；启动日志显式打印激活设备与回退原因。
   * **原生音频压缩**：`ffmpeg -i input.mp4 -vn -ac 1 -ar 16000 -b:a 32k audio.mp3`（10 分钟仅 ~2.4MB），供网页版 Gemini 直接听出 BGM 骤停、重音与音效。

### 5.4 网页版打包器（`packer.py`）
将预处理产物整理为可直接拖入 **Google AI Studio 网页版** 的标准文件夹 `./output/{video_name}_pack/`：
```text
{video_name}_pack/
├── grids/                    # 3x3 故事板拼图（直接全选拖入 AI Studio）
│   ├── grid_001.jpg
│   └── grid_002.jpg
├── audio.mp3                 # 压缩后的原生音频（一起拖入 AI Studio）
├── 01_system_prompt.md       # 复制粘贴到 AI Studio 顶部的 System Instructions
├── 02_user_prompt.md         # 包含带时间戳的逐字稿 + CV 转场提示（粘贴到输入框）
└── README_操作指引.txt        # 3 步极简操作说明
```
* **长视频分包支持**：若视频超过 20 分钟，自动按 10 分钟拆分为 `part_01/`、`part_02/` 子包，避免单次网页上下文过载。

### 5.5 容错校验与导出层（`exporter.py`）
由于用户是从网页端复制 JSON 回来，可能夹杂 Markdown 代码块标记（```` ```json ... ``` ````），`exporter.py` 需具备自动清洗能力：
1. **自动提取 JSON**：自动剥离首尾的 ```` ```json ```` / ```` ``` ```` 与多余说明文字。
2. **Pydantic 强校验**：执行 `StoryboardReport.model_validate_json()`，若字段缺失或格式异常，在终端给出清晰报错位置。
3. **质量体检**：自动计算时序覆盖率（`Timeline Coverage`），低于 95% 时打印提示。
4. **双产物输出**：同时写入 `{video_name}.md`（带 YAML Frontmatter 的 Obsidian 规范报告）与 `{video_name}.json`（标准 `1.0.0` 工程数据）。

---

## 6. CLI 命令规范（`cli.py`）

使用 `Typer` + `Rich` 提供 3 个极简子命令：

```bash
# 1. 本地/在线视频一键预处理，生成拖放包（给 Google AI Studio 网页版用）
storyboard pack --source "./demo.mp4" --style explainer_doc --output "./pack_out"
storyboard pack --source "https://www.bilibili.com/video/BVxxxx" --style travel_vlog

# 2. 仅导出标准 Prompt（适合公开 YouTube 短视频直接贴链接到 AI Studio 网页版时使用）
storyboard prompt --style explainer_doc

# 3. 将 AI Studio 网页版返回的 JSON 渲染为 Obsidian Markdown + 标准 JSON
storyboard render --input "./pack_out/raw_result.json" --output "./obsidian_vault/拆解库"
```

---

## 7. MVP 实施路线图（可立即开工）

| 阶段 | 目标 | 核心交付物 | 预计工作量 |
| :--- | :--- | :--- | :--- |
| **Step 1：本地视频最小闭环** | 跑通本地 MP4 → 拖放包 → 网页版推理 → Obsidian 报告 | `schemas.py` + `preprocessor.py` + `packer.py` + `exporter.py` + `cli.py (pack / render)` | 1–2 天 |
| **Step 2：在线视频与缓存** | 支持 B站/YouTube 下载、字幕优先与断点续传 | `ingestor.py` (`yt-dlp` + Cookie) + `cache.py` + `cli.py (prompt)` | 1 天 |
| **Step 3：长视频分包与润色** | 支持 20 分钟以上长视频自动分包与结果合并 | 分包打包逻辑 + 多段 JSON 自动合并去重 | 1 天 |
