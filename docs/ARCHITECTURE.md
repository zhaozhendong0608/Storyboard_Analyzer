# FrameMind 开发规约与模块架构树

> 本文档为 FrameMind（Storyboard Analyzer）小团队协作与渐进式重构的唯一架构基准。  
> 所有新增功能与局部重构均须遵守本文档定义的**目录边界、依赖方向与开发规约**。

---

## 一、分层原则与依赖方向（红线）

```text
  [接口层] web/routes/* , cli.py
        │  （只负责参数校验、鉴权、调用业务层、返回 HTTP/SSE）
        ▼
  [业务域] domains / 独立功能模块（analysis / script_studio / drama_studio / code_video / cocreate / ops）
        │  （独立模块之间禁止直接互相 import 内部实现，跨模块交互仅通过公开接口或数据契约）
        ▼
  [公共底座] core/* , prompts/* , stores/* , schemas.py
        │  （高复用、高可靠、零反向依赖；严禁 import web/* 或具体业务模块）
        ▼
  [外部引擎/基础设施] engines/bb-video , ffmpeg , SQLite , 本地文件系统
```

### 4 条架构红线
1. **禁止反向依赖**：`core/`、`prompts/`、`stores/` **严禁** `import` `web/server.py` 或任何 `web/routes/*`。
2. **路由层必须瘦身**：`web/routes/*` 只负责 HTTP/SSE 协议转换、鉴权与异常映射，**禁止**在路由函数里直接拼装底层 LLM HTTP 请求或写长段业务编排。
3. **独立模块高内聚、低耦合**：`code_video`、`drama_studio`、`script_studio`、`analysis` 等独立模块彼此隔离；跨模块联动（例如“剧情工坊一键发送到代码视频”）仅通过标准数据结构（Pydantic Schema / JSON 契约）传递。
4. **配置与提示词收口**：所有环境变量、`.framemind_settings.json` 读取必须走 `core/settings.py`；新增提示词模板必须归档至 `prompts/` 并通过 `prompts/registry.py` 加载（支持用户自定义覆盖）。

---

## 二、开发组织架构树（公共模块 vs 独立模块）

> 图例：`[公共]` = 全站复用的底层底座；`[独立]` = 自成闭环的业务域模块；`[过渡]` = 历史遗留大文件，按排期逐步拆解。

```text
src/storyboard_analyzer/
├── [公共] core/                        # ★ 全站公共基础设施底座（零反向依赖）
│   ├── __init__.py
│   ├── settings.py                     # 统一环境变量 + .framemind_settings.json 读写与脱敏
│   ├── sse.py                          # 统一 SSE 事件格式化、响应头与异常兜底
│   ├── llm_client.py                   # 统一 OpenAI/DeepSeek 兼容模型同步/流式调用、超时重试
│   └── tasks.py                        # [规划] 统一有界线程池与后台任务状态持久化
│
├── [公共] prompts/                     # ★ 全站提示词模板与注册中心
│   ├── registry.py                     # 统一按 prompt_id 加载默认模板 + 用户自定义预设覆盖
│   ├── base_system.md                  # 分镜拆解基础系统提示词
│   ├── script_studio.md                # 实拍脚本创作主提示词
│   ├── simple_video_analysis.py        # 极简视频分析提示词
│   └── styles/                         # 4 套镜头语言风格模板（explainer_doc / travel_vlog / ...）
│
├── [公共] stores/                      # [规划] 从 user_store.py 按领域拆出的 SQLite 仓储层
│   └── (users / entitlements / cocreate / ops)
│
├── [公共] config.py                    # 硬件探测（Apple Silicon / CUDA / CPU）与媒体默认参数
├── [公共] schemas.py                   # 核心 Pydantic 数据契约
├── [公共] cache.py                     # Content Hash 断点缓存
│
├── [独立] 单视频拉片与导出域           # 视频接入 → 切镜预处理 → 打包 → Obsidian 导出
│   ├── ingestor.py                     # 本地校验与 yt-dlp 在线拉取
│   ├── preprocessor.py                 # 切镜、转场、3x3 拼图、音频提取、Whisper
│   ├── packer.py                       # Google AI Studio 拖放包组装
│   └── exporter.py                     # JSON 清洗、截断修复、Obsidian/Excel 导出
│
├── [独立] script_studio.py             # 脚本创作工坊（业务核心）
├── [独立] drama_studio.py              # 剧情工坊（业务核心，[过渡] 后续按子能力细分）
├── [独立] code_video/                  # 代码视频工坊（独立完整子包）
│   ├── schemas.py / store.py / runner.py / translator.py
│   ├── ai_coder.py / patcher.py / validator.py / copy_copilot.py
│   ├── pace_planner.py / timing.py / visual_mapping.py / plan_player.py
│   └── reference_profile.py
│
├── [过渡] user_store.py                # 历史综合 SQLite 存储（待第 3 站按领域拆入 stores/）
├── [入口] cli.py                       # Typer CLI 命令行入口
│
└── [接口层] web/
    ├── [过渡] server.py                # FastAPI 主入口（待第 4 站瘦身为纯 App 组装）
    ├── routes/                         # 按业务域划分的 HTTP/SSE 路由层
    │   ├── [独立] code_video.py        # 代码视频工坊路由（待第 2 站瘦身下沉 service）
    │   ├── [独立] drama_studio.py      # 剧情工坊路由
    │   ├── [独立] script_studio.py     # 脚本创作路由
    │   ├── [独立] auth.py              # 登录、注册、会话鉴权
    │   ├── [独立] quota.py             # 额度与配额接口
    │   ├── [独立] cocreate.py          # 共创社区路由
    │   └── [独立] ops_admin.py         # 运维后台路由
    └── static/                         # 前端静态资源（待第 5 站按 api/state/views 拆解）
        ├── index.html / workspace_simple.html / admin.html / guide.html
        ├── js/                         # 各独立页面与工坊交互脚本
        └── css/
            ├── [公共] tokens.css       # 全站统一设计变量（深/浅双主题与品牌色 Token）
            ├── [公共] base.css         # 全站统一盒模型、滚动条、排版辅助与 `.fm-*` 公共组件
            └── [独立] <page>.css       # 各页面专属布局样式（禁止在 HTML 内新增大段 `<style>`）

engines/
└── [外部引擎] bb-video/                # 稀疏挂载的 BB-Video 渲染与 49 套风格引擎（独立隔离）
```

---

## 三、开发规约（小团队日常协作必读）

### 1. 代码与文档语言规范
* 所有代码注释（模块头、类/函数 Docstring、关键行内注释）必须使用**简体中文**。
* 所有日志（`logger.*`）、报错提示、前端可见状态文案必须使用**简体中文**。

### 2. 新增 / 修改模块的 Checklist
* **需要读配置或 API Key？** → 统一调用 `core.settings`，禁止直接写 `os.environ.get(...)` 或自行读写 `.framemind_settings.json`。
* **需要调用大模型（DeepSeek / OpenAI 兼容）？** → 统一调用 `core.llm_client`，禁止在路由里手写 `urllib.request`。
* **需要给前端推流式进度/打字机文本？** → 统一调用 `core.sse`，禁止重复定义 `_sse(...)`。
* **需要新增或修改 Prompt？** → 模板放入 `prompts/`，通过 `prompts.registry` 读取，支持配置热覆盖。
* **函数与文件体量红线**：新增文件尽量控制在 **500 行以内**；超过 800 行应优先按职责拆分。

### 3. 渐进式重构纪律（局部改动原则）
1. **每次只拆 1 个模块**：不跨模块顺手大改，避免引入不可控回归。
2. **向后兼容优先**：重构内部结构时，对外 HTTP 路由 URL、入参、响应格式 100% 保持不变；旧入口函数保留薄转发直至所有调用点平滑迁移完成。
3. **验证闭环**：每个模块拆解完成后，必须通过对应单元测试与冒烟检查，确认无误后再开启下一站。

---

## 四、渐进式重构看板

* [x] **第 1 站**：建立 `docs/ARCHITECTURE.md` + 抽离公共底座（`core/settings.py`、`core/sse.py`、`core/llm_client.py`、`prompts/registry.py`）并完成单元测试
* [x] **第 2 站**：抽离 `code_video/service.py` + 拆出 `web/routes/code_video_streams.py` 子路由，`code_video.py` 从 1,986 行瘦身至 1,301 行（净减 685 行）
* [x] **第 3 站**：按领域拆分 `user_store.py` 至 `stores/`（`cocreate.py` / `ops.py` / `shooting.py`），`user_store.py` 从 2,567 行瘦身至 1,226 行（净减 1,341 行）并保持 `UserStore` 100% 兼容
* [x] **第 4 站（阶段 1）**：抽离 `core/tasks.py`（有界线程池+任务持久化）并将 `web/server.py` 全部配置/密钥/部署模式/任务管理收口至 `core/`
* [x] **第 5 站（阶段 1）**：建立前端公共样式（`tokens.css` + `base.css` 全站接入）、前端公共网络/SSE 底座（`js/core/http.js`）与代码视频纯 API 层（`js/api/code_video_api.js`）
