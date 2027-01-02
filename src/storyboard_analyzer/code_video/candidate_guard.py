"""代码视频候选隔离、范围越权阻断与原子提交守卫模块（P0-03）。

职责边界：
- 显式区分 `scope`（`current` / `selected` / `all`），空 `selected` 直接报错，绝不静默扩大到全片；
- 服务端按 `@shot:start id=<id>` ~ `@shot:end id=<id>` 锚点白名单合并候选 HTML，
  检测并阻断模型对未选中镜头或公共区域的越权修改；
- 提供基于项目 revision 的乐观并发锁校验（冲突抛出 RevisionConflictError -> HTTP 409）；
- 提供旧快照回滚时的 `motion_plan.json` 残留清理，确保回滚后 HTML / 计划 / 版本严格一致。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Literal

from .motion_plan import MOTION_PLAN_FILENAME

EditScope = Literal["current", "selected", "all"]

_ANCHOR_BLOCK_RE = re.compile(
    r"(//\s*@shot:start\s+id=([A-Za-z0-9_\-]+)[^\n]*\n)(.*?)(//\s*@shot:end\s+id=\2[^\n]*)",
    re.DOTALL,
)


class ScopeViolationError(ValueError):
    """服务端检测到作用域为空或越权修改未选中区域时抛出。"""


class RevisionConflictError(RuntimeError):
    """并发写入时基线 revision 过期冲突（对应 HTTP 409）。"""


def compute_project_revision(project_dir: Path) -> str:
    """基于项目核心产物（index.html / motion_plan.json / timeline.json）计算轻量确定性 revision。"""
    h = hashlib.sha256()
    for fname in ("index.html", MOTION_PLAN_FILENAME, "timeline.json", "script.json"):
        p = project_dir / fname
        h.update(fname.encode("utf-8"))
        if p.is_file():
            h.update(p.read_bytes())
        else:
            h.update(b"<missing>")
    return h.hexdigest()[:16]


def assert_revision_match(project_dir: Path, expected_revision: str | None) -> str:
    """校验项目当前 revision 与请求基线是否一致，不一致则抛出 RevisionConflictError。"""
    current = compute_project_revision(project_dir)
    if expected_revision and expected_revision.strip() != current:
        raise RevisionConflictError(
            f"项目已被其他操作更新（期望版本 {expected_revision}，当前版本 {current}），请刷新后重试"
        )
    return current


def validate_edit_scope(
    scope: EditScope,
    *,
    current_shot_id: str = "",
    selected_shot_ids: list[str] | None = None,
) -> list[str] | None:
    """校验编辑作用域并返回允许修改的镜头白名单（None 表示允许全片）。"""
    if scope == "all":
        return None
    if scope == "current":
        sid = (current_shot_id or "").strip()
        if not sid:
            raise ScopeViolationError("作用域为 current 时必须指定有效的当前镜头 shot_id")
        return [sid]
    if scope == "selected":
        sids = [s.strip() for s in (selected_shot_ids or []) if str(s).strip()]
        if not sids:
            raise ScopeViolationError("作用域为 selected 时选中镜头列表不能为空，禁止自动扩大到全片")
        return list(dict.fromkeys(sids))
    raise ScopeViolationError(f"不支持的编辑作用域：{scope}")


def extract_shot_blocks(html: str) -> dict[str, tuple[int, int, str]]:
    """提取 HTML 中所有成对 @shot 锚点块：{shot_id: (start_idx, end_idx, full_block)}。"""
    blocks: dict[str, tuple[int, int, str]] = {}
    for m in _ANCHOR_BLOCK_RE.finditer(html):
        sid = m.group(2)
        if sid in blocks:
            raise ScopeViolationError(f"检测到重复的 @shot 锚点 ID：{sid}")
        blocks[sid] = (m.start(), m.end(), m.group(0))
    return blocks


def merge_scoped_candidate_html(
    base_html: str,
    candidate_html: str,
    allowed_shot_ids: list[str],
    *,
    strict_reject_unauthorized: bool = True,
) -> dict[str, Any]:
    """服务端白名单合并：仅允许更新 allowed_shot_ids 对应的锚点块，严格保护未选中区域。

    若 strict_reject_unauthorized=True 且 candidate_html 试图篡改未选中镜头或公共区，
    直接抛出 ScopeViolationError 阻断越权。
    """
    if not allowed_shot_ids:
        raise ScopeViolationError("允许修改的镜头白名单不能为空")

    base_blocks = extract_shot_blocks(base_html)
    cand_blocks = extract_shot_blocks(candidate_html)

    missing_in_base = [sid for sid in allowed_shot_ids if sid not in base_blocks]
    if missing_in_base:
        raise ScopeViolationError(f"原工程缺少可局改的 @shot 锚点：{', '.join(missing_in_base)}")

    missing_in_cand = [sid for sid in allowed_shot_ids if sid not in cand_blocks]
    if missing_in_cand:
        raise ScopeViolationError(f"候选代码缺少目标镜头锚点：{', '.join(missing_in_cand)}")

    allowed_set = set(allowed_shot_ids)
    unauthorized_shots: list[str] = []
    for sid, (_, _, base_blk) in base_blocks.items():
        if sid in allowed_set:
            continue
        cand_entry = cand_blocks.get(sid)
        if cand_entry is None or cand_entry[2] != base_blk:
            unauthorized_shots.append(sid)

    # 检测公共骨架（剔除所有 @shot 块后）是否被篡改
    base_skeleton = _ANCHOR_BLOCK_RE.sub(lambda m: f"@@SHOT:{m.group(2)}@@", base_html)
    cand_skeleton = _ANCHOR_BLOCK_RE.sub(lambda m: f"@@SHOT:{m.group(2)}@@", candidate_html)
    skeleton_modified = base_skeleton != cand_skeleton

    if strict_reject_unauthorized and (unauthorized_shots or skeleton_modified):
        reasons = []
        if unauthorized_shots:
            reasons.append(f"试图修改未选中镜头：{', '.join(unauthorized_shots)}")
        if skeleton_modified:
            reasons.append("试图修改公共初始化/头部/非锚点区域")
        raise ScopeViolationError("服务端已阻断越权修改：" + "；".join(reasons))

    # 仅将白名单内的锚点块精确替换回 base_html，保证其余区域逐字节一致
    merged = base_html
    # 按偏移倒序替换，避免索引漂移
    replacements = sorted(
        [(base_blocks[sid][0], base_blocks[sid][1], cand_blocks[sid][2], sid) for sid in allowed_shot_ids],
        key=lambda x: x[0],
        reverse=True,
    )
    changed_shots: list[str] = []
    for start_i, end_i, new_blk, sid in replacements:
        if merged[start_i:end_i] != new_blk:
            changed_shots.append(sid)
        merged = merged[:start_i] + new_blk + merged[end_i:]

    return {
        "merged_html": merged,
        "changed_shots": list(reversed(changed_shots)),
        "unauthorized_shots": unauthorized_shots,
        "skeleton_modified": skeleton_modified,
    }


def cleanup_motion_plan_on_legacy_rollback(project_dir: Path, snapshot_dir: Path) -> bool:
    """回滚旧快照时，若快照不含 motion_plan.json，则清除当前工程中的残留 motion_plan.json。"""
    snap_plan = snapshot_dir / MOTION_PLAN_FILENAME
    cur_plan = project_dir / MOTION_PLAN_FILENAME
    if not snap_plan.is_file() and cur_plan.is_file():
        cur_plan.unlink()
        return True
    return False
