#  **AI 镜头语言与分镜拆解工具（Storyboard Analyzer）概念设计说明书**

# **1\. 产品背景与第一性原理（Product Vision & First Principles）**

## **1.1 核心痛点**

自媒体创作者、剪辑师与自动化剪辑智能体（AI Video Editing Agents）在学习高水平对标博主（如 Johnny Harris、优质 Vlog 及深度纪录片创作者）时，普遍面临以下瓶颈：

* **人工拉片耗时长**：手动标记景别、运动、时间戳及音效通常需要 5–10 倍于视频时长的工时，知识沉淀极其低效。  
* **大模型直接推理成本高昂**：传统端到端视频大模型采用全帧率或固定高帧率采样，Token 消耗呈指数级膨胀，且极易因长上下文导致关键转场信息丢失。

## **1.2 第一性原理**

影视与视听语言的核心本质是：**"听觉信息流（台词、情绪、重音）"与"视觉注意力锚点（景别变换、空镜切入、转场音效）"在时间轴上的精准对齐**。视频的叙事节奏不依赖于连续视频帧的像素级冗余，而是由关键切镜节点处的视听协同关系决定。

## **1.3 设计目标**

基于上述原理，系统通过\*\*"双模态降维预处理（音频转文本 \+ 切镜边界关键帧拼图）"**与**"多模态大模型语义推理"\*\*的协同架构，以最低的 Token 成本将本地或在线视频一键转换为高度结构化的《分镜拆解报告》，并直接沉淀为 Obsidian 个人知识库与剪辑智能体的规则库。

# **2\. 系统总体架构与数据流（System Architecture & Pipeline）**

系统设计为解耦的四层模块化管道，原生兼容 CLI 命令行与 Agent Skill 外部调度：

## **2.1 统一接入层（Unified Ingestion Layer）**

* **在线视频处理**：集成 `yt-dlp` 工具链，支持 YouTube、Bilibili 等主流平台。优先提取官方或自动生成的字幕轨道（SRT/VTT）；视频流则限制为低分辨率（480p）下载，足以完成构图识别与镜头切分，同时降低带宽负载达 70% 以上。  
* **本地视频处理**：直接接入本地文件系统路径（支持 MP4、MOV、MKV 等），绕过下载环节进行元数据完整性校验。

## **2.2 双模态降维预处理层（Preprocessing & Token Optimization Layer）**

* **听觉轨道处理**：若源视频缺乏字幕，调用本地 `Faster-Whisper` 引擎提取包含词级时间戳（Word-level Timestamps）的逐字稿，建立高精度文本时间轴。  
* **视觉轨道降维**：  
  * 使用 `PySceneDetect` 运行自适应内容检测算法（基于 HSV 色彩空间与边缘突变），精准捕捉场景切换（Scene Cuts）。  
  * **混合抽帧防重影策略（Hybrid Frame Sampling）**：在切镜检测点后延迟 0.3 秒提取第 1 张稳定关键帧，彻底规避叠化（Dissolve）或淡入淡出导致的转场重影；若单一镜头时长超过 5 秒，强制追加提取镜头中段关键帧，精准捕捉镜头内部运镜轨迹（如 Dolly In、Pan、Zoom 等）。  
  * 利用 `Pillow` 将连续的 9 张关键帧组合为 3x3 的故事板网格图（Storyboard Grid），并在每张子图左上角打上绝对时间戳水印（如 `01:24.12`）。相较于单独输入离散图像，该方式显著降低视觉上下文的 Token 损耗（降低 80% 以上）。  
  * **屏幕原生信息提取（On-Screen Graphics & OCR）**：针对 3x3 网格图压缩后易导致小字模糊的问题，系统在关键切镜与文字动效显著帧触发高清局部切片（High-res Single Crops），自动提取视频原生屏幕字幕、动态图表标签、地图地点标注以及注释文本（`on_screen_graphics`），补全口播未念出但视觉承载的核心关键信息。  
* **声学特征注入（Acoustic Feature Extraction）**：引入轻量级音频特征分析库 `librosa` 提取全轨能量峰值（RMS Energy Peaks）、静音/停顿呼吸间隙（Silence Intervals）以及 BPM 节拍时间戳。将声学特征事件锚点（如 `[00:13.5 音乐骤停 / 重音下潜]`、`[00:24.0 BPM强拍对齐]`）作为结构化标记注入时间轴逐字稿，赋能大模型精准洞察视听协同意图。  
* **临时工作区规范**：所有中间产物（音频片段、分段关键帧、临时图表）写入独立沙盒目录 `./temp_workspace/{task_id}/`，任务终结后由守护进程自动擦除。

## **2.3 多模态理解与推理层（Multimodal Reasoning Layer）**

* **上下文组装**：将带时间戳的语音逐字稿、故事板网格拼图以及预设的系统提示词（System Prompt）对齐后，打包发往多模态大模型（如 Gemini 2.5 Pro / Flash）。  
* **长视频分片处理与全局记忆注入（Chunking Strategy & Global Context Injection）**：针对超过 15 分钟的视频，系统按 10 分钟窗口进行时间切片推理，首尾保留 30 秒重叠滑动窗口以维护跨场转折连贯性。在启动分块前，系统先基于全片文本提炼一份约 200 字的全局宏观大纲（Global Macro Outline），并将其作为全局先验记忆注入每一个分片推理的系统上下文，确保局部切片时刻契合全片叙事主线，并在输出阶段执行时序去重与上下文无缝合并。  
* **哈希断点缓存与异常熔断机制（Hash Caching & Circuit Breaker）**：基于视频文件或流媒体 URL 生成唯一内容哈希（Content Hash），对 Whisper 逐字稿、切镜时间戳序列及故事板拼图进行磁盘持久化缓存。在重试或流水线异常中断时直接跳过高耗时前置阶段；同时引入多模态异常熔断机制，在面对纯音乐无口播视频、黑屏静音或密集闪烁画面时自适应降级为纯视觉/声学特征打点模式，防止 Token 浪费与管道崩溃。

## **2.4 结构化输出与知识库归档层（Structured Output & Storage Layer）**

* **强类型数据契约（JSON Schema）与双工交付**：多模态大模型输出层强制开启 Structured Outputs（通过 `Pydantic` 定义数据契约），废弃不可靠的脆弱正则解析。全流水线统一执行强制规范：JSON 时间轴契约严格锁定 `"schema_version": "1.0.0"`，且跨所有前置与后置处理管道统一强制采用整型毫秒时间戳（`start_ms: int`、`end_ms: int`），从底层彻底规避跨库浮点时间戳漂移问题。导出模块 `exporter.py` 实行双产物交付机制：生成供人类阅读并自动挂载至 Obsidian Vault 的可视化 Markdown 报告（`.md`），以及供下游剪辑智能体与自动化工具链（如 `pyJianYingDraft`）零成本消费的机器可读时间轴工程数据文件（`.json`）。

# **3\. 核心功能模块与输入/输出规范（Functional Specifications）**

## **3.1 输入参数规范（CLI / Skill 接口）**

| 参数名称 | 类型 | 是否必填 | 默认值 | 说明与示例 |
| :---- | :---- | :---- | :---- | :---- |
| `--source` | String | 是 | 无 | 视频源地址，支持本地绝对路径或在线 URL（YouTube/B站） |
| `--style_focus` | String | 否 | `explainer_doc` | 镜头语言偏重解析预设：`travel_vlog`、`explainer_doc`、`talking_head`、`cinematic` |
| `--output_dir` | String | 否 | `./output/` | 报告输出目录，支持直接指定 Obsidian 仓库路径 |
| `--device` | String | 否 | `auto` | 推理加速硬件选择：`auto`、`mps`、`cuda` 或 `cpu`；启动日志必须显式打印请求设备、实际激活设备与回退原因（Fallback Reason） |
| `--chunk_size` | Integer | 否 | 600 | 长视频分片阈值（秒），默认 10 分钟为一个推理单元 |

## **3.2 《分镜拆解报告》标准输出格式与结构**

导出的拆解报告包含四大标准维度，确保人类阅读与智能体调用双重兼容：

```
---
title: "视频分镜深度拆解报告"
source_url: "https://..."
analyzed_at: 2025-05-18
style_focus: explainer_doc
tags:
  - storyboard-breakdown
  - visual-language
  - editing-rules
---

# 视频分镜深度拆解报告

## 一、视频元数据摘要
* 视频标题：How Geography Explains the World
* 视频全长：12 分 34 秒
* 镜头统计：共计 142 个镜头，平均切镜频率为 5.3 秒/镜
* 视听基调：高密度信息输出，配合快节奏鼓点与环境音效营造沉浸式悬念

## 二、多幕叙事结构图谱
* 开篇钩子（00:00 - 00:45）：高对比度卫星地图搭配重音下潜音效（Bass Drop），提出颠覆性反常识问题。
* 核心论证（00:46 - 09:30）：遵循"问题抛出 -> 历史推演 -> 现实映射"三段式演进，每 90 秒切换一次主视觉载体。
* 结尾收束（09:31 - 12:34）：镜头景别由微观特写层层拉伸至宏观全景，台词完成升华并引导订阅转化。

## 三、节奏呼吸感与张力曲线指标（Pacing & Tension Metrics）
* 黄金钩子切镜频次：开篇前 30 秒平均 2.1 秒/镜（高张力密集打点），对比中段论述期 6.8 秒/镜（长镜头呼吸期）。
* 信息密度演变曲线：[00:00-01:00 峰值 9.2 字/秒] -> [01:00-04:30 均值 5.4 字/秒] -> [转折点音画留白 0.8 秒停顿]。
* 闪避声学密度（Ducking Density）：全片共触发 38 次 Audio Ducking，其中 82% 发生在视觉动效出字与关键数据图表切入瞬间。

## 四、逐场分镜拆解明细（JSON Contract 渲染视图）
| 时间轴 | 景别 | 运镜与画面内容 | 现场原声 / 台词（含声学标签） | 转场与音效设计 |
| :--- | :--- | :--- | :--- | :--- |
| 00:00 - 00:06 | 特写 (CU) | 打印地图上的铅笔急速画线，定格关键地理峡口 | "This single choke point controls 20% of global oil..." | 刺耳划纸声 + [00:05.4 重音下潜] |
| 00:06 - 00:14 | 中景 (MS) | 主播侧身面对镜头（Dolly In 慢推），背景暗色调虚化 | "And if it closes tomorrow, the economy collapses." | 快速白闪转场 (Dip to White) + [00:13.8 音乐骤停] |

## 五、可复用 AI 剪辑规则提炼
1. 钩子黄金法则：前 5 秒内镜头切分不得低于 2 次，画面第一焦点必须在初始 1.5 秒内呈现动作。
2. 论述节奏控制：连续 Talking Head 镜头不得超过 8 秒，必须以 B-roll 或 2.5D 动态动效截断。
3. 声音层级对齐：转场发生的关键帧前 3 帧必须触发 Audio Ducking，环境背景音瞬时衰减 12dB。
  
## 六、剪辑执行动作原语映射协议（Action Primitives & Trigger-Action Schema）
针对下游 pyJianYingDraft 等自动化工程输出，将视听语言标签自动解构为机器可直接调用的执行原语：
* ZOOM_IN (缓慢推镜): { "action": "scale", "start_scale": 1.0, "end_scale": 1.12, "duration": 3.0, "curve": "ease-out" }
* AUDIO_DUCKING (闪避降噪): { "action": "ducking", "lead_frames": 3, "attenuation_db": -16.0, "ramp_ms": 120 }
* SFX_TRANSITION (转场音效对齐): { "action": "insert_sfx", "type": "bass_drop", "offset_ms": -80, "snap_to": "scene_cut" }
* ON_SCREEN_OVERLAY (画中画/字模): { "action": "overlay_text", "position": "bottom_third", "in_anim": "slide_up" }
```

# **4\. 推荐技术栈与工程目录结构（Tech Stack & Directory Layout）**

## **4.1 核心技术栈选型**

* **编程语言**：Python 3.10+  
* **媒体提取与音视频底层**：`yt-dlp`、`FFmpeg`、`PySceneDetect`、`OpenCV-Python`  
* **图像拼接与处理**：`Pillow (PIL)`  
* **语音转录与声学分析引擎**：`faster-whisper`（高精度时间戳逐字稿提取，默认支持 CPU `int8` 量化与 CUDA 加速）、`mlx-whisper`（可选的 Apple Silicon 原生 Metal GPU 加速后端）、`librosa`（音频能量峰值、BPM 节拍与静音检测）  
* **大模型驱动 SDK**：`google-genai`  
* **命令行与契约规范支撑**：`Typer` / `Click`、`Pydantic`（强制校验 LLM 结构化输出与 JSON Schema 契约）、`Rich`

## **4.2 推荐工程目录结构**

```
storyboard_analyzer/
├── main.py                  # CLI 命令行入口与流水线编排主调度
├── config.py                # 全局配置管理（模型密钥、路径、默认参数）
├── ingestor.py              # 在线视频拉取与本地视频元数据校验
├── processor.py             # Whisper 字幕转录、切镜检测与网格拼图
├── analyzer.py              # LLM Client 封装、分块滑动窗口与上下文合并
├── exporter.py              # Markdown 模板渲染引擎与 Obsidian 知识库写入
├── prompts/
│   └── shot_analysis.md     # 镜头语言拆解核心系统提示词（System Prompt）
└── temp_workspace/          # 任务临时缓存目录（音频、帧缓存，用完即焚）
```

## **4.3 运行环境与跨平台硬件适配规范（Runtime Environment & Hardware Compatibility）**

* **支持操作系统与芯片架构**：原生兼容 macOS（Apple Silicon M1/M2/M3/M4 ARM64 架构）、Linux（x86\_64/ARM64）及 Windows 10/11。  
* **硬件自适应与推理引擎映射（**`--device auto`**）**：  
  * 启动自检与状态输出：程序启动时强制执行硬件探测，并统一格式化打印日志：`[DEVICE] Requested: auto | Active: <device> (Reason: ...)`，彻底避免 Mac 无 CUDA 环境开箱运行直接报错溃退的问题。  
  * **Apple Silicon (M1 / M4) 适配机制**：`faster-whisper` 底层依赖 CTranslate2（不支持 PyTorch MPS），在 Mac 环境下自动映射为 `cpu` 并默认开启 `int8` 量化推理；若用户环境中检测并安装了 `mlx-whisper`，流水线优先直接调用 Apple Metal GPU 统一内存进行硬件加速。  
  * **声学与切镜预处理性能**：`PySceneDetect`、`OpenCV`、`Pillow` 与 `librosa` 均基于 CPU 原生多线程运行，在 M1/M4 芯片上完成 5 分钟 480p 视频的特征提取与抽帧拼接耗时通常在 5–10 秒内。  
* **内存容量分级配置建议**：  
  * **8GB 统一内存设备（如基础款 M1）**：建议配置 `whisper_model = "small"` 或 `"base"`（内存峰值占用约 1–2GB），规避触发系统级磁盘 Swap 造成吞吐降速。  
  * **16GB 及以上内存设备（如 M4 / Pro / Max）**：可稳定流畅运行 `"medium"` 或 `"large-v3-turbo"` 模型，获取更高精度的词级对齐时间戳。  
* **系统级前置依赖与安装规范**：  
  * Python 运行版本：Python 3.10 – 3.12（强烈推荐使用 `uv` 或 `venv` 进行虚拟环境隔离）。  
  * 底层多媒体引擎：系统必须预装 `FFmpeg`（macOS 用户通过 `brew install ffmpeg` 安装，Ubuntu/Debian 用户通过 `apt install ffmpeg` 安装）。  
  * 依赖版本锁定：通过 `requirements.txt` 严格锁定 `yt-dlp`、`faster-whisper`、`scenedetect[opencv]`、`librosa`、`pillow`、`pydantic` 与大模型 SDK 版本，保障跨环境交付的一致性。

# **5\. 分阶段实施路线图（Implementation Roadmap）**

| 实施阶段 | 核心交付目标 | 关键技术里程碑 |
| :---- | :---- | :---- |
| **Phase 1: MVP 最小闭环** | 跑通本地视频至结构化报告输出 | 1\. 搭建本地 MP4 读入与校验机制。2. 集成 `PySceneDetect` 实现自适应切镜抽帧与 3x3 网格拼图。3. 接入多模态 API 输出基础 Markdown 分镜明细。 |
| **Phase 2: 平台扩展与长篇优化** | 支持全网流媒体解析与长篇分析 | 1\. 集成 `yt-dlp` 实现全自动字幕与低码率视频下载。2. 引入 `Faster-Whisper` 作为无字幕环境兜底方案。3. 实现长视频 10 分钟切片推理与跨片段边界语义拼接。 |
| **Phase 3: Agent 技能化与对比诊断** | 沉淀为自主智能体工具与风格对齐器 | 1\. 封装为标准 Agent Tool / Skill 接口。2. 接入 Obsidian 知识库已有标杆模型。3. 提供"新视频 vs 标杆博主"量化差距诊断与剪辑改写建议。 |

# **6\. 系统质量评估与验收标准（Evaluation & Acceptance Criteria）**

为确保工业化落地的稳定性与高可用性，系统建立 Golden Dataset 标准基准测试集并定义量化验收指标：

| 维度 | 测试基准 / 评估指标 | 目标阈值 | 详细说明 |
| :---- | :---- | :---- | :---- |
| **基准样本集 (Golden Dataset)** | 三大典型风格长短视频全量标定 | 3 套完整精标案例 | 覆盖 Travel Vlog（高动态/丰富环境音）、Explainer Doc（密集体裁图表/快剪）以及 Talking Head（口播居中/长单镜）三种典型体裁。 |
| **时序覆盖完整率 (Timeline Coverage)** | 镜头时间段覆盖完整度指标 | \>= 98% | 输出分镜明细的时间轴总和占全片时长的比例，除片头片尾静音黑屏外不得出现时序断层或漏帧。 |
| **契约格式一次通过率 (Schema Validity)** | Pydantic / JSON Schema 校验 | \>= 99% | 大模型首次输出通过强类型数据契约校验的比例，确保下游自动化工具链零异常消费。 |
| **单分钟推理成本上限 (Cost Ceiling)** | Token 消耗与 API 费用天花板 | \<= \$0.015 / 视频分钟 | 综合 3x3 故事板网格压缩、低码率音频预抽及滑动窗口合并后的单分钟端到端推理成本开销。 |

