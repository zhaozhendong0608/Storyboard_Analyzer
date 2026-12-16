# Storyboard Analyzer（AI 镜头语言与分镜拆解工具）

无需接入任何大模型 API Key，采用 **“本地自动化预处理 → Google AI Studio 网页版推理 → 本地结构化归档”** 的零门槛闭环，将本地视频或在线视频（B站 / YouTube）一键拆解为 Obsidian 分镜报告与标准 JSON。

## 快速安装

前置依赖：Python 3.10+、系统已安装 `ffmpeg`（macOS: `brew install ffmpeg`）。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 可选：如果需要本地无字幕转文字（Whisper）
# pip install -e ".[whisper]"
# Apple Silicon Mac 可选安装 Metal 加速：
# pip install -e ".[mlx]"
```

## 使用方式

### 方式一：使用一键脚本 `./run.sh`（最推荐）
无需手动激活虚拟环境，直接传视频路径或 URL 即可：
```bash
# 1. 预处理本地视频（默认 explainer_doc 风格）
./run.sh /你的/视频路径.mp4

# 2. 指定风格（例如 travel_vlog）
./run.sh /你的/视频路径.mp4 travel_vlog

# 3. 预处理在线视频（B站 / YouTube）
./run.sh "https://www.bilibili.com/video/BVxxxx" travel_vlog

# 4. 将 AI Studio 网页版返回的 JSON 渲染为 Obsidian 报告
./run.sh ./output/你的视频_pack/raw_result.json
```

### 内置 4 种风格（`--style` / `./run.sh` 第二个参数）

| 风格参数 | 适用类型 | AI 重点拆解维度 |
| :--- | :--- | :--- |
| **`explainer_doc`**（默认） | 知识解说 / 深度纪录片（如 Johnny Harris） | 信息密度、地图/图表屏幕文字、前 30 秒悬念钩子、重音与音效打点 |
| **`travel_vlog`** | 旅行 / 生活 Vlog | 景别呼吸感（远→中→特）、环境音与 BGM 情绪转折、卡点切镜与转场 |
| **`talking_head`** | 口播 / 访谈 / 知识 IP | 单镜最长耐受时长、跳切/推镜/B-roll 打破视觉疲劳、台词重音与花字 |
| **`cinematic`** | 电影感叙事短片 / 旅拍大片 | 构图与光影对比、运镜轨迹、留白呼吸感、声音桥（J-cut / L-cut） |

> 风格提示词模板位于 `src/storyboard_analyzer/prompts/styles/`，可随时按需微调或扩展。

### 方式二：直接使用 `storyboard` CLI 命令

### 1. 本地/在线视频一键打包（给 Google AI Studio 网页版用）
```bash
# 本地视频
storyboard pack --source "./demo.mp4" --style explainer_doc --output "./output"

# 在线视频（B站 / YouTube）
storyboard pack --source "https://www.bilibili.com/video/BVxxxx" --style travel_vlog
```
运行后会在 `./output/<视频名>_pack/` 生成：
- `grids/`：3x3 带时间戳故事板拼图
- `audio.mp3`：16kHz 压缩原生音频
- `01_system_prompt.md` 与 `02_user_prompt.md`：组装好的提示词与逐字稿
- `README_操作指引.txt`

### 2. 公开 YouTube 短视频极速模式
直接导出标准 System Prompt，去 `https://aistudio.google.com` 粘贴 YouTube 链接即可：
```bash
storyboard prompt --style explainer_doc --output "./system_prompt.md"
```

### 3. 将网页版返回的 JSON 渲染为 Obsidian 报告
把 Google AI Studio 生成的 JSON 保存为 `raw_result.json` 后运行：
```bash
storyboard render --input "./output/demo_pack/raw_result.json" --output "./output"
```
