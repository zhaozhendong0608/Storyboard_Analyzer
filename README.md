# FrameMind — Storyboard Analyzer（AI 镜头语言与分镜拆解工具）

面向自媒体创作者与剪辑师的**「视听语言逆向工程与方法论蒸馏」**工具：
1. **单视频拉片（零 API）**：本地自动预处理（切镜 + 3x3 带时间戳拼图 + 16kHz 压缩音频 + 字幕/Whisper）→ 拖入 **Google AI Studio 网页版** → 本地校验渲染为 **Obsidian Markdown 报告** 与 **标准 JSON**。
2. **博主方法论深度蒸馏（DeepSeek）**：勾选同一博主或多位博主的多份分镜报告，调用 **DeepSeek V3 / R1**（或任意 OpenAI 兼容模型）跨视频提炼《博主拍摄与剪辑圣经》与《个人专属拍摄剪辑 SOP》，一键导入 Obsidian。

---

## 快速启动

前置依赖：Python 3.10+（推荐 3.12）、系统已安装 `ffmpeg`（macOS: `brew install ffmpeg`）。

### 方式一：可视化 Web 工作台（最推荐）
```bash
./run_web.sh
```
首次运行会自动创建 `.venv` 并安装依赖，启动后访问：
* **主工作台**：`http://127.0.0.1:8000/`（支持深色 OLED / 浅色画廊双主题切换）
* **功能与帮助手册**：`http://127.0.0.1:8000/guide`

### 方式二：命令行一键脚本 `./run.sh`
```bash
# 1. 预处理本地视频（默认 explainer_doc 风格）
./run.sh /你的/视频路径.mp4

# 2. 指定风格（如 travel_vlog）
./run.sh /你的/视频路径.mp4 travel_vlog

# 3. 预处理在线视频（B站 / YouTube，记得加双引号）
./run.sh "https://www.youtube.com/watch?v=xxxx" explainer_doc

# 4. 将 AI Studio 网页版返回的 JSON 渲染为 Obsidian 报告
./run.sh ./output/你的视频_pack/raw_result.json
```

---

## 核心功能一览

* **五步可视化闭环**：`1. 导入素材` → `2. 协作打包` → `3. 分镜报告` → `4. 深度蒸馏` → `5. 脚本创作`。
* **本地 + 全网视频接入**：支持 MP4/MOV/MKV 及 YouTube/B站链接（`yt-dlp` 字幕 429 自动容错降级）；`explainer_doc` 自动拉取 720p，其余 480p。
* **三档切镜灵敏度 + 竖屏防拉伸拼图**：支持 `loose`（宽松防过切）/ `standard`（标准）/ `fine`（精细抓口播跳切）三档切镜灵敏度（CLI `--sensitivity` 与 Web 端可选）；9:16 竖屏与超宽屏视频自动等比缩放加黑边填充（Letterbox / Pillarbox），避免画面拉伸变形。
* **超多镜头保护 + 首/中/尾三帧采样**：自动合并短于 400ms 的碎片镜头（`--min-shot-ms`）；镜头数超 120 镜时自动拆分 `part_01/`、`part_02/`… 分段打包（`--max-shots-per-batch`）；2.5~5 秒镜头采首/尾 2 帧、超 5 秒镜头采首/中/尾 3 帧，提升运镜判断精度。
* **交互式量化数据看板**：报告页内置景别占比分布图（点击联动筛选分镜表）与镜头时长节奏曲线，支持弹窗放大、鼠标滚轮缩放、拖拽平移、纵轴自适应及**悬浮即时预览镜头截图**。
* **博主 / 合集标签与自动目录归档**：本地按 `output/<博主名>/<视频名>/` 独立归档（修改博主名自动搬移目录，兼容旧平铺文件）；Obsidian 按博主子目录干净导出；深度蒸馏页支持按博主/标签胶囊一键筛选与全选。
* **后台任务持久化与取消/重试**：任务状态持久化至 `temp_workspace/tasks.json`，支持运行中取消、失败或重启中断后一键重试。
* **断点缓存 + 一键清理缓存**：基于文件指纹缓存在 `temp_workspace/`，换风格秒出包；右上角「模型设置」支持实时查看缓存磁盘占用并一键清理临时文件（不影响 `output/` 成品）。
* **长视频断点续写与多次合并**：Pydantic 强契约 + 截断 JSON 自动修复；当时序覆盖率 `< 90%` 时自动生成续写 Prompt，一键复制回同一个 Google AI Studio 对话接力生成并支持多次合并（提示：AI Studio 右侧 `Thinking level` 设为 `Low` 可提速 5~10 倍）。
* **Obsidian 4 列图文对照分镜表**：预处理时同步保存单镜缩略图，导出 Obsidian 时自动归档至 `assets/<视频名>_shots/` 并在 4 列清爽表格中嵌入 `200px` 画面缩略图与双语景别（如 `特写 (CU)`），支持 macOS 原生弹窗选择仓库目录并持久化保存。
* **DeepSeek V3 / R1 流式蒸馏 + Obsidian 历史回显**：支持「单片复盘」、「博主风格圣经」、「跨博主融合 SOP」三种模式；实时估算 Token 并超限预警，流式完成后自动存档，右侧栏直接扫描本地与已配置 Obsidian 目录的历史蒸馏记录，点击一键回显。
* **脚本创作（AI 拍摄策划助手 + 风格迁移 + 自动多轮续写 + 双语景别 Excel 导出）**：右侧内置「AI 拍摄策划助手（Copilot）」，支持多角色系统提示词切换、`+ 新对话` 与历史会话切回、自动感知左侧博主《风格圣经》与表单状态，对话收敛后输出「拟回填方案预览卡」一键覆盖填入或仅追加新地点；自动联动已分析博主的分镜报告与《风格圣经》，支持地点白名单锁定与器材/天气约束，累计时长未达目标 90% 时后端自动多轮接力续写并合并镜号（含截断 JSON 自动抢救），支持一键导出双 Sheet 原生 Excel（`.xlsx`，含中文+英文双语景别如 `特写 (CU)`）分镜脚本与 Obsidian 手册。
* **统一设置中心（模型 API / Obsidian 与存储 / 提示词预设）**：支持在 `#settings` 集中管理大模型与 Pixabay API Key（脱敏返回与环境变量注入）、Obsidian 本地仓库路径与缓存清理，以及「AI 策划助手多角色预设」与「实拍手册导演级主提示词」的自定义保存与一键恢复出厂默认。
* **剧情工坊（导演/演员双视图 + PDF 演员本 + 全剧记忆归档 + AI 串联体检与审批修复）**：
  * **同源双视图与双独立导出**：一次生成同步产出「导演分镜表」与「演员走戏本（屏蔽摄影术语、支持按角色高亮台词）」，支持导演/演员双独立导出 Excel、直接下载/网页查看 A4 演员走戏本 PDF 及分别入 Obsidian。
  * **3 子工作台分区与高效版本管理**：主区拆分为「剧本与生成 / 分镜与演员本 / 全剧串联与体检」3 个独立子 Tab（导出栏吸顶固定、智能联动切换）；顶部常驻固定高度可滚轮滑动的分集版本栏，支持「全部 / 仅定稿 / 非定稿」三态实时计数筛选、一键快捷定稿（同集唯一定稿）、单条删除与全选批量删除，并自动维护 `memory_archive.json` 全剧记忆归档。
  * **全剧定稿串联、精简对话版与审批式 AI 修复**：支持按集数串联全剧定稿、一键切换与导出「精简对话版（纯 `角色：台词`）」；内置「AI 串联体检」（支持附带第三方/外部审稿评价交叉核验），标出不合格集数后须**编剧确认**才由 AI 执行定向修复，修复生成的 `AI修复` 新版本自动设为最新定稿。
* **API Key 脱敏与环境变量支持**：接口仅返回掩码密钥，支持通过 `FRAMEMIND_LLM_API_KEY`、`DEEPSEEK_API_KEY`、`OPENAI_API_KEY` 环境变量注入。

---

## 内置 4 种镜头语言风格（`--style`）

| 风格参数 | 适用类型 | AI 重点拆解维度 |
| :--- | :--- | :--- |
| **`explainer_doc`**（默认） | 知识解说 / 深度纪录片 | 信息密度、地图/图表屏幕文字、前 30 秒悬念钩子、重音与音效打点 |
| **`travel_vlog`** | 旅行 / 生活 Vlog | 景别呼吸感（远→中→特）、环境音与 BGM 情绪转折、卡点切镜与转场 |
| **`talking_head`** | 口播 / 访谈 / 知识 IP | 单镜最长耐受时长、跳切/推镜/B-roll 打破视觉疲劳、台词重音与花字 |
| **`cinematic`** | 电影感叙事短片 / 旅拍大片 | 构图与光影对比、运镜轨迹、留白呼吸感、声音桥（J-cut / L-cut） |

---

## 工程目录结构

```text
FrameMind/
├── run.sh / run_web.sh             # 命令行 / Web 工作台一键启动脚本
├── pyproject.toml                  # 依赖配置与 CLI 注册
├── src/storyboard_analyzer/
│   ├── cli.py                      # Typer CLI（pack / prompt / render / web）
│   ├── config.py                   # 硬件探测（Apple Silicon / CUDA / CPU）与默认配置
│   ├── schemas.py                  # Pydantic 1.0.0 毫秒级数据契约
│   ├── cache.py                    # Content Hash 断点缓存
│   ├── ingestor.py                 # 本地校验与 yt-dlp 在线拉取
│   ├── preprocessor.py             # 切镜、边界转场、3x3 拼图、压缩音频、Whisper
│   ├── packer.py                   # Google AI Studio 拖放包组装
│   ├── exporter.py                 # JSON 清洗、截断修复、双语景别与 Obsidian 导出
│   ├── prompts/                    # System Prompt 与 4 套风格模板
│   └── web/
│       ├── server.py               # FastAPI 后端（打包、渲染、Obsidian、DeepSeek 蒸馏）
│       └── static/
│           ├── index.html          # 极简双主题 Web 工作台
│           └── guide.html          # 项目功能与帮助手册（/guide）
└── tests/test_pipeline.py          # 单元测试
```
