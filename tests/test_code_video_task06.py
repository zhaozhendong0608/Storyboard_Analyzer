"""任务 06 回归测试：ReferenceContext 服务端解析、防越界/防静默切换、稀疏报告降级、三入口落盘与重开回显。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException

from storyboard_analyzer.code_video import CodeVideoStore
from storyboard_analyzer.code_video.runner import RunnerResult
from storyboard_analyzer.web.routes import code_video as cv_routes


FIXTURES_DIR = Path(__file__).resolve().parents[1] / "FrameMind_88cdbec" / "fixtures"


def _copy_fixtures(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("report_A.json", "report_B.json", "simple_sparse.json"):
        shutil.copy2(FIXTURES_DIR / name, dest / name)
    return dest


def test_resolve_reference_context_and_security_guards(tmp_path: Path) -> None:
    """服务端重解析授权报告、拒绝路径越界与缺失静默切换、稀疏报告走降级适配器。"""
    from storyboard_analyzer.code_video.reference import resolve_reference_context
    from storyboard_analyzer.code_video.schemas import ReferenceContext

    reports_dir = _copy_fixtures(tmp_path / "reports")

    # 1. 正常解析 report_A.json（主参考）+ report_B.json（次参考）
    ctx = ReferenceContext(
        source_type="storyboard_report",
        report_filenames=["report_A.json", "report_B.json"],
        primary_report="report_A.json",
        distill_notes="保持前密后疏节奏",
        style_id="manga",
    )
    profile, summary = resolve_reference_context(ctx, reports_root=reports_dir)
    assert profile["primary_report"] == "report_A.json"
    assert summary.valid_shot_count == 8
    assert summary.coverage_ms == 24000
    assert summary.source_quality == "full"
    assert summary.primary_report == "report_A.json"
    assert "report_B.json" in summary.secondary_reports

    # 2. 路径穿越必须拒绝
    bad_ctx = ReferenceContext(report_filenames=["../secret.json"], primary_report="../secret.json")
    with pytest.raises(ValueError):
        resolve_reference_context(bad_ctx, reports_root=reports_dir)

    # 3. 缺失/重命名文件不可静默切换到别的文件
    missing_ctx = ReferenceContext(report_filenames=["renamed_missing.json"], primary_report="renamed_missing.json")
    with pytest.raises(FileNotFoundError):
        resolve_reference_context(missing_ctx, reports_root=reports_dir)

    # 4. 稀疏简约报告走独立降级适配器
    sparse_ctx = ReferenceContext(
        source_type="simple_report",
        report_filenames=["simple_sparse.json"],
        primary_report="simple_sparse.json",
    )
    _, sparse_summary = resolve_reference_context(sparse_ctx, reports_root=reports_dir)
    assert sparse_summary.source_quality == "sparse"
    assert sparse_summary.warnings


def test_reference_preview_and_import_roundtrip_preserves_style_and_reference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """预览接口不调收费模型；三入口带 reference_context 与自定义风格落盘，重开 detail 返回参考摘要。"""
    store = CodeVideoStore(tmp_path / "store")
    reports_dir = _copy_fixtures(tmp_path / "reports")
    monkeypatch.setattr(cv_routes, "get_code_video_store", lambda: store)
    monkeypatch.setattr(cv_routes, "_get_reports_root", lambda: reports_dir)

    def _fake_init_ok(pdir: Path, *a: Any, **kw: Any) -> RunnerResult:
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "index.html").write_text("<!doctype html><html><body>ok</body></html>", encoding="utf-8")
        return RunnerResult(ok=True, returncode=0, command=[], stdout="ok", stderr="")

    monkeypatch.setattr(cv_routes, "init_bb_project", _fake_init_ok)

    # 1. POST /reference/preview
    preview = cv_routes.preview_reference_context(
        cv_routes.ReferencePreviewRequest(
            reference_context={
                "source_type": "distill",
                "report_filenames": ["report_A.json"],
                "primary_report": "report_A.json",
                "distill_notes": "测试蒸馏说明",
            }
        )
    )
    assert preview["ok"] is True
    assert preview["summary"]["valid_shot_count"] == 8
    assert preview["summary"]["primary_report"] == "report_A.json"

    # 2. 纯文案导入带 reference_context + 自定义风格 manga（不被覆盖为 whiteboard）
    res_copy = cv_routes.import_raw_copy(
        cv_routes.ImportCopyRequest(
            title="带参考文案",
            raw_text="# 测试\n第一句。\n第二句。",
            style_id="manga",
            reference_context={
                "source_type": "raw_copy",
                "report_filenames": ["report_A.json"],
                "primary_report": "report_A.json",
                "style_id": "manga",
            },
        )
    )
    pid = res_copy["project"]["project_id"]
    assert res_copy["project"]["style_id"] == "manga"
    pdir = store.project_dir(pid)
    assert (pdir / "reference_profile.json").is_file()

    # 3. 重开 get_project_detail 回显参考摘要
    detail = cv_routes.get_project_detail(pid)
    assert detail["reference_summary"]["primary_report"] == "report_A.json"
    assert detail["reference_summary"]["valid_shot_count"] == 8

    # 4. 兼容完全不带 reference_context 的旧 payload
    res_legacy = cv_routes.import_raw_copy(
        cv_routes.ImportCopyRequest(
            title="无参考旧请求",
            raw_text="# 旧\n一句台词。",
            style_id="dossier",
        )
    )
    assert res_legacy["ok"] is True
    assert res_legacy["project"]["style_id"] == "dossier"
    detail_legacy = cv_routes.get_project_detail(res_legacy["project"]["project_id"])
    assert detail_legacy["reference_summary"] is None
