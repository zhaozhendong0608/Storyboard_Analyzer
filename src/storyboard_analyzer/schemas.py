from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator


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

    @field_validator("shot_size", mode="before")
    @classmethod
    def _normalize_shot_size(cls, v: Any) -> str:
        """将模型偶发输出的非标景别缩写（如 POV / WS / FS / OTS）容错归一化到标准 ShotSize 枚举。"""
        if not isinstance(v, str):
            return "UNKNOWN"
        code = v.strip().upper()
        valid = {"ECU", "CU", "MCU", "MS", "MLS", "LS", "ELS", "GFX", "UNKNOWN"}
        if code in valid:
            return code
        alias_map = {
            "WS": "LS",
            "EWS": "ELS",
            "FS": "MLS",
            "OTS": "MCU",
            "POV": "MS",
            "MEDIUM": "MS",
            "CLOSEUP": "CU",
            "CLOSE-UP": "CU",
            "WIDE": "LS",
        }
        return alias_map.get(code, "UNKNOWN")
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


# ============================================================================
# Script Studio: Style-Transfer & Constrained Field Shooting Script Schemas
# ============================================================================


class LocationConstraint(BaseModel):
    """A single authorized shooting location in the user's itinerary whitelist."""

    location_id: str = Field(description="唯一地点 ID，如 LOC_A / LOC_B / LOC_C")
    name: str = Field(description="地点名称，如：首尔明洞夜市")
    time_of_day: Literal["morning", "afternoon", "golden_hour", "night", "any"] = "any"
    must_shoot_notes: str = Field(
        default="", description="必拍元素或个人备注，如：辣炒年糕摊、霓虹招牌"
    )
    duration_weight: float = Field(
        default=1.0, gt=0, description="该地点在成片中的相对时长权重"
    )


class ProductionConstraints(BaseModel):
    """Physical and logistical constraints for field shooting."""

    crew_mode: Literal["solo_selfie", "two_person", "team"] = "solo_selfie"
    gear: list[str] = Field(
        default_factory=lambda: ["phone"],
        description="可用设备，如 phone / pocket3 / camera / drone / mic",
    )
    on_camera_talking: bool = Field(default=True, description="是否需要真人出镜口播")
    weather_forecast: str = Field(
        default="未知（请按最佳天气推荐并附带坏天气 Plan B）",
        description="已知天气预报，如：中雨 / 晴天少云 / 多云",
    )
    forbidden_elements: list[str] = Field(
        default_factory=list, description="明确禁止出现的元素，如：航拍、陌生人特写"
    )


class StyleFingerprint(BaseModel):
    """Quantitative + qualitative style DNA distilled from a reference creator."""

    creator_name: str
    style_bible_markdown: str = Field(description="已蒸馏的《博主拍摄与剪辑圣经》")
    avg_shot_duration_ms: int = Field(ge=500, description="博主平均单镜时长（毫秒）")
    hook_avg_shot_ms: int = Field(ge=300, description="前 30 秒平均单镜时长（毫秒）")
    shot_size_distribution: dict[ShotSize, float] = Field(
        default_factory=dict, description="景别占比，如 {'CU': 0.35, 'MS': 0.45}"
    )


class ScriptGenerationRequest(BaseModel):
    """Input payload for constrained style-transfer script generation."""

    topic: str = Field(description="本次拍摄主题，如：周末 48 小时首尔暴走 Vlog")
    target_duration_sec: int = Field(
        ge=15, le=1800, description="目标成片时长（秒），如 180"
    )
    locations: list[LocationConstraint] = Field(
        min_length=1, description="行程地点白名单（严禁越界虚构）"
    )
    production: ProductionConstraints = Field(default_factory=ProductionConstraints)
    style: StyleFingerprint


class LocationShootingGuide(BaseModel):
    """Location-level field directing card (time, weather, lighting, color lock, sound)."""

    location_id: str = Field(description="必须对应白名单中的 location_id")
    best_time_window: str = Field(
        description="最佳拍摄时刻，如：日落前 45 分钟（17:15–18:00 黄金时刻）"
    )
    recommended_weather: str = Field(
        description="最契合该风格的天气，如：晴天少云拉出明暗反差"
    )
    bad_weather_plan_b: str = Field(
        description="遇下雨/大阴天时的替代拍法，确保不废片"
    )
    lighting_strategy: str = Field(
        description="整体光影调度思路（顺光/侧逆光/剪影/霓虹补光等）"
    )
    color_and_exposure_lock: str = Field(
        description="色彩与曝光锁定建议，如：白平衡手动锁 4000K、曝光降 -0.3EV 保高光"
    )
    sound_checklist: list[str] = Field(
        min_length=1,
        description="现场必录的干净环境音/拟音清单（每条录 5 秒，用于后期声音桥与质感提升）",
    )
    gear_setup_tips: str = Field(
        description="该地点的器材架设与防抖/收音注意事项（贴合单人/团队模式）"
    )


class HookPlan(BaseModel):
    """Inverted front-15s golden hook plan to prevent chronological travelogue pacing."""

    opening_line: str = Field(description="前 5 秒制造悬念或反差的开篇台词/旁白")
    highlight_shot_ids: list[int] = Field(
        min_length=1,
        description="从全片高潮中抽取用于前 15 秒高能混剪的 shot_id 列表",
    )
    hook_editing_note: str = Field(
        description="开篇 15 秒的节奏、音效骤停或情绪反转剪辑说明"
    )


class PlannedShot(BaseModel):
    """Director-grade actionable field shot specification."""

    shot_id: int = Field(ge=1)
    location_id: str = Field(
        description="严格等于白名单中的 location_id，或 'TRANSIT'（交通转场）"
    )
    priority: Literal["must_have", "nice_to_have"] = Field(
        default="must_have",
        description="必拍骨架（must_have）或弹性补拍（nice_to_have）",
    )
    estimated_duration_sec: float = Field(gt=0)

    # --- 1. 镜头、帧率与机位 ---
    shot_size: ShotSize
    frame_rate_hint: Literal["24fps", "30fps", "60fps", "120fps"] = Field(
        default="30fps",
        description="拍摄帧率：24/30fps 用于口播与正常叙事，60/120fps 用于升格慢动作",
    )
    focal_length_hint: str = Field(
        description="焦段建议，如：1x 广角(24mm) / 2x-3x 长焦压缩(50-77mm)"
    )
    camera_angle: str = Field(
        description="机位高度与角度，如：贴地 20cm 低机位仰拍 / 齐眼平拍 / 过肩俯拍"
    )
    camera_movement: str = Field(
        description="运镜与实际架设方式（严格适配 crew_mode 与 gear）"
    )

    # --- 2. 时刻、天气与光影构图 ---
    time_and_weather_note: str = Field(
        description="该镜头的时刻与天气要求，如：蓝调时刻，天空刚暗、招牌刚亮"
    )
    lighting_and_exposure: str = Field(
        description="光影方向与曝光技巧，如：45° 侧逆光拍热气，手动拉低曝光保高光"
    )
    composition_guide: str = Field(
        description="构图指导，如：前景门框虚化遮挡，主体放右侧三分线"
    )

    # --- 3. 内容、人物状态、声音与拍剪衔接 ---
    visual_action: str = Field(description="画面内的人物动作或环境动态")
    human_reaction_or_interaction: str | None = Field(
        default=None,
        description="人物真实情绪反应或环境互动（避免纯风景流水账，增加人味）",
    )
    spoken_or_vo: str = Field(description="现场台词或后期旁白文案")
    audio_and_sfx: str = Field(
        description="现场收音重点（贴近声源）+ 后期 BGM / 音效 / J-cut / L-cut 提示"
    )
    transition_out: str = Field(
        default="Cut",
        description="衔接下一镜的实拍转场动作，如：向右急摇甩出 / 手掌遮挡 / 声音桥",
    )
    paired_transition_shot_id: int | None = Field(
        default=None,
        description="若为成对匹配转场（Match Cut / Whip Pan），标注与之配对的另一镜 shot_id",
    )
    handle_seconds_hint: float = Field(
        default=2.0,
        ge=0,
        description="拍剪一体余量提醒：动作前后各多录的秒数，方便后期转场与声音桥",
    )
    style_reference_note: str = Field(
        description="说明该镜头复刻了参考博主的哪条视听方法论"
    )


class GeneratedScriptPlan(BaseModel):
    """Complete constrained shooting script & field guide output."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    title_suggestions: list[str] = Field(min_length=1, max_length=5)
    target_duration_sec: int = Field(ge=15)
    total_estimated_sec: float = Field(gt=0)
    hook_plan: HookPlan
    location_guides: list[LocationShootingGuide] = Field(min_length=1)
    shots: list[PlannedShot] = Field(min_length=1)

    def group_shots_by_location(self) -> dict[str, list[PlannedShot]]:
        """Group shots by location_id to render an actionable on-site Shot List."""
        grouped: dict[str, list[PlannedShot]] = {}
        for shot in self.shots:
            grouped.setdefault(shot.location_id, []).append(shot)
        return grouped

    def validate_against_request(self, req: ScriptGenerationRequest) -> list[str]:
        """Validate hard constraints (whitelist, duration budget, gear limits)."""
        warnings: list[str] = []
        allowed_ids = {loc.location_id for loc in req.locations} | {"TRANSIT"}

        # 1. 地点白名单校验（杜绝虚构未授权地点）
        for guide in self.location_guides:
            if guide.location_id not in allowed_ids:
                warnings.append(f"地点指导卡越界使用了未授权地点: {guide.location_id}")
        for s in self.shots:
            if s.location_id not in allowed_ids:
                warnings.append(
                    f"镜头 #{s.shot_id} 越界使用了未授权地点: {s.location_id}"
                )

        # 2. 目标时长偏差校验（±12% 容差）
        actual = sum(s.estimated_duration_sec for s in self.shots)
        if abs(actual - req.target_duration_sec) / req.target_duration_sec > 0.12:
            warnings.append(
                f"总时长偏差过大：目标 {req.target_duration_sec}s，当前估算 {actual:.1f}s"
            )

        # 3. 器材红线校验（无无人机禁止航拍）
        gear_lower = [g.lower() for g in req.production.gear]
        if not any(g in gear_lower for g in ("drone", "无人机", "dji")):
            for s in self.shots:
                text = f"{s.camera_movement} {s.visual_action} {s.camera_angle}".lower()
                if any(k in text for k in ("drone", "航拍", "aerial", "高空俯瞰")):
                    warnings.append(
                        f"镜头 #{s.shot_id} 包含航拍描述，但用户器材清单中无无人机"
                    )

        # 4. 成对转场引用校验
        shot_ids = {s.shot_id for s in self.shots}
        for s in self.shots:
            if (
                s.paired_transition_shot_id is not None
                and s.paired_transition_shot_id not in shot_ids
            ):
                warnings.append(
                    f"镜头 #{s.shot_id} 绑定的配对转场镜头 #{s.paired_transition_shot_id} 不存在"
                )

        return warnings
