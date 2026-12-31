"""代码视频工坊统一候选版校验服务（与 HTTP 无关）。

供初始生成（同步/SSE）、外部回填、局改、全局修复与主动检查共用，
统一处理：
1. HTML 完整性与非去重 @shot 锚点结构检查（完整性、唯一性、配对、非空）
2. 解释模式有效时间轴检查（拒绝空时间轴或未替换的 l1 占位）
3. 外部 render.mjs --check 进程状态、退出码、结构化错误/警告与可重试分类
"""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path
from typing import Any, Callable

from .runner import load_timeline, run_check
from .schemas import AspectRatio, CheckResult, LintIssue, RetryCategory


_START_TAG_RE = re.compile(r"//\s*@shot:start\s+id=([a-zA-Z0-9_-]+)")
_END_TAG_RE = re.compile(r"//\s*@shot:end\s+id=([a-zA-Z0-9_-]+)")
_BLOCK_RE = re.compile(
    r"//\s*@shot:start\s+id=(?P<id>[a-zA-Z0-9_-]+)[ \t]*\n(?P<body>[\s\S]*?)//\s*@shot:end\s+id=(?P=id)",
    re.MULTILINE,
)

_ENV_ERROR_HINTS = (
    "CHROME",
    "CHROMIUM",
    "ENOENT",
    "ECONNREFUSED",
    "ERR_CONNECTION",
    "NODE_NOT_FOUND",
    "TIMEOUT",
    "超时",
    "未找到",
    "找不到",
    "权限",
    "Permission denied",
    "crashed",
)


def _sanitize_summary(raw: str, max_len: int = 240) -> str:
    text = re.sub(r"\s+", " ", (raw or "").strip())
    # 脱敏常见 key/token
    text = re.sub(r"(?i)(sk-[a-zA-Z0-9_-]{8,}|Bearer\s+[a-zA-Z0-9._-]{8,})", "[REDACTED]", text)
    return text[:max_len]


def _classify_process_failure(res: Any) -> RetryCategory:
    combined = f"{getattr(res, 'stderr', '') or ''}\n{getattr(res, 'stdout', '') or ''}"
    for hint in _ENV_ERROR_HINTS:
        if hint.lower() in combined.lower():
            return "environment"
    if getattr(res, "returncode", 0) != 0 and not combined.strip():
        return "environment"
    return "code"


def inspect_html_structure(
    html_text: str,
    *,
    expected_shot_ids: list[str] | None = None,
    workflow_mode: str = "explainer",
) -> tuple[list[str], list[str], bool]:
    """检查 HTML 完整性与 @shot 锚点结构（不依赖去重后的 list_shot_anchors）。

    返回 (blocking_reasons, anchors_in_order, editable_by_segment)。
    """
    reasons: list[str] = []
    text = (html_text or "").strip()
    if not text:
        return ["index.html 内容为空"], [], False

    low = text.lower()
    if ("<html" in low or "<!doctype" in low) and "</html>" not in low:
        reasons.append("HTML 结构不完整或被截断（缺少 </html> 闭合标签）")
    if "<script" in low and "</script>" not in low:
        reasons.append("HTML 中的 <script> 标签未闭合（疑似模型输出截断）")

    starts = _START_TAG_RE.findall(text)
    ends = _END_TAG_RE.findall(text)
    blocks = list(_BLOCK_RE.finditer(text))

    # 1. 检查重复 start / end
    seen_starts: set[str] = set()
    dup_ids: list[str] = []
    for sid in starts:
        if sid in seen_starts and sid not in dup_ids:
            dup_ids.append(sid)
        seen_starts.add(sid)
    if dup_ids:
        reasons.append(f"存在重复的 @shot 锚点：{', '.join(dup_ids)}")

    # 2. 检查起止配对
    if len(starts) != len(ends) or sorted(starts) != sorted(ends):
        reasons.append(f"@shot 起止锚点不配对（start={len(starts)}, end={len(ends)}）")

    # 3. 检查空锚点体
    empty_ids = [m.group("id") for m in blocks if not m.group("body").strip()]
    if empty_ids:
        reasons.append(f"存在空的 @shot 锚点代码块：{', '.join(empty_ids)}")

    # 4. 检查期望镜头 ID 完整性（explainer 模式）
    if expected_shot_ids and workflow_mode != "promo":
        expected_clean = [str(s).strip() for s in expected_shot_ids if str(s).strip()]
        if expected_clean:
            if not starts:
                reasons.append("index.html 缺少 // @shot:start / @shot:end 锚点标记，无法支持分镜校验与局改")
            else:
                missing = [sid for sid in expected_clean if sid not in seen_starts]
                if missing:
                    reasons.append(f"index.html 缺少镜头锚点：{', '.join(missing[:8])}")

    editable = bool(starts) and not dup_ids and (len(starts) == len(ends))
    return reasons, starts, editable


def _invoke_checker(
    checker: Callable[..., tuple[Any, list[LintIssue]]],
    project_dir: Path,
    *,
    aspect: AspectRatio,
    offline: bool,
) -> tuple[Any, list[LintIssue]]:
    """兼容旧单参 check_fn(pdir) 与新多参 check_fn(pdir, aspect=..., offline=...)。"""
    sig = inspect.signature(checker)
    params = list(sig.parameters.values())
    has_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
    if has_kwargs or ("aspect" in sig.parameters and "offline" in sig.parameters):
        return checker(project_dir, aspect=aspect, offline=offline)
    if "aspect" in sig.parameters:
        return checker(project_dir, aspect=aspect)
    return checker(project_dir)


def validate_project_candidate(
    project_dir: Path,
    *,
    aspect: AspectRatio = "16:9",
    offline: bool = False,
    workflow_mode: str = "explainer",
    expected_shot_ids: list[str] | None = None,
    check_fn: Callable[..., tuple[Any, list[LintIssue]]] | None = None,
    require_timeline: bool = True,
) -> CheckResult:
    """对项目候选版执行统一质检，返回结构化 CheckResult。"""
    pdir = project_dir.resolve()
    index_path = pdir / "index.html"
    if not index_path.is_file():
        return CheckResult(
            ok=False,
            status="failed",
            aspect=aspect,
            offline=offline,
            process_ok=False,
            returncode=1,
            blocking_reasons=["缺少核心文件 index.html"],
            retry_category="structure",
            summary="缺少 index.html",
            editable_by_segment=False,
        )

    html_text = index_path.read_text(encoding="utf-8", errors="ignore")

    # 若未显式传入 expected_shot_ids，从 script.json 读取
    if expected_shot_ids is None and workflow_mode != "promo":
        sj_path = pdir / "script.json"
        if sj_path.is_file():
            try:
                sj = json.loads(sj_path.read_text(encoding="utf-8"))
                expected_shot_ids = [str(l.get("id") or "").strip() for l in (sj.get("lines") or []) if l.get("id")]
            except Exception:
                expected_shot_ids = []

    struct_reasons, anchors_found, editable = inspect_html_structure(
        html_text,
        expected_shot_ids=expected_shot_ids,
        workflow_mode=workflow_mode,
    )

    # 解释模式校验有效时间轴（拒绝空时间轴或 l1 占位）
    if require_timeline and workflow_mode != "promo":
        tl = load_timeline(pdir)
        tl_lines = tl.get("lines") or []
        if not tl_lines or float(tl.get("duration") or 0.0) <= 0:
            struct_reasons.append("缺少有效时间轴 timeline.json（请先完成配音合成）")

    # 若结构已有阻断错误，仍可决定是否跳过外部进程或合并结果；直接阻断并归类为 structure/code
    if struct_reasons:
        struct_issues = [
            LintIssue(level="error", time_label="结构检查", message=msg)
            for msg in struct_reasons
        ]
        return CheckResult(
            ok=False,
            status="failed",
            aspect=aspect,
            offline=offline,
            process_ok=True,
            returncode=0,
            errors=struct_issues,
            warnings=[],
            blocking_reasons=struct_reasons,
            retry_category="structure",
            summary=_sanitize_summary("；".join(struct_reasons)),
            anchors_found=anchors_found,
            editable_by_segment=editable,
        )

    checker = check_fn or run_check
    try:
        res, raw_issues = _invoke_checker(checker, pdir, aspect=aspect, offline=offline)
    except Exception as exc:
        msg = f"质检进程启动异常：{_sanitize_summary(str(exc))}"
        return CheckResult(
            ok=False,
            status="failed",
            aspect=aspect,
            offline=offline,
            process_ok=False,
            returncode=1,
            errors=[LintIssue(level="error", time_label="运行环境", message=msg)],
            blocking_reasons=[msg],
            retry_category="environment",
            summary=msg,
            anchors_found=anchors_found,
            editable_by_segment=editable,
        )

    errors = [i for i in (raw_issues or []) if i.level == "error"]
    warnings = [i for i in (raw_issues or []) if i.level == "warning"]
    proc_ok = bool(getattr(res, "ok", True)) if res is not None else True
    returncode = int(getattr(res, "returncode", 0)) if res is not None else 0

    blocking_reasons: list[str] = [f"{i.time_label} {i.message}".strip() for i in errors]
    retry_cat: RetryCategory = "none"

    if not proc_ok or returncode != 0:
        detail = _sanitize_summary(
            (getattr(res, "stderr", "") or getattr(res, "stdout", "") or f"进程异常退出（code={returncode}）")
        )
        if not errors:
            err_issue = LintIssue(level="error", time_label="质检进程", message=f"自动质检异常退出：{detail}")
            errors.append(err_issue)
            blocking_reasons.append(err_issue.message)
        retry_cat = _classify_process_failure(res)
    elif errors:
        retry_cat = "code"

    passed = proc_ok and returncode == 0 and not errors
    return CheckResult(
        ok=passed,
        status="check_passed" if passed else "failed",
        aspect=aspect,
        offline=offline,
        process_ok=proc_ok,
        returncode=returncode,
        errors=errors,
        warnings=warnings,
        blocking_reasons=blocking_reasons,
        retry_category=retry_cat,
        summary="自动质检通过" if passed else _sanitize_summary("；".join(blocking_reasons)),
        anchors_found=anchors_found,
        editable_by_segment=editable,
    )
