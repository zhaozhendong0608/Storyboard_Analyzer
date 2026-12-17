from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator


class VideoMetadata(BaseModel):
    title: str
    source: str
    duration_ms: int = Field(ge=0)
    total_shots: int = Field(ge=0)
    avg_shot_duration_ms: int = Field(ge=0)
    audiovisual_tone: str = Field(description="整体视听基调一句话总结")
    creator: str = Field(default="", description="归属博主或主分类名称")
    tags: list[str] = Field(default_factory=list, description="自定义合集标签列表")


class NarrativeAct(BaseModel):
    act_name: str = Field(description="如：开篇钩子 / 核心论证 / 结尾收束")
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    summary: str

    @model_validator(mode="after")
    def _validate_range(self) -> "NarrativeAct":
        if self.end_ms < self.start_ms:
            raise ValueError(f"end_ms ({self.end_ms}) < start_ms ({self.start_ms})")
        return self


class PacingMetrics(BaseModel):
    hook_avg_shot_ms: int = Field(ge=0, description="前 30 秒平均镜头时长（毫秒）")
    body_avg_shot_ms: int = Field(ge=0, description="主体部分平均镜头时长（毫秒）")
    pacing_notes: str = Field(description="节奏呼吸感与张力变化分析")


ShotSize = Literal["ECU", "CU", "MCU", "MS", "MLS", "LS", "ELS", "GFX", "UNKNOWN"]


class ShotItem(BaseModel):
    shot_id: int = Field(ge=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    shot_size: ShotSize = Field(
        description="景别：大特写/特写/中近景/中景/中全景/全景/远景/纯图形动效"
    )
    camera_movement: str = Field(
        description="运镜推测，如 Static / Dolly In / Pan / Zoom / Handheld"
    )
    visual_description: str = Field(description="画面核心内容与构图描述")
    on_screen_text: str | None = Field(
        default=None, description="画面中出现的关键字幕、图表或地图标注"
    )
    dialogue_and_audio: str = Field(
        description="对应台词及听觉特征（如 BGM 骤停、重音下潜、环境音）"
    )
    transition_in: str = Field(
        default="Cut", description="入场转场类型，如 Cut / Dip to White / Fade from Black"
    )
    editing_intent: str = Field(
        description="该镜头在此处的剪辑意图（如：制造悬念、信息具象化、情绪缓冲）"
    )

    @model_validator(mode="after")
    def _validate_range(self) -> "ShotItem":
        if self.end_ms < self.start_ms:
            raise ValueError(
                f"Shot #{self.shot_id}: end_ms ({self.end_ms}) < start_ms ({self.start_ms})"
            )
        return self


class HeuristicEditingRule(BaseModel):
    rule_name: str
    trigger_condition: str
    action_description: str
    preset_params: dict[str, Any] | None = Field(
        default=None,
        description="面向 pyJianYingDraft 等下游的风格化启发式参数模板（非精确逆向测量值）",
    )


class StoryboardReport(BaseModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    style_focus: Literal["explainer_doc", "travel_vlog", "talking_head", "cinematic"]
    metadata: VideoMetadata
    narrative_structure: list[NarrativeAct]
    pacing_metrics: PacingMetrics
    shots: list[ShotItem]
    reusable_rules: list[HeuristicEditingRule]

    def timeline_coverage(self) -> float:
        """Compute covered duration ratio against total video duration."""
        if self.metadata.duration_ms <= 0 or not self.shots:
            return 0.0
        intervals = sorted((s.start_ms, s.end_ms) for s in self.shots)
        merged: list[tuple[int, int]] = []
        for start, end in intervals:
            if not merged or start > merged[-1][1]:
                merged.append((start, end))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        covered = sum(end - start for start, end in merged)
        return min(1.0, covered / self.metadata.duration_ms)


class SceneSegment(BaseModel):
    """Internal preprocessed scene cut metadata."""

    shot_id: int
    start_ms: int
    end_ms: int
    transition_hint: str = "Cut"


class TranscriptSegment(BaseModel):
    """Internal preprocessed transcript line."""

    start_ms: int
    end_ms: int
    text: str


def format_ms(ms: int) -> str:
    """Format milliseconds as MM:SS.d for human-readable watermarks and tables."""
    total_seconds = max(0, ms) / 1000.0
    minutes = int(total_seconds // 60)
    seconds = total_seconds - minutes * 60
    return f"{minutes:02d}:{seconds:04.1f}"
