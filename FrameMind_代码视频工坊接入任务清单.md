# FrameMind × BB-Video 代码视频工坊接入任务清单

> **核心目标**：在 FrameMind 现有闭环（拉片 → 蒸馏 → 脚本/剧情）之后，追加独立的 **「代码视频工坊（Code Video Studio）」** 模块，基于 `BubbleBrainBB/BB-Video` 引擎实现**脚本一键转代码视频、实时预览、自动质检、按时间片段 AI 局部微创修复、多画幅 MP4 渲染**。

---

## 一、新增模块与目录规划

为保证与现有代码完全解耦，所有新增能力集中在以下独立模块中：

```text
Storyboard_Analyzer/
├── engines/
│   └── bb-video/                           # [新增] 外部渲染引擎（独立挂载，不侵入业务源码）
├── output/_code_videos/                    # [新增] 代码视频项目工作区（含版本快照 snapshots/）
├── src/storyboard_analyzer/
│   ├── code_video/                         # [新增] 代码视频核心业务包
│   │   ├── __init__.py
│   │   ├── schemas.py                      # 数据契约（项目、片段、Lint、修复请求、版本快照）
│   │   ├── env_check.py                    # 本地运行环境探测（Node / Chrome / FFmpeg / edge-tts）
│   │   ├── store.py                        # 项目持久化、文件读写与版本快照/回滚管理
│   │   ├── runner.py                       # BB-Video CLI 封装（new / tts / check / stills / render）
│   │   ├── translator.py                   # 上游脚本（Script/Drama Studio）→ brief.md + script.json 转译
│   │   ├── patcher.py                      # 基于 // @shot 锚点的代码片段提取、替换与校验
│   │   └── ai_coder.py                     # AI 初始代码生成 & 按时间片段局部修复 Prompt 编排
│   └── web/
│       ├── routes/
│       │   └── code_video.py               # [新增] FastAPI 路由（/api/code-video/*）
│       ├── server.py                       # [微调] 挂载 code_video 路由与项目静态预览目录
│       └── static/
│           ├── index.html                  # [微调] 增加「6. 代码视频」Tab 入口
│           └── js/
│               └── code_video.js           # [新增] 前端工作台交互（播放器、片段修复、Lint、版本）
└── tests/
    └── test_code_video.py                  # [新增] 单元测试与核心流程冒烟测试
```

---

## 二、细化任务清单（7 个阶段 · 31 个原子小任务）

> 每个任务均拆解至**单一职责、可独立测试验证**的粒度，按顺序逐个推进。

### 阶段 1：引擎接入与运行环境自检（4 个小任务）
- [x] **T1.1 引入 BB-Video 引擎目录**
  - **内容**：将 `BubbleBrainBB/BB-Video` 仓库拉取至 `engines/bb-video/`（并在 `.gitignore` 中做好隔离或采用 submodule），确认 `skills/bb-video/core/scripts/render.mjs` 与 `explainer/scripts/tts.py` 可定位。
  - **验收**：本地目录存在，可列出内置风格列表。
- [x] **T1.2 编写环境探测模块 `code_video/env_check.py`**
  - **内容**：检测本机 `node`（版本 ≥ 18）、`ffmpeg`、本地 Chrome 路径、`edge-tts` 是否可用，返回结构化诊断结果与缺失安装提示。
  - **验收**：调用检查函数能准确返回各项工具的状态与路径。
- [x] **T1.3 全量风格动态扫描器（接入 Git 全部风格）**
  - **内容**：动态扫描 `engines/bb-video/skills/bb-video/styles/` 下的全部风格（当前约 50 种，涵盖科普手绘、资讯排版、动漫剧情、3D 微缩、艺术国风等），自动解析每个风格的 `id`、中文名、简介、适用场景与是否支持多角色；支持分类筛选与关键词搜索，上游新增风格无需改代码即可自动识别。
  - **验收**：返回全量结构化风格列表 JSON，前端可按分类/搜索浏览全部风格。
- [x] **T1.4 命令行最小渲染冒烟验证**
  - **内容**：手动在 `temp_workspace/` 下用 `new.mjs` 建一个 5 秒测试工程，跑通 `tts.py` → `render.mjs --check` → `render.mjs --draft`，确认本机环境零报错出片。
  - **验收**：成功产出 `out/video.mp4` 与 `timeline.json`。

---

### 阶段 2：数据契约、项目存储与版本回滚（4 个小任务）
- [x] **T2.1 定义代码视频数据模型 `code_video/schemas.py`**
  - **内容**：使用 Pydantic 定义 `CodeVideoProject`、`ScriptLineItem`、`ShotSegment`、`LintIssue`、`SegmentPatchRequest`、`ProjectSnapshot`、`RenderTaskConfig`。
  - **验收**：模型字段完整、校验规则清晰。
- [x] **T2.2 实现项目存储管理 `code_video/store.py`（基础 CRUD）**
  - **内容**：在 `output/_code_videos/<project_id>/` 下管理项目元信息 `project.json`、`brief.md`、`script.json`、`index.html`、`score.js`、`sound.js` 的创建、列表、读取与删除。
  - **验收**：单测验证新建、读取、更新、删除项目正常。
- [x] **T2.3 实现版本快照与一键回滚机制**
  - **内容**：在 `store.py` 中增加 `create_snapshot(note)` 与 `restore_snapshot(snapshot_id)`，每次 AI 生成或局部修复前自动备份 `script.json` + `index.html` + `score.js` + `sound.js` 到 `snapshots/v_xxx/`。
  - **验收**：修改文件后可 100% 精准回滚到任意历史版本。
- [x] **T2.4 实现静态文件安全预览映射**
  - **内容**：在 `server.py` 中提供只读文件访问端点 `/api/code-video/projects/{id}/files/{filepath:path}`，带路径穿越防护，供前端 `iframe` 直接加载 `index.html` 及 `lib/`、`audio/`、`review/` 图片。
  - **验收**：浏览器访问该 URL 可正常打开并播放自带的 `EV` 预览器。

---

### 阶段 3：本地执行器封装 `code_video/runner.py`（5 个小任务）
- [x] **T3.1 封装项目脚手架初始化 `init_bb_project()`**
  - **内容**：调用 `new.mjs` 按指定 `style` 和 `lang` 初始化工程目录及 `lib/` 运行时。
  - **验收**：调用后目标目录生成完整的 `lib/` 与起始模板。
- [x] **T3.2 封装配音与词级时间轴生成 `run_tts()`**
  - **内容**：调用 `tts.py` 生成 `audio/narration.m4a`、`timeline.json`、`timeline.js`，并解析返回每句台词的精确起止秒数 `start` / `end`。
  - **验收**：修改其中 1 句台词重跑时，其余句子命中缓存，秒级返回最新时间轴。
- [x] **T3.3 封装自动质检与错误解析 `run_check()`**
  - **内容**：调用 `render.mjs --check`，解析 stdout/stderr 中的 Error 与 Warning（提取时间点 `t`、行号、问题描述、级别），转为 `list[LintIssue]`。
  - **验收**：故意制造文字重叠时，能准确返回结构化错误列表。
- [x] **T3.4 封装局部截屏与连续帧抽查 `run_stills()` / `run_strip()`**
  - **内容**：封装 `--stills t1,t2` 与 `--strip start,end,count`，返回生成的 `review/*.png` 相对路径列表，用于前端预览及喂给 AI 视觉修复。
  - **验收**：指定 `start=5, end=10` 可在几秒内生成连续帧条带图。
- [x] **T3.5 封装异步渲染任务（草稿 / 局部片段 / 多画幅终版）**
  - **内容**：封装 `render.mjs`（支持 `--draft`、`--from/--to` 局部渲染、`--aspect 16:9|9:16|1:1`），接入 FrameMind 现有的后台任务队列（`temp_workspace/tasks.json`），支持进度查看、取消与重试。
  - **验收**：后台异步渲染不阻塞 Web 请求，完成后可下载 MP4 与封面。
- [x] **T3.6 封装基础图片/素材预处理 `run_assets()`**
  - **内容**：将用户上传的基础图片（PNG/JPG/WebP）存入项目 `assets/src/`，调用 `BB-Video` 的 `explainer/scripts/assets.mjs` 自动完成尺寸归一化并生成 `assets/manifest.js`，让 `renderFrame(t)` 可按纯函数确定性加载图片。
  - **验收**：上传本地图片后自动产出 `assets/manifest.js`，在 `index.html` 中可直接引用渲染。

---

### 阶段 4：上游脚本转译与 AI 初始代码生成（4 个小任务）
- [x] **T4.1 实现 `Script Studio` → 代码视频转译器 `translator.py`**
  - **内容**：将 `GeneratedScriptPlan`（实拍/解说分镜）与 `StyleFingerprint`（节奏/景别 DNA）自动转换为 `brief.md`（事实清单）+ `script.json`（旁白、章节、停顿）。
  - **验收**：现有脚本工坊产出物可一键转成合法的 `script.json`。
- [x] **T4.2 实现 `Drama Studio` → 多角色代码视频转译器**
  - **内容**：将 `DramaEpisode` 与 `DramaCharacterProfile` 转换为多音色 `script.json`（按 `speaker` 自动分配不同 `voice`/`pitch`/`rate`，静默动作转为 `silence` 块）。
  - **验收**：多角色对话剧本可直接跑通 `tts.py` 产出分角色配音。
- [x] **T4.3 制定“可局部修复”的代码锚点规范**
  - **内容**：约定 AI 生成 `index.html` 时，每个镜头/台词块必须包裹在标准注释锚点内：
    ```js
    // @shot:start id=<line_id>
    ...该镜头的绘制与动画代码...
    // @shot:end id=<line_id>
    ```
  - **验收**：形成清晰的 Prompt 规范文档并写入 `code_video/ai_coder.py`。
- [x] **T4.4 实现 AI 初始视频代码生成（含零 API 打包模式 & 基础图片编排）**
  - **内容**：拼接所选风格的 `STYLE.md` 核心规范 + `brief.md` + `timeline.json` + **已导入的基础图片清单（文件名、说明、绑定镜号）** + 锚点规范，支持：① 直接调用已配置的 LLM API 生成 `index.html`（自动基于基础图片做运镜、标注、高亮与转场）；② 一键导出 Prompt 供粘贴到 Google AI Studio 网页版后回填代码。
  - **验收**：给定脚本、基础图片与任意风格，可稳定产出带 `@shot` 锚点、正确引用基础图片且通过 `--check` 的 `index.html`。
- [x] **T4.5 实现独立文案直接导入与自动拆镜**
  - **内容**：在 `translator.py` 中新增纯文本 / Markdown 文案导入能力（支持直接粘贴或上传 `.txt` / `.md`），自动拆分为带章节与停顿节奏的 `script.json` 与 `brief.md`，无需依赖上游拉片或脚本工坊即可直接创作。
  - **验收**：粘贴一段 300 字文案后，可一键生成标准 `script.json` 并跑通 `tts.py`。
- [x] **T4.6 实现基础图片资产管理与“图-镜绑定”**
  - **内容**：在 `store.py` 中维护 `assets_meta.json`，支持批量上传基础图片、填写每张图的画面说明、以及将图片绑定到指定镜头（或设为全局素材由 AI 自动分配）。
  - **验收**：上传 3 张基础图片并绑定到对应镜头后，AI 生成代码时能准确在对应时间点展示并动效化处理这些图片。

---

### 阶段 5：核心亮点——按时间片段 AI 局部微创修复（5 个小任务）
- [x] **T5.1 实现代码片段解析与安全替换器 `code_video/patcher.py`**
  - **内容**：根据 `line_id` 或时间范围 `[start_sec, end_sec]`（自动反查覆盖的 `line_id`），精准提取对应的 `// @shot:start ... // @shot:end` 代码块；支持将 AI 返回的新代码块无损替换回原文件，并校验基础语法完整性。
  - **验收**：单测验证替换第 3 镜代码时，第 1、2、4 镜字节级完全不变。
- [x] **T5.2 实现片段级修改上下文打包器**
  - **内容**：自动收集该时间片段的 5 项上下文：① 该片段当前代码；② 前后各 1 镜的简要摘要（保持转场衔接）；③ 该片段的 `timeline.json` 词级时间；④ 自动调用 `run_stills()` 截取该片段的关键帧截图；⑤ 用户的自然语言修改指令（如“A 内容换成 B 内容”“改成对比卡片”）。
  - **验收**：给定时间区间和指令，能组装出精简、高信息密度的局部修复 Prompt。
- [x] **T5.3 支持“台词 + 画面”联动微调**
  - **内容**：当用户指令涉及修改台词内容（如“把案例 A 换成案例 B”）时，先更新 `script.json` 中对应句子的文本 → 自动增量重跑 `run_tts()` 更新 `timeline.json` → 再把新时间轴交给 AI 重写该片段画面代码。
  - **验收**：改完台词后，配音、字幕、画面动画时间点自动对齐，不错位。
- [x] **T5.4 实现“修复 → 自动 `--check` → 失败自愈”微循环**
  - **内容**：局部替换代码前自动打快照；替换后自动执行 `run_check()`，若该时间段内出现 Error（重叠/出画等），自动把报错信息喂给 AI 重试修复（最多 2 次），仍失败则提示用户并支持一键回滚。
  - **验收**：局部修复成功率显著提升，不会因单次 AI 失误弄坏整个视频。
- [x] **T5.5 实现片段快速试看渲染**
  - **内容**：修复完成后，支持一键仅渲染该片段（`--from start --to end --draft`），或直接返回最新时间点让前端 `iframe` 跳帧播放。
  - **验收**：修改后 5 秒内即可看到该片段的新效果。

---

### 阶段 6：API 路由与 Web「代码视频工坊」前端（4 个小任务）
- [x] **T6.1 实现 FastAPI 路由 `web/routes/code_video.py`**
  - **内容**：暴露环境检查、风格列表、项目 CRUD、上游导入、TTS 生成、AI 初始生成、**按片段 AI 修复**、Lint 检查、快照/回滚、异步渲染与下载等 REST 接口，并在 `server.py` 注册。
  - **验收**：所有接口可通过 `/docs` 正常调用并通过基础校验。
- [x] **T6.2 前端基础骨架、全量风格选择器与实时 `iframe` 播放器（`code_video.js`）**
  - **内容**：在 `index.html` 新增「6. 代码视频」Tab；左侧提供「导入文案 / 导入脚本 / 导入剧情」入口、**全量 50 种风格分类搜索选择器**、**基础图片拖拽上传与素材库（支持绑定到镜头）**以及台词时间轴列表；中间为 `iframe` 实时预览播放器（支持切换 `16:9` / `9:16` / `1:1` 与点击台词跳转 `seek(t)`）。
  - **验收**：在网页内可直接导入文案、上传基础图片、搜索切换全部风格并流畅预览。
- [x] **T6.3 前端「按时间片段 AI 修复」与「Lint 定位」交互面板**
  - **内容**：右侧面板提供：① 选中某句台词或输入起止秒数 → 输入修改指令 → 点击「AI 局部修复」；② Lint 问题列表（点击直接跳到报错帧）；③ 历史版本快照列表与「一键回滚」按钮。
  - **验收**：在网页上完成一次“选中片段 → 输入指令 → 局部修复 → 预览 → 回滚”完整交互。
- [x] **T6.4 上游入口联动（Script Studio & Drama Studio 一键发送）**
  - **内容**：在「脚本创作」和「剧情工坊」的导出栏中，各增加一个「发送到代码视频工坊」按钮，点击后自动调用转译器创建项目并跳转至新 Tab。
  - **验收**：从现有脚本/剧情页面可无缝衔接进入代码视频创作。

---

### 阶段 7：测试与文档收口（2 个小任务）
- [x] **T7.1 编写核心单元测试 `tests/test_code_video.py`**
  - **内容**：覆盖 `env_check`、`store`（含快照回滚）、`translator`、`patcher`（锚点提取与安全替换）、`runner` 参数拼装等核心逻辑。
  - **验收**：`pytest tests/test_code_video.py` 全部通过。
- [x] **T7.2 端到端验收与更新 `README.md`**
  - **内容**：完整跑通一条真实脚本从导入 → 生成代码 → 局部修复 1 个片段 → 渲染 16:9 & 9:16 MP4 的全流程，并在 `README.md` 补充代码视频工坊使用说明。
  - **验收**：产出的视频画音同步、无 Lint Error，文档与代码一致。

---

## 三、建议执行节奏

1. **里程碑 1（阶段 1 + 阶段 2 + 阶段 3）**：先把底层引擎、存储、快照、TTS、Lint、渲染器全部跑通。
2. **里程碑 2（阶段 4 + 阶段 5）**：打通脚本转译、AI 生成带锚点代码、以及**按时间片段局部微创修复**核心引擎。
3. **里程碑 3（阶段 6 + 阶段 7）**：上线 Web「代码视频工坊」界面并完成端到端测试。
