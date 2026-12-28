"""代码视频工坊（Code Video Studio）核心业务包。

基于 BB-Video 渲染引擎，提供环境探测、风格扫描、项目存储与快照回滚、
本地执行器封装、上游脚本/文案转译以及按时间片段 AI 局部微创修复能力。
"""

from .ai_coder import (
    SHOT_ANCHOR_SPEC_MD,
    build_global_fix_prompt,
    build_initial_code_prompt,
    build_segment_patch_prompt,
    ensure_style_head_tags,
    export_zero_api_prompt,
    extract_html_from_llm_response,
    format_shot_anchor_block,
)
from .env_check import check_code_video_environment, get_bb_video_root
from .patcher import (
    execute_segment_patch_loop,
    extract_shot_block,
    list_shot_anchors,
    replace_shot_block,
    resolve_shot_ids_by_time,
    update_script_line_text,
)
from .runner import (
    RunnerResult,
    build_render_command,
    init_bb_project,
    load_timeline,
    parse_lint_output,
    render_segment_preview,
    resolve_segment_preview_window,
    run_assets,
    run_check,
    run_render,
    run_stills,
    run_strip,
    run_tts,
    sync_style_runtime_lib,
)
from .schemas import (
    AspectRatio,
    BaseImageAsset,
    CodeVideoProject,
    LintIssue,
    ProjectSnapshot,
    RenderTaskConfig,
    ScriptLineItem,
    SegmentPatchRequest,
    ShotSegment,
)
from .store import CodeVideoStore
from .styles import get_style, list_styles, scan_all_styles
from .translator import (
    translate_drama_episode_to_code_video,
    translate_raw_copy_to_code_video,
    translate_script_plan_to_code_video,
)

__all__ = [
    "AspectRatio",
    "BaseImageAsset",
    "CodeVideoProject",
    "CodeVideoStore",
    "LintIssue",
    "ProjectSnapshot",
    "RenderTaskConfig",
    "RunnerResult",
    "SHOT_ANCHOR_SPEC_MD",
    "ScriptLineItem",
    "SegmentPatchRequest",
    "ShotSegment",
    "build_global_fix_prompt",
    "build_initial_code_prompt",
    "build_render_command",
    "build_segment_patch_prompt",
    "check_code_video_environment",
    "ensure_style_head_tags",
    "execute_segment_patch_loop",
    "export_zero_api_prompt",
    "extract_html_from_llm_response",
    "extract_shot_block",
    "format_shot_anchor_block",
    "get_bb_video_root",
    "get_style",
    "init_bb_project",
    "list_shot_anchors",
    "list_styles",
    "load_timeline",
    "parse_lint_output",
    "render_segment_preview",
    "replace_shot_block",
    "resolve_segment_preview_window",
    "resolve_shot_ids_by_time",
    "run_assets",
    "run_check",
    "run_render",
    "run_stills",
    "run_strip",
    "run_tts",
    "scan_all_styles",
    "sync_style_runtime_lib",
    "translate_drama_episode_to_code_video",
    "translate_raw_copy_to_code_video",
    "translate_script_plan_to_code_video",
    "update_script_line_text",
]
