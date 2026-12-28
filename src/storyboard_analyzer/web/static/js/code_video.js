/**
 * FrameMind 代码视频工坊（Code Video Studio）前端模块
 * 负责环境探测、全量 49 套风格搜索、纯文案导入、基础图片上传与图-镜绑定、
 * iframe 实时预览、TTS 合成、AI 代码生成/局部微创修复、Lint 定位与版本回滚。
 */

(function () {
  const state = {
    styles: [],
    projects: [],
    currentProjectId: "",
    currentProject: null,
    shots: [],
    assets: [],
    snapshots: [],
    lintIssues: [],
    selectedShotId: "",
    aspect: "16:9",
    lastRuntimeError: "",
    initialized: false,
  };

  function _showRuntimeError(msg) {
    const clean = String(msg || "").trim();
    if (!clean) return;
    // 多条报错去重拼接，避免刷屏
    if (state.lastRuntimeError && state.lastRuntimeError.includes(clean)) return;
    state.lastRuntimeError = state.lastRuntimeError ? `${state.lastRuntimeError}\n${clean}` : clean;
    const banner = document.getElementById("cvRuntimeErrorBanner");
    const textEl = document.getElementById("cvRuntimeErrorText");
    if (textEl) textEl.textContent = state.lastRuntimeError;
    if (banner) banner.style.display = "flex";
  }

  function cvDismissRuntimeError() {
    state.lastRuntimeError = "";
    const banner = document.getElementById("cvRuntimeErrorBanner");
    const textEl = document.getElementById("cvRuntimeErrorText");
    if (textEl) textEl.textContent = "";
    if (banner) banner.style.display = "none";
  }

  function _toggleRenderForceBar(show) {
    const bar = document.getElementById("cvRenderForceBar");
    if (bar) bar.style.display = show ? "flex" : "none";
  }

  // 监听同源预览 iframe 探针上报的运行时报错
  window.addEventListener("message", (event) => {
    if (event.origin !== window.location.origin) return;
    const data = event.data;
    if (data && data.type === "cv_runtime_error" && data.message) {
      _showRuntimeError(data.message);
    }
  });

  function _setStatus(msg) {
    const el = document.getElementById("cvStatusLine");
    if (el) el.textContent = msg;
  }

  async function _api(url, options = {}) {
    const resp = await fetch(url, options);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || `请求失败（HTTP ${resp.status}）`);
    }
    return data;
  }

  async function cvInit() {
    if (state.initialized) return;
    state.initialized = true;
    await Promise.all([cvLoadEnv(), cvLoadStyles(), cvLoadProjects()]);
  }

  async function cvLoadEnv() {
    const badge = document.getElementById("cvEnvBadge");
    if (!badge) return;
    try {
      const env = await _api("/api/code-video/env");
      badge.textContent = env.ready ? "● 引擎就绪" : "⚠ 缺少依赖";
      badge.style.color = env.ready ? "var(--ok)" : "var(--danger)";
      badge.title = env.summary || "";
    } catch (err) {
      badge.textContent = "⚠ 引擎检测失败";
      badge.title = err.message;
    }
  }

  async function cvLoadStyles() {
    try {
      const data = await _api("/api/code-video/styles");
      state.styles = data.styles || [];
      cvRenderStyles();
    } catch (err) {
      _setStatus(`加载风格列表失败：${err.message}`);
    }
  }

  function cvRenderStyles() {
    const grid = document.getElementById("cvStyleGrid");
    const countEl = document.getElementById("cvStyleCount");
    if (!grid) return;
    const kw = (document.getElementById("cvStyleSearch")?.value || "").trim().toLowerCase();
    const list = kw
      ? state.styles.filter(
          (s) =>
            s.id.toLowerCase().includes(kw) ||
            (s.name_zh || "").toLowerCase().includes(kw) ||
            (s.summary || "").toLowerCase().includes(kw) ||
            (s.category || "").toLowerCase().includes(kw)
        )
      : state.styles;

    if (countEl) countEl.textContent = `${list.length} / ${state.styles.length} 套`;
    const activeStyle = state.currentProject?.style_id || "whiteboard";
    grid.innerHTML = list
      .map((s) => {
        const active = s.id === activeStyle;
        return `<div onclick="cvSwitchStyle('${s.id}')" style="padding:7px 8px;border-radius:8px;border:1px solid ${
          active ? "var(--accent)" : "var(--border)"
        };background:${active ? "rgba(200,169,126,0.14)" : "var(--bg)"};cursor:pointer;">
          <div style="font-size:12px;font-weight:600;color:var(--ink);">${s.name_zh}</div>
          <div style="font-size:10.5px;color:var(--ink-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${s.id} · ${s.category}</div>
        </div>`;
      })
      .join("");
  }

  async function cvLoadProjects() {
    try {
      const data = await _api("/api/code-video/projects");
      state.projects = data.projects || [];
      const sel = document.getElementById("cvProjectSelect");
      if (sel) {
        sel.innerHTML =
          `<option value="">请选择或新建项目...</option>` +
          state.projects
            .map(
              (p) =>
                `<option value="${p.project_id}" ${
                  p.project_id === state.currentProjectId ? "selected" : ""
                }>${p.title} (${p.style_id})</option>`
            )
            .join("");
      }
      if (!state.currentProjectId && state.projects.length > 0) {
        await cvSelectProject(state.projects[0].project_id);
      }
    } catch (err) {
      _setStatus(`加载项目列表失败：${err.message}`);
    }
  }

  async function cvSelectProject(projectId) {
    if (!projectId) return;
    state.currentProjectId = projectId;
    try {
      const data = await _api(`/api/code-video/projects/${projectId}`);
      state.currentProject = data.project;
      state.shots = data.shots || [];
      state.assets = data.assets || [];
      state.snapshots = data.snapshots || [];
      state.selectedShotId = state.shots[0]?.shot_id || "";
      cvRenderStyles();
      cvRenderAssets();
      cvRenderShots();
      cvRenderSnapshots();
      cvRefreshPreview();
      _setStatus(`已加载项目《${state.currentProject.title}》（${state.shots.length} 镜）`);
    } catch (err) {
      _setStatus(`加载项目失败：${err.message}`);
    }
  }

  function cvRenderAssets() {
    const grid = document.getElementById("cvAssetGrid");
    if (!grid) return;
    if (!state.assets.length) {
      grid.innerHTML = `<div style="grid-column:1/-1;font-size:11.5px;color:var(--ink-muted);padding:6px 0;">暂无基础图片，点击右上角「+ 上传图片」导入。</div>`;
      return;
    }
    const pid = state.currentProjectId;
    const curShot = state.selectedShotId;
    grid.innerHTML = state.assets
      .map((a) => {
        const bound = curShot && (a.bound_shot_ids || []).includes(curShot);
        const imgUrl = `/api/code-video/projects/${pid}/files/${a.rel_path}`;
        return `<div onclick="cvToggleAssetBind('${a.asset_id}')" title="点击绑定/解绑到当前镜头 ${curShot}" style="position:relative;border-radius:7px;overflow:hidden;border:1px solid ${
          bound ? "var(--accent)" : "var(--border)"
        };cursor:pointer;aspect-ratio:16/10;background:var(--bg);">
          <img src="${imgUrl}" alt="${a.filename}" style="width:100%;height:100%;object-fit:cover;display:block;" />
          <span style="position:absolute;left:0;right:0;bottom:0;background:rgba(0,0,0,0.72);color:#fff;font-size:10px;padding:1px 4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${
            bound ? "✓ " : ""
          }${a.filename}</span>
        </div>`;
      })
      .join("");
  }

  function cvRenderShots() {
    const list = document.getElementById("cvShotList");
    const cnt = document.getElementById("cvShotCount");
    if (cnt) cnt.textContent = `${state.shots.length} 镜`;
    if (!list) return;
    list.innerHTML = state.shots
      .map((s) => {
        const active = s.shot_id === state.selectedShotId;
        return `<div onclick="cvSelectShot('${s.shot_id}')" style="padding:8px 10px;border-radius:8px;border:1px solid ${
          active ? "var(--accent)" : "var(--border)"
        };background:${active ? "rgba(200,169,126,0.12)" : "var(--bg)"};cursor:pointer;">
          <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--ink-muted);margin-bottom:3px;">
            <span class="mono" style="color:var(--accent);font-weight:600;">${s.shot_id}</span>
            <span>${s.start_sec.toFixed(1)}s – ${s.end_sec.toFixed(1)}s</span>
          </div>
          <div style="font-size:12px;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${
            s.dialogue || "（静默画面）"
          }</div>
        </div>`;
      })
      .join("");
    cvSyncLockedShotBanner();
  }

  function cvSyncLockedShotBanner() {
    const banner = document.getElementById("cvLockedShotBanner");
    const dlg = document.getElementById("cvPatchDialogue");
    const shot = state.shots.find((s) => s.shot_id === state.selectedShotId);
    if (!banner) return;
    if (!shot) {
      banner.textContent = "请点击左侧任意镜头以锁定修复片段";
      if (dlg) dlg.value = "";
      return;
    }
    banner.textContent = `已锁定片段：${shot.shot_id}（${shot.start_sec.toFixed(1)}s – ${shot.end_sec.toFixed(1)}s）`;
    if (dlg) dlg.value = shot.dialogue || "";
  }

  function cvSelectShot(shotId) {
    state.selectedShotId = shotId;
    cvRenderShots();
    cvRenderAssets();
  }

  function cvSetAspect(ratio) {
    state.aspect = ratio;
    const iframe = document.getElementById("cvPreviewIframe");
    if (iframe) {
      if (ratio === "9:16") {
        iframe.style.width = "260px";
        iframe.style.aspectRatio = "9 / 16";
      } else if (ratio === "1:1") {
        iframe.style.width = "400px";
        iframe.style.aspectRatio = "1 / 1";
      } else {
        iframe.style.width = "100%";
        iframe.style.aspectRatio = "16 / 9";
      }
    }
    cvRefreshPreview();
  }

  function cvRefreshPreview() {
    const iframe = document.getElementById("cvPreviewIframe");
    if (!iframe || !state.currentProjectId) return;
    cvDismissRuntimeError();
    const ts = Date.now();
    iframe.src = `/api/code-video/projects/${state.currentProjectId}/files/index.html?aspect=${encodeURIComponent(
      state.aspect
    )}&preview=1&_t=${ts}`;
  }

  function cvOpenCopyModal() {
    const m = document.getElementById("cvCopyModal");
    if (m) m.style.display = "flex";
  }

  function cvCloseCopyModal() {
    const m = document.getElementById("cvCopyModal");
    if (m) m.style.display = "none";
  }

  function cvOpenGuideModal() {
    const m = document.getElementById("cvGuideModal");
    if (m) m.style.display = "flex";
  }

  function cvCloseGuideModal() {
    const m = document.getElementById("cvGuideModal");
    if (m) m.style.display = "none";
  }

  async function cvSubmitRawCopy() {
    const title = (document.getElementById("cvCopyTitle")?.value || "").trim();
    const raw_text = (document.getElementById("cvCopyText")?.value || "").trim();
    if (!raw_text) {
      _setStatus("请先粘贴文案内容");
      return;
    }
    _setStatus("正在拆镜并初始化代码视频工程...");
    try {
      const style_id = state.currentProject?.style_id || "whiteboard";
      const data = await _api("/api/code-video/projects/import-copy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, raw_text, style_id }),
      });
      cvCloseCopyModal();
      state.currentProjectId = data.project.project_id;
      await cvLoadProjects();
      await cvSelectProject(data.project.project_id);
      _setStatus(`导入成功！已自动拆分为 ${data.shots.length} 个镜头。`);
    } catch (err) {
      _setStatus(`导入文案失败：${err.message}`);
    }
  }

  async function cvSwitchStyle(styleId) {
    if (!state.currentProjectId) {
      _setStatus(`已预选风格 ${styleId}，请先导入文案创建项目。`);
      return;
    }
    try {
      const data = await _api(`/api/code-video/projects/${state.currentProjectId}/style`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ style_id: styleId }),
      });
      state.currentProject = data.project;
      cvRenderStyles();
      _setStatus(`已切换风格为 ${styleId}，可点击「AI 生成代码」按新风格重绘。`);
    } catch (err) {
      _setStatus(`切换风格失败：${err.message}`);
    }
  }

  async function cvUploadAssets(inputEl) {
    if (!state.currentProjectId) {
      _setStatus("请先创建或选择一个项目再上传基础图片");
      return;
    }
    const files = Array.from(inputEl.files || []);
    if (!files.length) return;
    _setStatus(`正在上传并预处理 ${files.length} 张基础图片...`);
    try {
      for (const f of files) {
        const fd = new FormData();
        fd.append("file", f);
        if (state.selectedShotId) fd.append("bound_shot_ids", state.selectedShotId);
        await _api(`/api/code-video/projects/${state.currentProjectId}/assets`, {
          method: "POST",
          body: fd,
        });
      }
      await cvSelectProject(state.currentProjectId);
      _setStatus(`已导入 ${files.length} 张基础图片并生成 assets/manifest.js`);
    } catch (err) {
      _setStatus(`上传图片失败：${err.message}`);
    } finally {
      inputEl.value = "";
    }
  }

  async function cvToggleAssetBind(assetId) {
    if (!state.currentProjectId || !state.selectedShotId) return;
    const asset = state.assets.find((a) => a.asset_id === assetId);
    if (!asset) return;
    const set = new Set(asset.bound_shot_ids || []);
    if (set.has(state.selectedShotId)) set.delete(state.selectedShotId);
    else set.add(state.selectedShotId);
    try {
      await _api(`/api/code-video/projects/${state.currentProjectId}/assets/${assetId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bound_shot_ids: Array.from(set) }),
      });
      await cvSelectProject(state.currentProjectId);
    } catch (err) {
      _setStatus(`更新图片绑定失败：${err.message}`);
    }
  }

  async function cvRunTts() {
    if (!state.currentProjectId) return;
    _setStatus("正在合成旁白语音与词级时间轴...");
    try {
      const data = await _api(`/api/code-video/projects/${state.currentProjectId}/tts`, { method: "POST" });
      state.shots = data.shots || [];
      cvRenderShots();
      cvRefreshPreview();
      _setStatus(`配音合成完成，总时长 ${(data.timeline?.duration || 0).toFixed(1)}s`);
    } catch (err) {
      _setStatus(`配音合成失败：${err.message}`);
    }
  }

  async function cvGenerateCode(mode) {
    if (!state.currentProjectId) return;
    _setStatus(mode === "api" ? "正在调用 AI 生成代码视频..." : "正在打包零 API Prompt...");
    try {
      const data = await _api(`/api/code-video/projects/${state.currentProjectId}/generate-code`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode }),
      });
      if (mode === "export_prompt") {
        await navigator.clipboard.writeText(data.prompt || "").catch(() => {});
        _setStatus("零 API Prompt 已复制到剪贴板，可粘贴到 Google AI Studio 生成代码。");
      } else {
        await cvSelectProject(state.currentProjectId);
        _setStatus("AI 初始视频代码生成完成，画布已刷新！");
      }
    } catch (err) {
      _setStatus(`生成失败：${err.message}`);
    }
  }

  function cvSwitchRightTab(tab) {
    document.getElementById("cvRightPatchPane").style.display = tab === "patch" ? "block" : "none";
    document.getElementById("cvRightLintPane").style.display = tab === "lint" ? "block" : "none";
    document.getElementById("cvRightSnapsPane").style.display = tab === "snaps" ? "block" : "none";
  }

  async function cvApplySegmentPatch() {
    if (!state.currentProjectId || !state.selectedShotId) {
      _setStatus("请先在左侧点击锁定一个镜头片段");
      return;
    }
    const instruction = (document.getElementById("cvPatchInstruction")?.value || "").trim();
    const new_dialogue = document.getElementById("cvPatchDialogue")?.value;
    _setStatus(`正在对 ${state.selectedShotId} 执行 AI 局部微创修复与 --check 自愈...`);
    try {
      const res = await _api(`/api/code-video/projects/${state.currentProjectId}/patch-segment`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          shot_id: state.selectedShotId,
          instruction,
          new_dialogue,
          auto_check: true,
          max_retries: 2,
        }),
      });
      state.shots = res.shots || state.shots;
      state.snapshots = res.snapshots || state.snapshots;
      state.lintIssues = res.lint_issues || [];
      cvRenderShots();
      cvRenderLint();
      cvRenderSnapshots();
      cvRefreshPreview();
      _setStatus(
        res.ok
          ? `✓ ${state.selectedShotId} 局部修复通过（共 ${res.attempts} 轮），已自动保存快照 ${res.snapshot_id}`
          : `⚠ 修复完成但仍有 ${res.remaining_errors} 个错误，可查看 Lint 面板或一键回滚`
      );
    } catch (err) {
      _setStatus(`局部修复失败：${err.message}`);
    }
  }

  async function cvRunCheck() {
    if (!state.currentProjectId) return;
    _setStatus("正在运行 render.mjs --check 自动质检...");
    try {
      const data = await _api(`/api/code-video/projects/${state.currentProjectId}/check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ aspect: state.aspect }),
      });
      state.lintIssues = data.issues || [];
      cvRenderLint();
      cvSwitchRightTab("lint");
      _setStatus(`质检完成：${data.error_count} 个错误，${data.warning_count} 条提醒`);
    } catch (err) {
      _setStatus(`质检失败：${err.message}`);
    }
  }

  function cvRenderLint() {
    const box = document.getElementById("cvRightLintPane");
    if (!box) return;
    if (!state.lintIssues.length) {
      box.innerHTML = `<div style="padding:10px;border-radius:8px;border:1px solid var(--ok);color:var(--ok);font-size:12px;">✓ 当前无 Lint 问题！</div>`;
      return;
    }
    const actionBar = `<div style="display:flex;gap:6px;margin-bottom:8px;flex-wrap:wrap;">
      <button type="button" class="primary-btn" style="flex:1;padding:6px 10px;font-size:12px;" onclick="cvFixRuntimeError('check')">✨ 一键 AI 修复全部质检错误</button>
      <button type="button" class="ghost-btn" style="padding:6px 9px;font-size:12px;" onclick="cvOpenSourceModal()">📝 源码</button>
    </div>`;
    box.innerHTML =
      actionBar +
      state.lintIssues
        .map(
          (i) => `<div style="padding:8px 10px;border-radius:8px;border:1px solid var(--border);margin-bottom:6px;background:var(--bg);font-size:12px;">
        <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
          <span style="color:${i.level === "error" ? "var(--danger)" : "var(--accent)"};font-weight:600;">${i.level.toUpperCase()} · ${i.time_label || ""}</span>
          ${i.shot_id ? `<button type="button" class="ghost-btn" style="padding:2px 6px;font-size:11px;" onclick="cvJumpToShot('${i.shot_id}')">定位修复</button>` : ""}
        </div>
        <div style="color:var(--ink);">${i.message}</div>
      </div>`
        )
        .join("");
  }

  async function cvFixRuntimeError(mode) {
    if (!state.currentProjectId) return;
    _toggleRenderForceBar(false);
    const label = mode === "runtime" ? "预览运行时报错" : "全部质检错误";
    _setStatus(`正在备份快照并调用 AI 全局修复（${label}），请稍候...`);
    try {
      const data = await _api(`/api/code-video/projects/${state.currentProjectId}/fix-runtime`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          error_message: state.lastRuntimeError || "",
          include_check: true,
          aspect: state.aspect,
        }),
      });
      state.shots = data.shots || state.shots;
      state.snapshots = data.snapshots || state.snapshots;
      state.lintIssues = data.issues || [];
      cvRenderShots();
      cvRenderSnapshots();
      cvRenderLint();
      cvRefreshPreview();
      if (data.remaining_errors === 0) {
        _setStatus(`✓ AI 全局修复完成且质检通过！已自动备份快照 ${data.snapshot_id}，现在可直接导出 MP4。`);
      } else {
        cvSwitchRightTab("lint");
        _setStatus(`⚠ AI 全局修复已写回（快照 ${data.snapshot_id}），仍有 ${data.remaining_errors} 个质检错误，可继续一键修复或强制导出。`);
      }
    } catch (err) {
      _setStatus(`AI 全局修复失败：${err.message}`);
    }
  }

  async function cvOpenSourceModal() {
    if (!state.currentProjectId) {
      _setStatus("请先选择或创建一个代码视频项目");
      return;
    }
    try {
      const data = await _api(`/api/code-video/projects/${state.currentProjectId}/source`);
      const modal = document.getElementById("cvSourceModal");
      const editor = document.getElementById("cvSourceEditor");
      const meta = document.getElementById("cvSourceMeta");
      if (editor) editor.value = data.html_content || "";
      if (meta) meta.textContent = `${data.project_id} · style=${data.style_id}`;
      if (modal) modal.style.display = "flex";
    } catch (err) {
      _setStatus(`读取源码失败：${err.message}`);
    }
  }

  function cvCloseSourceModal() {
    const modal = document.getElementById("cvSourceModal");
    if (modal) modal.style.display = "none";
  }

  async function cvSaveSourceHtml() {
    if (!state.currentProjectId) return;
    const editor = document.getElementById("cvSourceEditor");
    const html_content = (editor?.value || "").trim();
    if (html_content.length < 10) {
      _setStatus("源码内容过短，已取消保存");
      return;
    }
    _setStatus("正在保存源码并校验 <head> 依赖...");
    try {
      const data = await _api(`/api/code-video/projects/${state.currentProjectId}/apply-html`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ html_content, note: "网页源码编辑器手动修改" }),
      });
      state.shots = data.shots || state.shots;
      state.snapshots = data.snapshots || state.snapshots;
      cvRenderShots();
      cvRenderSnapshots();
      cvCloseSourceModal();
      cvRefreshPreview();
      _setStatus("✓ 源码已保存（已自动备份快照并对齐 <head> 依赖），画布已刷新。");
    } catch (err) {
      _setStatus(`保存源码失败：${err.message}`);
    }
  }

  function cvJumpToShot(shotId) {
    cvSelectShot(shotId);
    cvSwitchRightTab("patch");
  }

  function cvRenderSnapshots() {
    const box = document.getElementById("cvRightSnapsPane");
    if (!box) return;
    if (!state.snapshots.length) {
      box.innerHTML = `<div style="font-size:12px;color:var(--ink-muted);">暂无历史快照。</div>`;
      return;
    }
    box.innerHTML = state.snapshots
      .map(
        (s) => `<div style="padding:8px 10px;border-radius:8px;border:1px solid var(--border);margin-bottom:6px;background:var(--bg);font-size:12px;">
        <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
          <strong class="mono">${s.snapshot_id}</strong>
          <button type="button" class="ghost-btn" style="padding:2px 7px;font-size:11px;" onclick="cvRestoreSnapshot('${s.snapshot_id}')">↺ 回滚</button>
        </div>
        <div style="color:var(--ink-muted);">${s.note || "自动快照"}</div>
      </div>`
      )
      .join("");
  }

  async function cvRestoreSnapshot(snapId) {
    if (!state.currentProjectId) return;
    try {
      await _api(`/api/code-video/projects/${state.currentProjectId}/snapshots/${snapId}/restore`, {
        method: "POST",
      });
      await cvSelectProject(state.currentProjectId);
      _setStatus(`已无损回滚到快照 ${snapId}`);
    } catch (err) {
      _setStatus(`回滚失败：${err.message}`);
    }
  }

  function _renderOutputsBar(outputs) {
    const bar = document.getElementById("cvOutputsBar");
    if (!bar) return;
    if (!outputs || !Object.keys(outputs).length) {
      bar.style.display = "none";
      bar.innerHTML = "";
      return;
    }
    const items = [];
    if (outputs.video) {
      const fname = outputs.video.split("/").pop() || "video.mp4";
      items.push(`<a class="primary-btn" href="${outputs.video}" target="_blank" style="padding:4px 10px;font-size:12px;text-decoration:none;">▶ 在线播放 MP4</a>`);
      items.push(`<a class="ghost-btn" href="${outputs.video}" download="${fname}" style="padding:4px 10px;font-size:12px;text-decoration:none;">⬇ 下载 MP4</a>`);
    }
    if (outputs.cover) {
      const fname = outputs.cover.split("/").pop() || "cover.png";
      items.push(`<a class="ghost-btn" href="${outputs.cover}" download="${fname}" style="padding:4px 10px;font-size:12px;text-decoration:none;">🖼 下载封面</a>`);
    }
    if (outputs.captions) {
      const fname = outputs.captions.split("/").pop() || "captions.srt";
      items.push(`<a class="ghost-btn" href="${outputs.captions}" download="${fname}" style="padding:4px 10px;font-size:12px;text-decoration:none;">📝 下载字幕 SRT</a>`);
    }
    bar.innerHTML = `<strong style="color:var(--ok);">✓ 渲染产物已就绪：</strong>` + items.join("");
    bar.style.display = "flex";
  }

  function _triggerDownload(url) {
    if (!url) return;
    const a = document.createElement("a");
    a.href = url;
    a.download = url.split("/").pop() || "video.mp4";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  async function cvRenderSegmentPreview() {
    if (!state.currentProjectId || !state.selectedShotId) return;
    _setStatus(`正在快速试看渲染 ${state.selectedShotId}...`);
    try {
      const data = await _api(`/api/code-video/projects/${state.currentProjectId}/render-segment`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ shot_id: state.selectedShotId, aspect: state.aspect }),
      });
      _renderOutputsBar(data.outputs);
      const vurl = data.outputs?.video;
      _setStatus(vurl ? `片段试看渲染完成！可在下方产物栏直接播放或下载。` : "片段试看渲染完成");
      if (vurl) _triggerDownload(vurl);
    } catch (err) {
      _setStatus(`片段试看失败：${err.message}`);
    }
  }

  async function cvRenderVideo(draft, force = false) {
    if (!state.currentProjectId) return;
    _toggleRenderForceBar(false);
    const modeLabel = force ? "强制成片 (--force)" : draft ? "草稿" : "成片";
    _setStatus(`正在渲染 ${state.aspect} ${modeLabel} MP4（约需 15~60 秒，请稍候）...`);
    try {
      const data = await _api(`/api/code-video/projects/${state.currentProjectId}/render`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ aspect: state.aspect, draft: Boolean(draft), force: Boolean(force) }),
      });
      _renderOutputsBar(data.outputs);
      const vurl = data.outputs?.video;
      _setStatus(vurl ? `✓ 渲染完成！已触发自动下载，也可在下方产物栏随时播放/下载。` : "渲染完成");
      if (vurl) _triggerDownload(vurl);
    } catch (err) {
      const msg = String(err.message || "");
      _setStatus(`渲染失败：${msg}`);
      if (/--force|自动检查错误|auto.?check/i.test(msg)) {
        _toggleRenderForceBar(true);
      }
    }
  }

  async function cvSendFromScriptStudio() {
    const rawJson = (document.getElementById("ssRawJsonInput")?.value || "").trim();
    if (!rawJson) {
      if (typeof showToast === "function") showToast("请先在脚本创作中生成分镜脚本");
      return;
    }
    try {
      const plan = JSON.parse(rawJson);
      const data = await _api("/api/code-video/projects/import-script", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan, style_id: "whiteboard" }),
      });
      if (typeof switchStep === "function") switchStep(7);
      await cvInit();
      state.currentProjectId = data.project.project_id;
      await cvLoadProjects();
      await cvSelectProject(data.project.project_id);
      _setStatus(`已从「脚本创作」一键导入《${data.project.title}》（${data.shots.length} 镜）`);
    } catch (err) {
      if (typeof showToast === "function") showToast(`发送到代码视频失败：${err.message}`);
    }
  }

  async function cvSendFromDramaStudio() {
    if (typeof currentDramaEpisode === "undefined" || !currentDramaEpisode || !currentDramaEpisode.plan) {
      if (typeof showToast === "function") showToast("请先在剧情工坊中生成或打开一份分镜");
      return;
    }
    try {
      const characters = (typeof currentDramaProject !== "undefined" && currentDramaProject?.characters) || [];
      const data = await _api("/api/code-video/projects/import-drama", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          episode: currentDramaEpisode.plan,
          characters,
          style_id: "chat",
        }),
      });
      if (typeof switchStep === "function") switchStep(7);
      await cvInit();
      state.currentProjectId = data.project.project_id;
      await cvLoadProjects();
      await cvSelectProject(data.project.project_id);
      _setStatus(`已从「剧情工坊」一键导入多角色剧本《${data.project.title}》（${data.shots.length} 镜）`);
    } catch (err) {
      if (typeof showToast === "function") showToast(`发送到代码视频失败：${err.message}`);
    }
  }

  // 挂载全局交互入口
  Object.assign(window, {
    cvInit,
    cvSendFromScriptStudio,
    cvSendFromDramaStudio,
    cvRenderStyles,
    cvSelectProject,
    cvSelectShot,
    cvSetAspect,
    cvRefreshPreview,
    cvOpenCopyModal,
    cvCloseCopyModal,
    cvOpenGuideModal,
    cvCloseGuideModal,
    cvSubmitRawCopy,
    cvSwitchStyle,
    cvUploadAssets,
    cvToggleAssetBind,
    cvRunTts,
    cvGenerateCode,
    cvSwitchRightTab,
    cvApplySegmentPatch,
    cvRunCheck,
    cvJumpToShot,
    cvRestoreSnapshot,
    cvRenderSegmentPreview,
    cvRenderVideo,
    cvDismissRuntimeError,
    cvFixRuntimeError,
    cvOpenSourceModal,
    cvCloseSourceModal,
    cvSaveSourceHtml,
  });

  // 监听点击「代码视频」Tab 时懒加载初始化
  document.addEventListener("click", (e) => {
    const btn = e.target?.closest?.('.step-btn[data-step="7"]');
    if (btn) cvInit();
  });
  if (window.location.hash === "#step-7") {
    window.addEventListener("DOMContentLoaded", cvInit);
  }
})();
