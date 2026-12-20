# FrameMind 待办清单（按难易度与性价比排序）

> 排序原则：**实现简单、立竿见影的项优先级更高**，逐步过渡到高复杂度架构与生态功能。

---

## P0 — 快速见效（低复杂度，改动集中）

- [x] **竖屏视频拼图防拉伸（保持宽高比）**
  - **涉及文件**：`src/storyboard_analyzer/preprocessor.py`
  - **目标**：`build_storyboard_grids` 缩放单帧时改用等比缩放 + 黑边填充（Letterbox / Pillarbox），解决抖音 / Reels / Shorts 等 9:16 竖屏视频被强行压扁成 16:9 的问题。
- [x] **API Key 脱敏返回与环境变量支持**
  - **涉及文件**：`src/storyboard_analyzer/web/server.py`
  - **目标**：`GET /api/settings` 返回掩码格式（如 `sk-****1234`），避免明文暴露给前端；同时支持通过环境变量读取默认 API Key。
- [x] **暴露切镜检测敏感度参数**
  - **涉及文件**：`src/storyboard_analyzer/preprocessor.py`、`cli.py`、`web/server.py`、`web/static/index.html`
  - **目标**：为 `AdaptiveDetector` 暴露可调阈值（如宽松 / 标准 / 精细三档预设），应对暗场电影感、口播微跳切或快剪 Vlog。
- [x] **缓存与上传目录一键清理**
  - **涉及文件**：`src/storyboard_analyzer/web/server.py`、`web/static/index.html`
  - **目标**：在 Web 端展示 `temp_workspace/` 磁盘占用并提供一键清理入口，防止上传文件与下载缓存持续堆积。
- [x] **补充核心边界单元测试**
  - **涉及文件**：`tests/test_pipeline.py`
  - **目标**：补充 `_repair_truncated_json` 各类截断场景、无音轨视频降级、字幕 429 容错以及 FastAPI 核心接口的回归测试。

---

## P1 — 高性价比体验升级（中等复杂度）

- [x] **DeepSeek 蒸馏接口改造为 SSE 流式输出**
  - **涉及文件**：`src/storyboard_analyzer/web/server.py`、`web/static/index.html`
  - **目标**：将 `/api/analyze/distill` 从同步阻塞（180s 超时）改为流式输出，并在提交前估算多份报告的总字符 / Token 量，超出阈值时提前提示。
- [x] **长视频截断 JSON 断点续写与合并**
  - **涉及文件**：`src/storyboard_analyzer/exporter.py`、`web/server.py`、`web/static/index.html`
  - **目标**：当检测到 `timeline_coverage() < 0.9` 时，自动生成「从最后一个已完成 `shot_id` 继续拆解」的续写 Prompt，并支持将多段 JSON 合并为一份完整报告。
- [x] **Obsidian 报告嵌入镜头缩略图**
  - **涉及文件**：`src/storyboard_analyzer/preprocessor.py`、`exporter.py`、`web/server.py`
  - **目标**：支持按镜头导出单帧缩略图至 Obsidian 附件目录，在 Markdown 分镜表中嵌入 `![[shot_001.jpg|160]]`，实现图文对照拉片。
- [x] **超多镜头保护（短镜合并 / 自动分段打包）**
  - **涉及文件**：`src/storyboard_analyzer/preprocessor.py`、`packer.py`
  - **目标**：增加最短镜头时长合并阈值；当镜头数超过上限（如 150+）时支持自动分批打包，避免拼图过多导致 AI Studio 质量下降。
- [x] **中长镜头首/中/尾三帧采样**
  - **涉及文件**：`src/storyboard_analyzer/preprocessor.py`
  - **目标**：对较长镜头补充首/中/尾采样帧，提升模型对 `Dolly In / Pan / Handheld` 等运镜类型的判断准确度。
- [x] **Web 端量化数据可视化看板**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：基于 `StoryboardReport` 的毫秒级数据，在报告页渲染景别占比分布图与镜头时长节奏折线图。

---

## P2 — 批量化与工程完善（较高复杂度）

- [x] **风格迁移 + 约束式脚本生成（Script Studio）**
  - **涉及文件**：`src/storyboard_analyzer/schemas.py`、`src/storyboard_analyzer/prompts/`、`src/storyboard_analyzer/web/server.py`、`src/storyboard_analyzer/web/static/index.html`
  - **目标**：支持指定已蒸馏的《博主圣经》与量化节奏指纹作为风格底座，结合用户输入的**现实硬约束**（行程/地点白名单严禁虚构越界、目标成片时长反推总镜头数与段落时长预算、拍摄器材/人数/时段限制），生成严格合规的**逐镜分镜脚本**与**按地点分组的现场拍摄清单（Shot List）**，并通过 Pydantic 契约校验时长误差与地点白名单合规性。
- [ ] **可选的多模态 API 一键自动拆解模式**
  - **涉及文件**：`src/storyboard_analyzer/web/server.py`、`web/static/index.html`、新增模型调用模块
  - **目标**：在保留零 API 手动模式的同时，支持配置 Gemini API（或 OpenAI 兼容多模态接口）直接完成单视频与批量拉片，降低多视频蒸馏的前置人工成本。
- [x] **报告「博主 / 合集」标签管理**
  - **涉及文件**：`src/storyboard_analyzer/schemas.py`、`web/server.py`、`web/static/index.html`
  - **目标**：为分镜报告增加博主名与自定义标签筛选，方便按博主一键勾选进行方法论蒸馏。
- [x] **后台任务状态持久化与取消机制**
  - **涉及文件**：`src/storyboard_analyzer/web/server.py`
  - **目标**：替代纯内存 `_TASKS` 字典，支持任务取消、异常重试以及服务重启后的历史任务恢复。
- [ ] **跨平台本地目录选择兼容**
  - **涉及文件**：`src/storyboard_analyzer/web/server.py`
  - **目标**：为 Windows / Linux 提供目录浏览或文件树选择接口，补齐当前仅 macOS 可用 `osascript` 弹窗的限制。

---

## P3 — 生态延伸（高复杂度）

- [ ] **下游剪辑软件工程导出桥接**
  - **涉及文件**：新增 `src/storyboard_analyzer/bridges/`
  - **目标**：利用 `HeuristicEditingRule.preset_params` 导出 DaVinci / Premiere 标记点（EDL / FCPXML）或 `pyJianYingDraft` 剪映草稿模板。
- [ ] **轻量光流（Optical Flow）与进阶转场检测**
  - **涉及文件**：`src/storyboard_analyzer/preprocessor.py`
  - **目标**：引入光流运动强度辅助运镜判断，并扩展叠化（Dissolve）等转场识别能力。


---

## UI/UX 体检与易用性优化（Web 工作台）

- [x] **【严重 Bug】清理重复的 `id="view-6"`（剧情工坊）DOM 区块**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：删除第 1208–1496 行与第 1748–2036 行两份旧版重复的 `view-6` 节点，仅保留最后一份包含 3 子 Tab 分区、顶部固定分集栏、三态筛选与批量删除的完整版，消除 DOM ID 冲突。
- [x] **顶部导航栏防折行与窄屏适配**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：为 `.step-btn`、`.ghost-btn` 增加 `white-space: nowrap`，优化 `.steps-nav` 与 `.topbar-actions` 间距及中等宽度（1200px–1440px）响应规则，避免按钮换行撑破 60px 顶栏。
- [x] **统一 Step 5 / Step 6 副标题样式（`.page-sub` → `.page-desc`）**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：修复 Step 5（脚本创作）与 Step 6（剧情工坊）使用未定义的 `.page-sub` 导致副标题缺少灰色弱化与底部留白的问题，统一改为 `.page-desc`。
- [x] **补齐 `.card` 卡片容器外边框与层次样式（脚本创作 / 剧情工坊分区）**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：补齐缺失的 `.card` 样式定义（背景 `--surface`、外边框 `1px solid var(--border)`、圆角 `10px` 及嵌套层级底色），解决脚本创作与剧情工坊各功能区块整铺无边界的问题。
- [x] **URL Hash 状态持久化（刷新保持当前工作台 Tab）**
  - **涉及文件**：`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：`switchStep` 切换步骤时同步更新 `location.hash`（如 `#step-6`），页面加载或刷新时自动恢复到对应工作台，避免每次刷新都跳回「1. 导入素材」。
- [x] **顶部导航栏「分析流 vs 创作工坊」视觉分组**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：在顶部导航中用细竖线分隔「1–4 拆解与蒸馏」和「脚本创作 / 剧情工坊」，弱化后两者的线性编号依赖，让独立创作入口更直观。
- [x] **常用多列内联栅格抽离与窄屏单列降级**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：将脚本创作与剧情工坊中硬编码的内联 `grid-template-columns` 抽离为语义化样式类，在 `max-width: 960px` 下自动降级为单列布局，提升左右分屏使用体验。
- [x] **替换 6 处浏览器原生 `alert()` / `confirm()` 弹窗**
  - **涉及文件**：`src/storyboard_analyzer/web/static/js/`、`src/storyboard_analyzer/web/static/index.html`
  - **目标**：用统一的深/浅双主题 Toast 与自定义确认弹窗替代原生阻塞弹窗，保持视觉一致性和流畅体验。


---

## 统一设置中心（模型 + Obsidian + 存储）

- [x] **顶栏入口升级为「设置」并改造设置弹窗为双 Tab 分区**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：将右上角「模型设置」及各处文案统一升级为「设置」；设置弹窗内部拆分为「大模型与额度」与「Obsidian 与存储」两个 Tab，支持 `openSettingsModal('llm' | 'storage')` 定向打开对应分区。
- [x] **Obsidian 本地仓库路径迁入设置中心，精简 Step 3 页面**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：在「设置 → Obsidian 与存储」中统一管理 Obsidian 知识库路径（输入、原生弹窗选择目录、保存持久化）与 `temp_workspace/` 缓存清理；将 Step 3 原先的大路径输入框精简为轻状态提示（显示当前绑定目录名，点击直达设置）。
- [x] **全站「导入 Obsidian」未配置路径时自动引导直达设置**
  - **涉及文件**：`src/storyboard_analyzer/web/static/js/app.js`、`distill.js`、`script_studio.js`、`drama_studio.js`
  - **目标**：在 Step 3（分镜报告）、Step 4（深度蒸馏）、Step 5（脚本创作）、Step 6（剧情工坊导演/演员本）点击「入 Obsidian」时，若尚未配置 Obsidian 路径，自动提示并直接打开「设置 → Obsidian 与存储」Tab，选完保存即可导出。
- [x] **同步更新帮助手册（`guide.html`）中的设置中心说明**
  - **涉及文件**：`src/storyboard_analyzer/web/static/guide.html`
  - **目标**：更新帮助手册中关于「模型设置」和「Obsidian 路径配置」的指引文案，与新版统一「设置」中心保持一致。
