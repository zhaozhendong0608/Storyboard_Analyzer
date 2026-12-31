"""代码视频项目本地持久化存储管理模块（基础 CRUD）。

在 output/_code_videos/<project_id>/ 下统一管理项目元信息 project.json
以及 brief.md、script.json、index.html、score.js、sound.js 等核心工程文件。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .env_check import PROJECT_ROOT
from .schemas import BaseImageAsset, CodeVideoProject, ProjectSnapshot, ProjectSourceType


DEFAULT_STORAGE_ROOT = PROJECT_ROOT / "output" / "_code_videos"
_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
# 允许直接读写的核心文本工程文件白名单
EDITABLE_PROJECT_FILES = frozenset({
    "brief.md",
    "storyboard.md",
    "script.json",
    "source_plan.json",
    "index.html",
    "score.js",
    "sound.js",
    "characters.js",
})
# 快照中额外包含的侧车与时间轴文件
_SNAPSHOT_EXTRA_FILES = (
    "assets_meta.json",
    "timeline.json",
    "timeline.js",
    "reference_profile.json",
    "edit_plan.json",
    "render_directives.json",
)
# 快照中同步备份与还原的目录
_SNAPSHOT_DIRS = ("audio", "lib")
# 恢复快照时需要清理的过期派生输出路径
_DERIVED_OUTPUT_PATHS = ("out", "output", "render_meta.json", "delivery_manifest.json")


def _now_iso() -> str:
    """返回当前 UTC ISO 时间字符串。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slugify_project_id(title: str) -> str:
    """根据项目标题生成安全可读的唯一项目 ID。"""
    ascii_part = re.sub(r"[^a-zA-Z0-9]+", "_", title.strip()).strip("_").lower()[:24]
    prefix = ascii_part or "cv"
    suffix = uuid.uuid4().hex[:8]
    return f"{prefix}_{suffix}"


class CodeVideoStore:
    """代码视频项目本地文件系统仓库。"""

    def __init__(self, root_dir: Path | None = None) -> None:
        self.root_dir = (root_dir or DEFAULT_STORAGE_ROOT).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _validate_project_id(self, project_id: str) -> str:
        """校验 project_id 合法性，防止路径穿越。"""
        pid = project_id.strip()
        if not _SAFE_ID_RE.match(pid):
            raise ValueError(f"非法的项目 ID：{project_id!r}")
        return pid

    def project_dir(self, project_id: str) -> Path:
        """获取指定项目的根目录路径。"""
        pid = self._validate_project_id(project_id)
        path = (self.root_dir / pid).resolve()
        if path.parent != self.root_dir:
            raise ValueError(f"项目路径越界：{project_id!r}")
        return path

    def exists(self, project_id: str) -> bool:
        """判断项目是否存在。"""
        try:
            pdir = self.project_dir(project_id)
        except ValueError:
            return False
        return (pdir / "project.json").is_file()

    def create_project(
        self,
        *,
        title: str,
        style_id: str = "whiteboard",
        workflow_mode: str = "explainer",
        lang: str = "zh-CN",
        source_type: ProjectSourceType = "blank",
        voice: str = "zh-CN-XiaoxiaoNeural",
        bgm: str | bool = "bright",
        project_id: str | None = None,
    ) -> CodeVideoProject:
        """创建新项目目录并写入初始 project.json。"""
        clean_title = title.strip() or "未命名代码视频"
        pid = self._validate_project_id(project_id) if project_id else _slugify_project_id(clean_title)
        pdir = self.project_dir(pid)
        if (pdir / "project.json").exists():
            raise ValueError(f"项目已存在：{pid}")

        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "assets" / "src").mkdir(parents=True, exist_ok=True)

        now = _now_iso()
        clean_wf = "promo" if str(workflow_mode).strip().lower() == "promo" else "explainer"
        project = CodeVideoProject(
            project_id=pid,
            title=clean_title,
            style_id=style_id.strip() or "whiteboard",
            workflow_mode=clean_wf,
            lang=lang.strip() or "zh-CN",
            source_type=source_type,
            voice=voice.strip() or "zh-CN-XiaoxiaoNeural",
            bgm=bgm,
            duration_sec=0.0,
            created_at=now,
            updated_at=now,
        )
        self._write_meta(project)
        return project

    def _write_meta(self, project: CodeVideoProject) -> None:
        """将项目元信息原子写入 project.json。"""
        pdir = self.project_dir(project.project_id)
        meta_path = pdir / "project.json"
        tmp_path = pdir / f".project.json.{uuid.uuid4().hex[:6]}.tmp"
        tmp_path.write_text(
            json.dumps(project.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp_path, meta_path)

    def create_staging_dir(self) -> Path:
        """在仓库根目录下创建隔离的临时初始化目录（不会出现在项目列表中）。"""
        staging = (self.root_dir / f".staging_{uuid.uuid4().hex[:12]}").resolve()
        staging.mkdir(parents=True, exist_ok=True)
        (staging / "assets" / "src").mkdir(parents=True, exist_ok=True)
        return staging

    def commit_staged_project(
        self,
        staging_dir: Path,
        *,
        title: str,
        style_id: str = "whiteboard",
        workflow_mode: str = "explainer",
        aspect_ratio: str = "16:9",
        lang: str = "zh-CN",
        source_type: ProjectSourceType = "blank",
        voice: str = "zh-CN-XiaoxiaoNeural",
        bgm: str | bool = "bright",
        duration_sec: float = 0.0,
        project_id: str | None = None,
    ) -> CodeVideoProject:
        """将已验证完整的临时目录原子发布为正式项目。"""
        clean_title = title.strip() or "未命名代码视频"
        pid = self._validate_project_id(project_id) if project_id else _slugify_project_id(clean_title)
        target_dir = self.project_dir(pid)
        if target_dir.exists():
            raise ValueError(f"项目已存在：{pid}")

        now = _now_iso()
        clean_wf = "promo" if str(workflow_mode).strip().lower() == "promo" else "explainer"
        clean_aspect = aspect_ratio if aspect_ratio in ("16:9", "9:16", "1:1") else "16:9"
        project = CodeVideoProject(
            project_id=pid,
            title=clean_title,
            style_id=style_id.strip() or "whiteboard",
            workflow_mode=clean_wf,
            aspect_ratio=clean_aspect,
            lang=lang.strip() or "zh-CN",
            source_type=source_type,
            voice=voice.strip() or "zh-CN-XiaoxiaoNeural",
            bgm=bgm,
            duration_sec=max(0.0, float(duration_sec)),
            revision=1,
            created_at=now,
            updated_at=now,
        )
        (staging_dir / "project.json").write_text(
            json.dumps(project.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(staging_dir, target_dir)
        return project

    def get_project(self, project_id: str) -> CodeVideoProject:
        """读取单个项目元信息，不存在时抛出 FileNotFoundError。"""
        pdir = self.project_dir(project_id)
        meta_path = pdir / "project.json"
        if not meta_path.is_file():
            raise FileNotFoundError(f"找不到代码视频项目：{project_id}")
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
        return CodeVideoProject.model_validate(raw)

    def list_projects(self) -> list[CodeVideoProject]:
        """列出全部项目，按最近更新时间倒序排列；缺失关键文件的旧项目标为 needs_repair。"""
        projects: list[CodeVideoProject] = []
        if not self.root_dir.exists():
            return projects
        for entry in self.root_dir.iterdir():
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            meta_path = entry / "project.json"
            if not meta_path.is_file():
                continue
            try:
                raw = json.loads(meta_path.read_text(encoding="utf-8"))
                proj = CodeVideoProject.model_validate(raw)
                if not (entry / "index.html").is_file():
                    proj = proj.model_copy(
                        update={
                            "needs_repair": True,
                            "repair_reason": proj.repair_reason or "缺少核心文件：index.html",
                        }
                    )
                projects.append(proj)
            except Exception:
                continue
        projects.sort(key=lambda p: p.updated_at or p.created_at, reverse=True)
        return projects

    def update_project(
        self,
        project_id: str,
        *,
        expected_revision: int | None = None,
        **updates: Any,
    ) -> CodeVideoProject:
        """更新项目元信息字段、校验并发修订号并递增 revision。"""
        project = self.get_project(project_id)
        if expected_revision is not None and project.revision != expected_revision:
            raise ValueError(
                f"版本冲突：期望修订号 {expected_revision}，当前项目修订号为 {project.revision}，请刷新后重试"
            )
        data = project.model_dump()
        allowed = {
            "title",
            "style_id",
            "workflow_mode",
            "aspect_ratio",
            "lang",
            "source_type",
            "voice",
            "bgm",
            "duration_sec",
            "needs_repair",
            "repair_reason",
        }
        for key, value in updates.items():
            if key in allowed and value is not None:
                data[key] = value
        data["revision"] = project.revision + 1
        data["updated_at"] = _now_iso()
        updated = CodeVideoProject.model_validate(data)
        self._write_meta(updated)
        return updated

    def delete_project(self, project_id: str) -> bool:
        """彻底删除项目目录，返回是否执行了删除。"""
        pdir = self.project_dir(project_id)
        if not pdir.exists():
            return False
        shutil.rmtree(pdir)
        return True

    def read_project_file(self, project_id: str, filename: str) -> str:
        """读取项目内的核心文本工程文件（如 brief.md / script.json / index.html）。"""
        if filename not in EDITABLE_PROJECT_FILES:
            raise ValueError(f"不支持读取的工程文件：{filename}")
        fpath = self.project_dir(project_id) / filename
        if not fpath.is_file():
            return ""
        return fpath.read_text(encoding="utf-8")

    def write_project_file(self, project_id: str, filename: str, content: str) -> Path:
        """写入项目内的核心文本工程文件并更新项目时间戳。"""
        if filename not in EDITABLE_PROJECT_FILES:
            raise ValueError(f"不支持写入的工程文件：{filename}")
        pdir = self.project_dir(project_id)
        if not (pdir / "project.json").is_file():
            raise FileNotFoundError(f"找不到代码视频项目：{project_id}")
        fpath = pdir / filename
        fpath.write_text(content, encoding="utf-8")
        self.update_project(project_id)
        return fpath

    # ------------------------------------------------------------------
    # 版本快照与一键回滚
    # ------------------------------------------------------------------

    def _snapshots_dir(self, project_id: str) -> Path:
        """返回项目的 snapshots 目录路径。"""
        return self.project_dir(project_id) / "snapshots"

    def _blobs_dir(self, project_id: str) -> Path:
        """返回项目不可变内容寻址对象目录（.blobs）。"""
        bdir = self.project_dir(project_id) / ".blobs"
        bdir.mkdir(parents=True, exist_ok=True)
        return bdir

    def _store_blob(self, project_id: str, src_path: Path) -> str:
        """将文件内容按 sha256 存入 .blobs 目录并返回哈希，大文件按内容复用。"""
        raw = src_path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        blob_path = self._blobs_dir(project_id) / digest
        if not blob_path.is_file():
            blob_path.write_bytes(raw)
        return digest

    def create_snapshot(self, project_id: str, note: str = "") -> ProjectSnapshot:
        """备份当前完整项目状态到 snapshots/<snapshot_id>/（含配置、脚本、HTML、素材引用、配音、时间轴与运行库）。"""
        pdir = self.project_dir(project_id)
        if not (pdir / "project.json").is_file():
            raise FileNotFoundError(f"找不到代码视频项目：{project_id}")
        project = self.get_project(project_id)

        sroot = self._snapshots_dir(project_id)
        sroot.mkdir(parents=True, exist_ok=True)
        existing_count = sum(1 for d in sroot.iterdir() if d.is_dir())
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        snap_id = f"v{existing_count + 1:03d}_{ts}_{uuid.uuid4().hex[:4]}"
        snap_dir = sroot / snap_id
        snap_dir.mkdir(parents=True, exist_ok=True)

        copied_files: list[str] = []
        all_files = sorted(EDITABLE_PROJECT_FILES) + list(_SNAPSHOT_EXTRA_FILES)
        for fname in all_files:
            src = pdir / fname
            if src.is_file():
                shutil.copy2(src, snap_dir / fname)
                copied_files.append(fname)

        included_dirs: list[str] = []
        for dname in _SNAPSHOT_DIRS:
            src_dir = pdir / dname
            if src_dir.is_dir():
                shutil.copytree(src_dir, snap_dir / dname, dirs_exist_ok=True)
                included_dirs.append(dname)

        asset_blobs: dict[str, str] = {}
        assets_src_dir = pdir / "assets" / "src"
        if assets_src_dir.is_dir():
            for fpath in sorted(assets_src_dir.rglob("*")):
                if fpath.is_file():
                    rel = fpath.relative_to(pdir).as_posix()
                    asset_blobs[rel] = self._store_blob(project_id, fpath)

        snapshot = ProjectSnapshot(
            snapshot_id=snap_id,
            note=note.strip() or "自动版本快照",
            created_at=_now_iso(),
            files=copied_files,
            revision=project.revision,
            snapshot_version="2.0.0",
            restorable=True,
            included_dirs=included_dirs,
            asset_blobs=asset_blobs,
            project_meta=project.model_dump(),
        )
        (snap_dir / "meta.json").write_text(
            json.dumps(snapshot.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return snapshot

    def list_snapshots(self, project_id: str) -> list[ProjectSnapshot]:
        """列出指定项目的全部历史版本快照（按创建时间倒序）。"""
        sroot = self._snapshots_dir(project_id)
        if not sroot.exists():
            return []
        items: list[ProjectSnapshot] = []
        for entry in sroot.iterdir():
            meta_file = entry / "meta.json"
            if not entry.is_dir() or not meta_file.is_file():
                continue
            try:
                raw = json.loads(meta_file.read_text(encoding="utf-8"))
                items.append(ProjectSnapshot.model_validate(raw))
            except Exception:
                continue
        items.sort(key=lambda s: (s.created_at, s.snapshot_id), reverse=True)
        return items

    def restore_snapshot(
        self,
        project_id: str,
        snapshot_id: str,
        *,
        expected_revision: int | None = None,
    ) -> ProjectSnapshot:
        """将项目完整状态无损回滚到指定历史快照，恢复前自动打保护快照并清理过期派生文件。"""
        pdir = self.project_dir(project_id)
        if not (pdir / "project.json").is_file():
            raise FileNotFoundError(f"找不到代码视频项目：{project_id}")
        current_proj = self.get_project(project_id)
        if expected_revision is not None and current_proj.revision != expected_revision:
            raise ValueError(
                f"版本冲突：期望修订号 {expected_revision}，当前项目修订号为 {current_proj.revision}"
            )

        sid = self._validate_project_id(snapshot_id)
        snap_dir = (self._snapshots_dir(project_id) / sid).resolve()
        meta_file = snap_dir / "meta.json"
        if not meta_file.is_file():
            raise FileNotFoundError(f"找不到版本快照：{snapshot_id}")

        snapshot = ProjectSnapshot.model_validate(
            json.loads(meta_file.read_text(encoding="utf-8"))
        )
        if not snapshot.restorable:
            raise ValueError(f"快照 {snapshot_id} 缺少完整版本数据，无法安全恢复，请重新生成")

        # 恢复前先自动保存当前状态，确保误操作可再次撤回
        self.create_snapshot(project_id, note=f"回滚到 {snapshot_id} 前自动备份")

        allowed_files = set(EDITABLE_PROJECT_FILES) | set(_SNAPSHOT_EXTRA_FILES)
        snap_file_set = set(snapshot.files)
        for fname in allowed_files:
            dst = pdir / fname
            src = snap_dir / fname
            if fname in snap_file_set and src.is_file():
                shutil.copy2(src, dst)
            elif snapshot.snapshot_version >= "2.0.0" and dst.is_file():
                dst.unlink(missing_ok=True)

        # 同步恢复 audio / lib 目录，避免旧脚本混用新版录音或旧版运行库
        if snapshot.snapshot_version >= "2.0.0":
            for dname in _SNAPSHOT_DIRS:
                dst_dir = pdir / dname
                src_dir = snap_dir / dname
                if dst_dir.exists():
                    shutil.rmtree(dst_dir)
                if dname in snapshot.included_dirs and src_dir.is_dir():
                    shutil.copytree(src_dir, dst_dir)

            # 按不可变内容引用恢复 assets/src/*
            assets_src_dir = pdir / "assets" / "src"
            if assets_src_dir.exists():
                shutil.rmtree(assets_src_dir)
            assets_src_dir.mkdir(parents=True, exist_ok=True)
            blobs_dir = self._blobs_dir(project_id)
            for rel_path, digest in snapshot.asset_blobs.items():
                blob_file = blobs_dir / digest
                if blob_file.is_file():
                    target = (pdir / rel_path).resolve()
                    if str(target).startswith(str(assets_src_dir.resolve())):
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(blob_file, target)

        # 清理不属于该版本的过期派生输出（如旧 final.mp4 / draft.mp4）
        for rel_out in _DERIVED_OUTPUT_PATHS:
            out_path = pdir / rel_out
            if out_path.is_dir():
                shutil.rmtree(out_path)
            elif out_path.is_file():
                out_path.unlink(missing_ok=True)

        # 恢复项目元信息（保留递增的 revision）
        meta_updates: dict[str, Any] = {}
        if snapshot.project_meta:
            for k in ("title", "style_id", "workflow_mode", "aspect_ratio", "lang", "voice", "bgm", "duration_sec"):
                if k in snapshot.project_meta:
                    meta_updates[k] = snapshot.project_meta[k]
        self.update_project(project_id, **meta_updates)
        return snapshot

    # ------------------------------------------------------------------
    # 基础图片资产管理与“图-镜绑定”
    # ------------------------------------------------------------------

    def _assets_meta_path(self, project_id: str) -> Path:
        """返回项目基础图片元数据文件路径。"""
        return self.project_dir(project_id) / "assets_meta.json"

    def _write_assets_meta(self, project_id: str, assets: list[BaseImageAsset]) -> None:
        """持久化基础图片元数据列表。"""
        meta_path = self._assets_meta_path(project_id)
        meta_path.write_text(
            json.dumps([a.model_dump() for a in assets], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def list_assets(self, project_id: str) -> list[BaseImageAsset]:
        """列出项目已导入的全部基础图片资产。"""
        meta_path = self._assets_meta_path(project_id)
        if not meta_path.is_file():
            return []
        try:
            raw = json.loads(meta_path.read_text(encoding="utf-8"))
            return [BaseImageAsset.model_validate(item) for item in raw]
        except Exception:
            return []

    def add_asset(
        self,
        project_id: str,
        *,
        filename: str,
        raw_bytes: bytes,
        caption: str = "",
        bound_shot_ids: list[str] | None = None,
    ) -> BaseImageAsset:
        """保存用户上传的基础图片到 assets/src/ 并写入 assets_meta.json。"""
        pdir = self.project_dir(project_id)
        if not (pdir / "project.json").is_file():
            raise FileNotFoundError(f"找不到代码视频项目：{project_id}")

        orig = Path(filename).name
        stem = re.sub(r"[^a-zA-Z0-9_\-\u4e00-\u9fff]+", "_", Path(orig).stem).strip("_") or "image"
        suffix = Path(orig).suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            raise ValueError(f"不支持的图片格式：{suffix or '未知'}（仅支持 png/jpg/jpeg/webp/gif）")

        src_dir = pdir / "assets" / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        safe_name = f"{stem}_{uuid.uuid4().hex[:6]}{suffix}"
        target = src_dir / safe_name
        target.write_bytes(raw_bytes)

        width, height = 0, 0
        try:
            from PIL import Image
            with Image.open(target) as im:
                width, height = im.size
        except Exception:
            pass

        asset = BaseImageAsset(
            asset_id=f"img_{uuid.uuid4().hex[:8]}",
            filename=safe_name,
            rel_path=f"assets/src/{safe_name}",
            caption=caption.strip(),
            bound_shot_ids=[s.strip() for s in (bound_shot_ids or []) if s.strip()],
            width=width,
            height=height,
            created_at=_now_iso(),
        )
        assets = self.list_assets(project_id)
        assets.insert(0, asset)
        self._write_assets_meta(project_id, assets)
        self.update_project(project_id)
        return asset

    def update_asset(
        self,
        project_id: str,
        asset_id: str,
        *,
        caption: str | None = None,
        bound_shot_ids: list[str] | None = None,
    ) -> BaseImageAsset:
        """更新基础图片的说明文字或绑定的镜头 ID 列表。"""
        assets = self.list_assets(project_id)
        updated_item: BaseImageAsset | None = None
        for idx, item in enumerate(assets):
            if item.asset_id == asset_id:
                data = item.model_dump()
                if caption is not None:
                    data["caption"] = caption.strip()
                if bound_shot_ids is not None:
                    data["bound_shot_ids"] = [s.strip() for s in bound_shot_ids if s.strip()]
                updated_item = BaseImageAsset.model_validate(data)
                assets[idx] = updated_item
                break
        if updated_item is None:
            raise FileNotFoundError(f"找不到基础图片资产：{asset_id}")
        self._write_assets_meta(project_id, assets)
        self.update_project(project_id)
        return updated_item

    def delete_asset(self, project_id: str, asset_id: str) -> bool:
        """删除指定基础图片文件及其元数据记录。"""
        pdir = self.project_dir(project_id)
        assets = self.list_assets(project_id)
        kept: list[BaseImageAsset] = []
        removed: BaseImageAsset | None = None
        for item in assets:
            if item.asset_id == asset_id:
                removed = item
            else:
                kept.append(item)
        if removed is None:
            return False
        fpath = (pdir / removed.rel_path).resolve()
        if fpath.is_file():
            fpath.unlink(missing_ok=True)
        self._write_assets_meta(project_id, kept)
        self.update_project(project_id)
        return True
