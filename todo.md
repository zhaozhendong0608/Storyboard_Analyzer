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

---

## Step 1（导入素材）视觉与交互细节优化

- [x] **本地文件与链接输入的互斥防呆及清除功能**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：选中本地视频后在拖拽区展示高亮选中态、文件名与文件大小，并提供一键「移除文件」按钮；在链接框输入内容时自动清除已选本地文件（反之亦然），彻底消除静默互斥。
- [x] **链接输入框支持 `Enter` 回车直达预处理**
  - **涉及文件**：`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：在 `#sourceInput` 粘贴视频链接或路径后按 `Enter` 键直接触发 `startPack()`，减少鼠标来回移动。
- [x] **高级选项折叠摘要实时联动 + 控件圆角统一**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：`<details class="advanced-options">` 的 `<summary>` 实时反映当前已修改的切镜灵敏度、归属博主、标签或跳过 Whisper 状态；统一内部 `<select>` 圆角（`6px`）与全局表单风格一致。
- [x] **进度条微动效与键盘无障碍增强**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：加厚进度条至 `4px` 并为运行中的进度条增加流动光效（shimmer），缓解耗时等待焦虑；为 `.dropzone` 补充 `role="button"`、`tabindex="0"` 及键盘回车/空格触发选择文件。

---

## Step 2（协作打包）视觉与交互细节优化

- [x] **复制 Prompt 按钮「已打卡」状态留存**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：点击复制 System Prompt、User Prompt 或分段 Part Prompt 后，按钮保留 `✓` 绿色已复制态（加载新素材包时自动重置），解决在 FrameMind 与 AI Studio 间切换窗口容易忘记进度的痛点。
- [x] **Lightbox 大图预览升级为连续翻页画廊**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：支持左右按钮及键盘 `← / →` 连续翻看拼图、支持 `Esc` 关闭，并在底部显示 `Grid 02 / 08` 页码。
- [x] **补齐空态引导卡片、按钮禁用态与单一主 CTA 层次**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：未加载素材包时在左侧展示引导卡片（直达「导入新视频」或「历史记录」），右侧无效操作按钮置灰禁用；弱化右上角「前往粘贴 JSON 结果」为次级按钮（或有包后再突出），消除同屏双主 CTA 冲突；长路径改为可点击复制的紧凑显示。
- [x] **拼图卡片 Hover 质感与右侧操作步骤编号优化**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：为 `.grid-frame` 增加悬停边框高亮与轻量缩放过渡；右侧操作按钮按真实动线加上清晰步骤编号（`① 打开访达 → ② 复制 System Prompt → ③ 复制 User Prompt → ④ 打开 AI Studio`）。

---

## Step 3（分镜报告）视觉与交互细节优化

- [x] **报告加载/生成后自动折叠 JSON 输入面板**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：报告渲染成功后自动将 `.render-input-panel` 折叠为一行轻量状态条（点击可随时展开重新粘贴/修改），消除首屏大输入框遮挡与双主 CTA 视觉冲突。
- [x] **逐场分镜表增加关键词搜索与实时筛选计数**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：在景别筛选旁新增关键词搜索框（匹配画面描述、台词听觉、转场、剪辑意图及镜号），并实时显示「显示 X / Y 镜」计数。
- [x] **长分镜表表头吸顶（Sticky Header）**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：为 `.shot-table thead th` 增加吸顶定位与背景底色，翻看上百镜分镜表时列标题始终可见。
- [x] **JSON 粘贴区增加「清空」按钮与 `Cmd/Ctrl + Enter` 快捷键提交**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`
  - **目标**：在 JSON 输入区右上角增加一键清空按钮，并支持在 `#jsonInput` 内按 `Cmd/Ctrl + Enter` 直接触发「校验并生成报告」。

---

## Step 4（深度蒸馏）视觉与交互细节优化

- [x] **已选报告数实时徽标 + 清空全部防误混 + 选中行高亮**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/distill.js`
  - **目标**：在报告列表标题旁实时展示 `已选 X 份` 徽标；「清空全部」按钮清空全局已选集合避免跨博主误混；为已勾选的报告行增加边框与微暖金底色高亮。
- [x] **蒸馏启动与历史记录回显时自动平滑滚动到结果区**
  - **涉及文件**：`src/storyboard_analyzer/web/static/js/distill.js`
  - **目标**：点击「开始深度蒸馏」或从右侧「历史蒸馏记录」回显某条笔记时，自动 `scrollIntoView` 定位到 `#distillResultBox`，消除“点击无反应”的错觉。
- [x] **报告列表关键词搜索 + 补充要求框 `Enter` 直达蒸馏**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/distill.js`
  - **目标**：在报告列表上方增加轻量搜索框快速过滤标题/博主/标签；在 `#customInstructionInput` 按 `Enter` 键直接触发 `runDistill()`。
- [x] **文案与响应式栅格一致性清理**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：将遗留的「模型设置」文案统一更新为「设置」；将内联 `1fr 2fr` 双列栅格替换为全局 `.form-grid-1-2` 实现窄屏自适应。
- [x] **移除 Step 4 右侧冗余「配置大模型」按钮，改为按需拦截引导**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`、`src/storyboard_analyzer/web/static/js/distill.js`
  - **目标**：移除 Step 4 侧边栏重复的模型配置按钮；复用 `ensureObsidianConfigured()` 模式新增 `ensureLlmConfigured()`，点击「开始深度蒸馏」时若未配置大模型 API Key，弹窗提示并一键直达「系统设置 → 大模型与额度」。

---

## Step 5（脚本创作）视觉与交互细节优化

- [x] **移除右侧冗余「配置大模型」按钮并接入 `ensureLlmConfigured()` 拦截引导**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/script_studio.js`
  - **目标**：移除 Step 5 侧边栏重复的模型配置按钮；点击「一键生成实拍手册」时若未配置大模型 API Key，弹窗提示并直达「系统设置 → 大模型与额度」。
- [x] **可选拍摄约束（天气/禁止项/口播）折叠收纳 + 摘要实时联动**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/script_studio.js`
  - **目标**：将天气预报、明确禁止项、是否真人出镜口播等可选约束收纳进 `<details class="advanced-options">`，压缩主表单纵向高度并实时更新折叠摘要。
- [x] **流式生成启动时自动平滑滚动到结果区**
  - **涉及文件**：`src/storyboard_analyzer/web/static/js/script_studio.js`
  - **目标**：点击「一键生成实拍手册」后自动展开并平滑滚动至 `#ssResultBox`，第一时间展示流式生成状态。
- [x] **顶部历史实拍脚本栏增加最大高度滚动限制**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：为 `#ssHistoryList` 增加 `max-height: 112px; overflow-y: auto;`，避免历史脚本增多后把主表单挤出首屏。
- [x] **右侧栏升级为「AI 拍摄策划助手（Copilot）」对话面板（含新对话与会话管理）**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/script_studio.js`
  - **目标**：复用 Step 5 右侧 `<aside class="rail">` 空置区域，新增固定高度的对话交互面板（含消息区、输入框、快捷灵感胶囊如「周末城市 Vlog / 探店美食 / 单人户外」），原「实拍防翻车机制」折叠收纳为顶部轻提示；顶部常驻「角色预设下拉切换」「管理预设」「`+ 新对话`」与轻量历史会话切回，单次对话过长（如超 10 轮）时给出防遗忘/防上下文污染的温和提醒；未配置大模型 API Key 时复用 `ensureLlmConfigured()` 优雅引导，不阻塞左侧手动填表与零 API 协作流程。
- [x] **双层系统提示词模板与统一预设管理（业务角色层 + 协议输出层解耦）**
  - **涉及文件**：`src/storyboard_analyzer/web/server.py`、`src/storyboard_analyzer/prompts/`、`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/script_studio.js`
  - **目标**：内置 3~4 套高频采编角色预设（如「旅行 Vlog 采编」「探店/美食编导」「知识口播策划」「自由灵感助手」），并提供弹窗支持用户新增/编辑/删除自定义系统提示词并持久化保存；后端将**业务角色层**（用户可编辑）与**协议输出层**（系统内置锁死、强制 JSON 草案格式）严格解耦，确保用户自定义提示词时不会破坏结构化回填能力。
- [x] **新增脚本策划对话流式接口与工作区上下文感知（Context Awareness）**
  - **涉及文件**：`src/storyboard_analyzer/web/server.py`、`src/storyboard_analyzer/prompts/`
  - **目标**：新增流式对话接口（如 `POST /api/script/assistant/chat`），复用现有 LLM 配置；支持可选自动注入左侧已选博主的《风格圣经》摘要与当前表单已填内容作为只读上下文，让助手结合目标博主审美与已有地点给出 1~2 轮精准采编建议，并在方案成型时于回复末尾输出可解析的结构化 JSON 草案块。
- [x] **结构化「拟回填方案预览卡」与一键回填左侧表单（覆盖 / 追加）**
  - **涉及文件**：`src/storyboard_analyzer/web/static/js/script_studio.js`、`src/storyboard_analyzer/web/static/index.html`
  - **目标**：前端解析助手输出的结构化 JSON 草案后，在对话气泡下方渲染简洁的「拍摄方案预览卡」，提供「覆盖填入表单」与「仅追加新地点」按钮（绝不静默覆盖用户手填内容）；点击后自动填充主题、目标时长、地点白名单（调用 `addScriptLocationRow()`）、人数/器材及折叠区可选约束，并对更新字段做轻微高亮提示，用户微调后即可直接生成实拍手册。
- [x] **系统提示词预设统一收口至「设置 → 提示词预设」并接入实拍手册主提示词**
  - **涉及文件**：`src/storyboard_analyzer/script_studio.py`、`src/storyboard_analyzer/web/routes/script_studio.py`、`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`、`src/storyboard_analyzer/web/static/js/script_studio.js`
  - **目标**：在 `#settings` 新增第 3 分区「提示词预设」，集中管理「AI 策划助手多角色预设」与「实拍手册导演级主提示词（`script_studio.md`）」（均支持自定义持久化与一键恢复出厂默认）；精简 Step 5 冗余弹窗，将右侧历史会话与角色预设下拉框升级为双主题自定义下拉菜单组件。

---

## Step 6（剧情工坊）视觉与交互细节优化

- [x] **修复 Pane 2 吸顶导出栏被 60px 顶栏遮挡的问题**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：将导演/演员双视图吸顶栏的 `top: 8px` 调整为 `top: 68px`，避免滚动长分镜表时上半截切换按钮被顶栏盖住。
- [x] **剧情工坊 4 个 AI 入口统一接入 `ensureLlmConfigured()` 按需拦截**
  - **涉及文件**：`src/storyboard_analyzer/web/static/js/drama_studio.js`
  - **目标**：在「一键生成导演分镜」「AI 写续集」「AI 串联体检」「AI 修复此集」前复用 `ensureLlmConfigured()`，未配置大模型 API Key 时弹窗提示并一键直达「系统设置 → 大模型与额度」。
- [x] **分集版本栏改为弹性最大高度（`min-height: 72px; max-height: 196px`）**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：新项目或少集项目不再出现近 200px 空白，多集时仍保持滚轮滑动。
- [x] **修正 Pane 2 空态提示文案方位**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`
  - **目标**：将“右侧点击任意已保存的分集”修正为“上方「本项目分集与版本记录」中点击任意分集”。

---

## Step 6（剧情工坊）AI 编剧助手与剧集大纲升级

- [x] **1. 项目级「剧集圣经 / 人物关系 / 分集大纲」数据结构与后端持久化**
  - **涉及文件**：`src/storyboard_analyzer/drama_studio.py`、`src/storyboard_analyzer/web/routes/drama_studio.py`
  - **目标**：在剧情项目元数据中扩展结构化字段——**剧集圣经**（题材风格、时代与环境背景、核心冲突与创作禁区）、**出镜人物表**（姓名、主角/配角定位、性格与深层缺陷、说话风格、阵营立场、人物关系网）以及**全剧分集大纲列表**（集号、标题、单集目标时长、核心剧情、出场人物、结尾悬念钩子），兼容旧项目平滑读取并提供更新接口。
- [x] **2. 双层编剧系统提示词与多角色预设（业务编剧层 + 协议输出层解耦）**
  - **涉及文件**：`src/storyboard_analyzer/drama_studio.py`、`src/storyboard_analyzer/web/routes/drama_studio.py`
  - **目标**：内置 4 套剧情编剧人格预设（如「总编剧·反向深挖大纲」「人物与关系架构师」「爽点与反转策划」「台词医生」），默认强化**反向深度追问机制**（主动围绕人物动机、关系立场、环境约束、戏剧冲突与节奏漏洞多维追问）；后端将业务角色层与协议输出层严格解耦，方案收敛时在回复末尾输出标准结构化 JSON 草案。
- [x] **3. 新增剧情工坊 AI 编剧流式对话接口与上下文感知（Context Awareness）**
  - **涉及文件**：`src/storyboard_analyzer/web/routes/drama_studio.py`、`src/storyboard_analyzer/drama_studio.py`
  - **目标**：新增流式接口 `POST /api/drama/assistant/chat`，自动注入当前剧情项目的世界观设定、出镜人物、已有分集大纲及 `memory_archive.json` 全剧记忆摘要作为只读上下文，支持多轮共创大纲、单集扩写与设定补全。
- [x] **4. Step 6 页面接入「AI 编剧助手（Copilot）」对话面板与会话管理**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/drama_studio.js`
  - **目标**：参考 Step 5「AI 拍摄策划助手」双主题视觉与交互范式，在 Step 6 接入固定高度的 AI 编剧对话面板（支持编剧角色下拉切换、`+ 新对话`、本地历史会话切回、快捷灵感胶囊及「反向追问我」快捷按钮）；未配置大模型 API Key 时复用 `ensureLlmConfigured()` 引导。
- [x] **5. 「剧集大纲与人物预览卡」一键回填 + 每集时长设置与智能拆分分镜联动**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/drama_studio.js`、`src/storyboard_analyzer/drama_studio.py`
  - **目标**：解析 AI 编剧输出的结构化 JSON 草案并渲染「拟回填预览卡」，支持「覆盖填入」或「增量追加」到项目设定与分集大纲；在 Pane 1 提供可视化的出镜人物卡片与分集大纲列表（每集可独立设定目标时长），点击任意分集「一键带入拆解分镜」即可自动填充集号、目标时长、出场人物与剧情梗概，并在生成分镜时将人物性格/立场/关系与环境约束注入导演 Prompt。
- [x] **6. 统一设置中心（编剧角色预设管理）与帮助手册同步收口**
  - **涉及文件**：`src/storyboard_analyzer/web/static/index.html`、`src/storyboard_analyzer/web/static/js/app.js`、`src/storyboard_analyzer/web/static/guide.html`、`README.md`
  - **目标**：在「设置 → 提示词预设」中新增「AI 编剧助手角色」管理分区（支持自定义持久化与一键恢复出厂默认），并同步更新帮助手册与 `README.md`。
