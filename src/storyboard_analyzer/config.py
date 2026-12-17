from __future__ import annotations

import importlib.util
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

StyleFocus = Literal["explainer_doc", "travel_vlog", "talking_head", "cinematic"]
DeviceOption = Literal["auto", "mps", "cuda", "cpu"]
SceneSensitivity = Literal["loose", "standard", "fine"]

SCENE_SENSITIVITY_THRESHOLDS: dict[SceneSensitivity, float] = {
    "loose": 4.5,
    "standard": 3.0,
    "fine": 1.8,
}


def resolve_scene_threshold(sensitivity: SceneSensitivity = "standard") -> float:
    """Return PySceneDetect AdaptiveDetector threshold for the given sensitivity preset."""
    return SCENE_SENSITIVITY_THRESHOLDS.get(sensitivity, 3.0)

DEFAULT_TEMP_DIR = Path("./temp_workspace")
DEFAULT_OUTPUT_DIR = Path("./output")
PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
DEFAULT_MIN_SHOT_MS = 400
DEFAULT_MAX_SHOTS_PER_BATCH = 120
DEFAULT_CREATOR_DIR = "未分类"


@dataclass(frozen=True)
class DeviceResolution:
    requested: str
    active: str
    backend: str
    reason: str

    def format_log(self) -> str:
        return (
            f"[DEVICE] Requested: {self.requested} | "
            f"Active: {self.active} ({self.backend}) | Reason: {self.reason}"
        )


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def resolve_whisper_device(requested: DeviceOption = "auto") -> DeviceResolution:
    """Resolve the best local Whisper backend and device with explicit fallback reason."""
    is_mac_arm = platform.system() == "Darwin" and platform.machine().lower() in {
        "arm64",
        "aarch64",
    }

    if requested == "cpu":
        return DeviceResolution(
            requested=requested,
            active="cpu",
            backend="faster-whisper (int8)",
            reason="Explicitly requested CPU",
        )

    if requested in ("auto", "mps") and is_mac_arm:
        if _has_module("mlx_whisper"):
            return DeviceResolution(
                requested=requested,
                active="mps",
                backend="mlx-whisper (Metal)",
                reason="Apple Silicon detected with mlx-whisper installed",
            )
        return DeviceResolution(
            requested=requested,
            active="cpu",
            backend="faster-whisper (int8)",
            reason="Apple Silicon detected; CTranslate2 does not support MPS and mlx-whisper is not installed",
        )

    if requested in ("auto", "cuda"):
        try:
            import ctranslate2  # type: ignore

            if ctranslate2.get_cuda_device_count() > 0:
                return DeviceResolution(
                    requested=requested,
                    active="cuda",
                    backend="faster-whisper (float16)",
                    reason="CUDA GPU detected via CTranslate2",
                )
        except Exception:
            pass
        return DeviceResolution(
            requested=requested,
            active="cpu",
            backend="faster-whisper (int8)",
            reason="No CUDA GPU available; falling back to CPU int8",
        )

    return DeviceResolution(
        requested=requested,
        active="cpu",
        backend="faster-whisper (int8)",
        reason="Default fallback to CPU int8",
    )


def preferred_max_height(style_focus: StyleFocus) -> int:
    """Return target video height for yt-dlp based on style focus."""
    return 720 if style_focus == "explainer_doc" else 480
