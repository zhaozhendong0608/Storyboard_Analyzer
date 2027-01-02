"""代码视频工坊（Code Video Studio）Pydantic 数据契约。

定义项目元信息、台词脚本行、基础图片资产、镜头锚点片段、
自动质检 Lint 条目、按时间片段 AI 局部修复请求、版本快照与渲染配置。
"""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator


AspectRatio = Literal["16:9", "9:16", "1:1"]
ProjectSourceType = Literal["blank", "raw_copy", "script_studio", "drama_studio"]
WorkflowMode = Literal["explainer", "promo"]
LintLevel = Literal["error", "warning"]
AppStatus = Literal["draft", "pending_check", "previewable", "check_passed", "deliverable", "failed"]
RetryCategory = Literal["none", "code", "structure", "environment"]
ReferenceSourceType = Literal["storyboard_report", "simple_report", "distill", "script_studio", "drama_studio", "raw_copy"]
ReferenceQuality = Literal["full", "partial", "sparse", "none"]


class ReferenceTransferSwitches(BaseModel):
    """参考片迁移开关（控制节奏、景别/运镜、转场是否生效）。"""

    enabled: bool = Field(default=True, description="总迁移开关")
    transfer_pacing: bool = Field(default=True, description="是否迁移镜头节奏与切点顺序")
    transfer_visual: bool = Field(default=True, description="是否迁移景别、运镜与构图")
    transfer_transition: bool = Field(default=True, description="是否迁移转场类型")
    override_unlocked_fields: bool = Field(default=False, description="是否按参考片覆盖原脚本未锁定字段")
    intensity: int = Field(default=100, ge=0, le=100, description="迁移强度（0-100）")


class ReferenceContext(BaseModel):
    """前端传入的参考来源上下文（仅传引用，服务端重新解析授权报告）。"""

    source_type: ReferenceSourceType = Field(default="storyboard_report", description="参考来源类型")
    report_filenames: list[str] = Field(default_factory=list, description="授权报告相对文件名集合")
    primary_report: str = Field(default="", description="主参考报告相对文件名")
    source_revision: str = Field(default="", description="可选来源内容修订哈希")
    distill_notes: str = Field(default="", description="经用户确认的蒸馏说明文本")
    switches: ReferenceTransferSwitches = Field(default_factory=ReferenceTransferSwitches, description="迁移开关配置")
    aspect_ratio: AspectRatio = Field(default="16:9", description="目标画幅")
    style_id: str = Field(default="", description="用户选定的引擎风格 ID（空表示沿用入口默认）")


class ReferenceSummary(BaseModel):
    """参考解析摘要（供预览接口与项目详情回显）。"""

    primary_report: str = Field(default="", description="主参考报告文件名")
    primary_title: str = Field(default="", description="主参考标题")
    secondary_reports: list[str] = Field(default_factory=list, description="次参考报告文件名列表")
    valid_shot_count: int = Field(default=0, ge=0, description="主参考有效逐镜数")
    coverage_ms: int = Field(default=0, ge=0, description="主参考覆盖总时长（毫秒）")
    source_quality: ReferenceQuality = Field(default="none", description="来源证据质量：full / partial / sparse / none")
    source_revision: str = Field(default="", description="主参考文件内容哈希")
    warnings: list[str] = Field(default_factory=list, description="缺测、稀疏或降级提示")


class ScriptLineItem(BaseModel):
    """BB-Video script.json 中的单句旁白或静默停顿条目。"""

    id: str = Field(min_length=1, description="唯一镜头/台词锚点 ID，如 shot_01")
    text: str = Field(default="", description="旁白或角色台词文本（静默块可为空）")
    chapter: str = Field(default="", description="可选章节标题，填写后自动开启章节进度条")
    speaker: str = Field(default="", description="可选角色名（用于剧情工坊多角色映射）")
    voice: str = Field(default="", description="可选单句覆盖音色，如 zh-CN-YunxiNeural")
    rate: str = Field(default="", description="可选语速覆盖，如 +5% / -10%")
    pitch: str = Field(default="", description="可选音调覆盖，如 +2Hz")
    fx: str = Field(default="", description="可选单句音效滤镜，如 optical / radio / doc / trailer")
    pause_before: float = Field(default=0.0, ge=0.0, description="句前停顿秒数")
    pause_after: float = Field(default=0.0, ge=0.0, description="句后停顿秒数")
    silence: float | None = Field(default=None, gt=0.0, description="纯静默停顿秒数（无台词时使用）")
    at: float | None = Field(default=None, ge=0.0, description="可选绝对起始秒数")

    def to_bb_dict(self) -> dict[str, Any]:
        """转换为 BB-Video tts.py 可直接消费的精简字典格式。"""
        if self.silence is not None and not self.text.strip():
            data: dict[str, Any] = {"id": self.id, "silence": self.silence}
        else:
            data = {"id": self.id, "text": self.text}
        if self.chapter:
            data["chapter"] = self.chapter
        if self.voice:
            data["voice"] = self.voice
        if self.rate:
            data["rate"] = self.rate
        if self.pitch:
            data["pitch"] = self.pitch
        if self.fx:
            data["fx"] = self.fx
        if self.pause_before > 0:
            data["pause_before"] = self.pause_before
        if self.pause_after > 0:
            data["pause_after"] = self.pause_after
        if self.at is not None:
            data["at"] = self.at
        return data


class BaseImageAsset(BaseModel):
    """用户导入的基础图片素材元信息（支持绑定到指定镜头）。"""

    asset_id: str = Field(min_length=1, description="唯一素材 ID")
    filename: str = Field(min_length=1, description="原始文件名，如 hero_ui.png")
    rel_path: str = Field(min_length=1, description="相对项目目录路径，如 assets/src/hero_ui.png")
    caption: str = Field(default="", description="用户填写的图片说明或画面要点")
    bound_shot_ids: list[str] = Field(
        default_factory=list,
        description="绑定的镜头 ID 列表（为空表示全局素材，由 AI 自动安排入画）",
    )
    width: int = Field(default=0, ge=0, description="图片宽度（像素）")
    height: int = Field(default=0, ge=0, description="图片高度（像素）")
    created_at: str = Field(default="", description="导入时间（ISO 字符串）")


class ShotSegment(BaseModel):
    """前端时间轴与代码锚点联动使用的镜头片段视图模型。"""

    shot_id: str = Field(min_length=1, description="对应 script.json 的 line id 与 // @shot 锚点 ID")
    index: int = Field(ge=1, description="从 1 开始的镜号")
    source_shot_id: int | str | None = Field(default=None, description="上游原稿镜号（如 10/20/30）")
    start_sec: float = Field(default=0.0, ge=0.0, description="起始秒数")
    end_sec: float = Field(default=0.0, ge=0.0, description="结束秒数")
    estimated_duration_sec: float | None = Field(default=None, ge=0.0, description="原稿估计时长（秒）")
    silence_sec: float | None = Field(default=None, gt=0.0, description="纯静默时长（秒）")
    dialogue: str = Field(default="", description="本镜台词文本")
    chapter: str = Field(default="", description="所属章节标题")
    speaker: str = Field(default="", description="说话角色名")
    bound_asset_ids: list[str] = Field(default_factory=list, description="已绑定的基础图片 ID 列表")
    has_anchor: bool = Field(default=False, description="index.html 中是否已存在对应的 @shot 锚点代码块")


class SourcePlanShot(BaseModel):
    """标准化后的逐镜源计划条目（保留上游完整可追溯字段）。"""

    source_shot_id: int | str = Field(description="上游原镜号（不得因数组下标丢失）")
    line_id: str = Field(min_length=1, description="对应 script.json 的配音行 ID")
    order: int = Field(ge=1, description="从 1 开始的顺序号")
    chapter: str = Field(default="", description="章节名")
    estimated_duration_sec: float | None = Field(default=None, gt=0.0, description="估计时长（秒）")
    silence_sec: float | None = Field(default=None, gt=0.0, description="明确静默时长（秒）")
    is_silent: bool = Field(default=False, description="是否为纯静默镜")
    duration_known: bool = Field(default=True, description="原稿是否明确给出时长")
    shot_size: str = Field(default="", description="景别")
    camera_angle: str = Field(default="", description="机位角度")
    camera_movement: str = Field(default="", description="镜头运动")
    camera_angle_and_movement: str = Field(default="", description="剧情原稿机位与运动合并字段")
    composition_guide: str = Field(default="", description="构图说明")
    visual_action: str = Field(default="", description="画面描述")
    visual_and_acting: str = Field(default="", description="剧情画面与表演描述")
    acting_cue: str = Field(default="", description="剧情表演提示")
    spoken_or_vo: str = Field(default="", description="台词或画外音")
    speaker: str = Field(default="", description="说话角色")
    voice: str = Field(default="", description="分配音色")
    audio_and_sfx: str = Field(default="", description="声音与音效提示")
    transition_out: str = Field(default="", description="出镜转场")
    paired_transition_shot_id: int | str | None = Field(default=None, description="转场配对镜号")
    style_reference_note: str = Field(default="", description="风格备注")
    locked_fields: list[str] = Field(default_factory=list, description="人工锁定字段列表")


class SourcePlan(BaseModel):
    """版本化源计划侧车（持久化于 source_plan.json）。"""

    schema_version: str = Field(default="1.0.0", description="源计划结构版本")
    source_type: ProjectSourceType = Field(default="raw_copy", description="来源类型")
    title: str = Field(default="", description="项目标题")
    target_duration_sec: float | None = Field(default=None, ge=0.0, description="目标总时长（秒）")
    aspect_ratio: AspectRatio = Field(default="16:9", description="目标画幅")
    style_id: str = Field(default="whiteboard", description="目标视觉风格")
    workflow_mode: WorkflowMode = Field(default="explainer", description="制作模式")
    warnings: list[str] = Field(default_factory=list, description="标准化过程中的告警提示")
    shots: list[SourcePlanShot] = Field(default_factory=list, description="逐镜标准化清单")


class LintIssue(BaseModel):
    """render.mjs --check 自动质检输出的单条问题记录。"""

    level: LintLevel = Field(description="问题级别：error（阻断渲染）或 warning（建议优化）")
    time_sec: float | None = Field(default=None, ge=0.0, description="问题发生的时间点（秒）")
    time_label: str = Field(default="", description="原始时间标签，如 00:08.4")
    line_number: int | None = Field(default=None, ge=1, description="可选的 index.html 源码行号")
    shot_id: str = Field(default="", description="自动反查关联的镜头锚点 ID")
    message: str = Field(min_length=1, description="中文问题描述")


class CheckResult(BaseModel):
    """生成、回填、局改、全局修复与主动检查共用的统一质检结果。"""

    ok: bool = Field(description="是否通过全部阻断项检查")
    status: AppStatus = Field(description="应用级状态：draft / pending_check / previewable / check_passed / deliverable / failed")
    aspect: AspectRatio = Field(default="16:9", description="本次实际检查画幅")
    offline: bool = Field(default=False, description="是否离线检查")
    process_ok: bool = Field(default=True, description="外部检查进程是否退出码为 0")
    returncode: int = Field(default=0, description="外部检查进程退出码")
    errors: list[LintIssue] = Field(default_factory=list, description="结构化阻断错误列表")
    warnings: list[LintIssue] = Field(default_factory=list, description="非阻断警告列表")
    blocking_reasons: list[str] = Field(default_factory=list, description="阻断通过的中文原因清单")
    retry_category: RetryCategory = Field(default="none", description="可重试分类：none / code / structure / environment")
    summary: str = Field(default="", description="脱敏后的质检摘要")
    anchors_found: list[str] = Field(default_factory=list, description="HTML 中检测到的 @shot 锚点 ID 列表")
    editable_by_segment: bool = Field(default=True, description="当前 HTML 是否具备合法结构支持局部修改")


class ProjectSnapshot(BaseModel):
    """每次 AI 生成或局部微创修复前自动保存的版本快照。"""

    snapshot_id: str = Field(min_length=1, description="快照唯一 ID，如 v003_20261228_220500")
    note: str = Field(default="", description="变更说明")
    created_at: str = Field(default="", description="创建时间（ISO 字符串）")
    files: list[str] = Field(default_factory=list, description="本次备份的文件相对路径列表")
    revision: int = Field(default=0, ge=0, description="快照对应的项目修订号")
    snapshot_version: str = Field(default="2.0.0", description="快照格式版本")
    restorable: bool = Field(default=True, description="是否支持完整无损恢复")
    included_dirs: list[str] = Field(default_factory=list, description="备份的目录列表（如 audio、lib）")
    asset_blobs: dict[str, str] = Field(default_factory=dict, description="素材相对路径到内容哈希的不可变引用")
    project_meta: dict[str, Any] = Field(default_factory=dict, description="快照时刻的项目元信息")


class SegmentPatchRequest(BaseModel):
    """按时间片段执行 AI 局部微创修复的请求参数。"""

    shot_id: str = Field(default="", description="目标镜头锚点 ID（优先使用）")
    start_sec: float | None = Field(default=None, ge=0.0, description="可选起始秒数（未传 shot_id 时按时间区间反查）")
    end_sec: float | None = Field(default=None, ge=0.0, description="可选结束秒数")
    instruction: str = Field(default="", description="用户的自然语言修改指令（如：A 内容换成 B 内容、改成对比卡片）")
    new_dialogue: str | None = Field(default=None, description="可选新台词（填写后自动增量更新 TTS 与时间轴）")
    bound_asset_ids: list[str] | None = Field(default=None, description="可选更新本镜绑定的基础图片 ID 列表")
    auto_check: bool = Field(default=True, description="替换代码后是否自动运行 --check 校验")
    max_retries: int = Field(default=2, ge=0, le=3, description="自动质检不通过时的最大 AI 自愈重试次数")
    aspect: AspectRatio = Field(default="16:9", description="局改质检画幅")
    offline: bool = Field(default=False, description="局改质检是否离线运行")
    expected_revision: int | None = Field(default=None, ge=1, description="可选并发修订号校验")

    @model_validator(mode="after")
    def _validate_target(self) -> "SegmentPatchRequest":
        if not self.shot_id.strip() and self.start_sec is None:
            raise ValueError("必须提供 shot_id 或 start_sec 以定位需要修复的时间片段")
        if self.start_sec is not None and self.end_sec is not None and self.end_sec < self.start_sec:
            raise ValueError("end_sec 不能小于 start_sec")
        if not self.instruction.strip() and self.new_dialogue is None and self.bound_asset_ids is None:
            raise ValueError("请至少提供修改指令、新台词或新的基础图片绑定")
        return self


class RenderTaskConfig(BaseModel):
    """视频渲染任务参数配置。"""

    aspect: AspectRatio = Field(default="16:9", description="输出画幅比例")
    draft: bool = Field(default=False, description="是否以半分辨率快速草稿模式渲染")
    from_sec: float | None = Field(default=None, ge=0.0, description="可选局部渲染起始秒数")
    to_sec: float | None = Field(default=None, ge=0.0, description="可选局部渲染结束秒数")
    allow_font_fallback: bool = Field(default=True, description="离线或字体缺失时是否允许使用备用字体")
    no_bgm: bool = Field(default=False, description="是否临时关闭背景音乐")
    offline: bool = Field(default=False, description="是否强制离线渲染")
    force: bool = Field(default=False, description="忽略自动检查错误并强制渲染成片（--force）")
    motion_blur: int = Field(default=1, ge=1, le=6, description="快门运动模糊采样倍数（1=关闭，6=官方宣传片电影级丝滑模糊）")
    motion_blur_mode: Literal["default", "off", "manual"] = Field(
        default="default",
        description="运动模糊传参模式：default=省略交由引擎默认，off=显式传 --blur 1 关闭，manual=显式传 --blur N",
    )


class CodeVideoProject(BaseModel):
    """代码视频项目主元信息（持久化于 project.json）。"""

    schema_version: str = Field(default="1.1.0", description="项目元信息结构版本")
    project_id: str = Field(min_length=1, description="唯一项目 ID")
    title: str = Field(min_length=1, description="项目标题")
    style_id: str = Field(default="whiteboard", description="当前选用的 BB-Video 风格 ID")
    workflow_mode: WorkflowMode = Field(default="explainer", description="制作模式：explainer（旁白解说）或 promo（无旁白 BPM 踩点宣传片）")
    aspect_ratio: AspectRatio = Field(default="16:9", description="目标画幅比例")
    lang: str = Field(default="zh-CN", description="视频主语言，如 zh-CN / en")
    source_type: ProjectSourceType = Field(default="blank", description="项目来源类型")
    voice: str = Field(default="zh-CN-XiaoxiaoNeural", description="默认旁白音色")
    bgm: str | bool = Field(default="bright", description="背景音乐风格名或 false 关闭")
    duration_sec: float = Field(default=0.0, ge=0.0, description="当前时间轴总时长（秒）")
    revision: int = Field(default=1, ge=1, description="项目单调递增修订号（用于并发冲突检测）")
    needs_repair: bool = Field(default=False, description="项目是否缺失关键文件需要修复")
    repair_reason: str = Field(default="", description="需要修复的具体原因")
    created_at: str = Field(default="", description="创建时间")
    updated_at: str = Field(default="", description="最近更新时间")
