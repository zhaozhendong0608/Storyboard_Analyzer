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
    start_sec: float = Field(default=0.0, ge=0.0, description="起始秒数")
    end_sec: float = Field(default=0.0, ge=0.0, description="结束秒数")
    dialogue: str = Field(default="", description="本镜台词文本")
    chapter: str = Field(default="", description="所属章节标题")
    speaker: str = Field(default="", description="说话角色名")
    bound_asset_ids: list[str] = Field(default_factory=list, description="已绑定的基础图片 ID 列表")
    has_anchor: bool = Field(default=False, description="index.html 中是否已存在对应的 @shot 锚点代码块")


class LintIssue(BaseModel):
    """render.mjs --check 自动质检输出的单条问题记录。"""

    level: LintLevel = Field(description="问题级别：error（阻断渲染）或 warning（建议优化）")
    time_sec: float | None = Field(default=None, ge=0.0, description="问题发生的时间点（秒）")
    time_label: str = Field(default="", description="原始时间标签，如 00:08.4")
    line_number: int | None = Field(default=None, ge=1, description="可选的 index.html 源码行号")
    shot_id: str = Field(default="", description="自动反查关联的镜头锚点 ID")
    message: str = Field(min_length=1, description="中文问题描述")


class ProjectSnapshot(BaseModel):
    """每次 AI 生成或局部微创修复前自动保存的版本快照。"""

    snapshot_id: str = Field(min_length=1, description="快照唯一 ID，如 v003_20261228_220500")
    note: str = Field(default="", description="变更说明")
    created_at: str = Field(default="", description="创建时间（ISO 字符串）")
    files: list[str] = Field(default_factory=list, description="本次备份的文件相对路径列表")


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


class CodeVideoProject(BaseModel):
    """代码视频项目主元信息（持久化于 project.json）。"""

    project_id: str = Field(min_length=1, description="唯一项目 ID")
    title: str = Field(min_length=1, description="项目标题")
    style_id: str = Field(default="whiteboard", description="当前选用的 BB-Video 风格 ID")
    workflow_mode: WorkflowMode = Field(default="explainer", description="制作模式：explainer（旁白解说）或 promo（无旁白 BPM 踩点宣传片）")
    lang: str = Field(default="zh-CN", description="视频主语言，如 zh-CN / en")
    source_type: ProjectSourceType = Field(default="blank", description="项目来源类型")
    voice: str = Field(default="zh-CN-XiaoxiaoNeural", description="默认旁白音色")
    bgm: str | bool = Field(default="bright", description="背景音乐风格名或 false 关闭")
    duration_sec: float = Field(default=0.0, ge=0.0, description="当前时间轴总时长（秒）")
    created_at: str = Field(default="", description="创建时间")
    updated_at: str = Field(default="", description="最近更新时间")
