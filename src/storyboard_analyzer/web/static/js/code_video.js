/**
 * FrameMind 代码视频工坊（Code Video Studio）前端模块
 * 负责环境探测、全量 49 套风格搜索、纯文案导入、基础图片上传与图-镜绑定、
 * iframe 实时预览、TTS 合成、AI 代码生成/局部微创修复、Lint 定位与版本回滚。
 */

(function () {
  const COPILOT_STORAGE_KEY = "framemind_cv_copy_copilot_v1";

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
    selectedShotIds: [],
    chatEditMessages: [],
    aspect: "16:9",
    lastRuntimeError: "",
    initialized: false,
    copilotMessages: [],
    copilotStreaming: false,
    copilotAbortCtrl: null,
  };

  function _escapeHtml(str) {
    if (window.FrameMindHttp && typeof window.FrameMindHttp.escapeHtml === "function") {
      return window.FrameMindHttp.escapeHtml(str);
    }
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function _loadCopilotHistory() {
    try {
      const raw = localStorage.getItem(COPILOT_STORAGE_KEY);
      if (!raw) return [];
      const arr = JSON.parse(raw);
      return Array.isArray(arr) ? arr : [];
    } catch (_) {
      return [];
    }
  }

  function _saveCopilotHistory() {
    try {
      localStorage.setItem(COPILOT_STORAGE_KEY, JSON.stringify(state.copilotMessages.slice(-30)));
    } catch (_) {}
  }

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

  // ------------------------------------------------------------------
  // 通用可检索下拉框增强（自动接管 #view-7 内所有 <select>）
  // ------------------------------------------------------------------
  const _searchableSelectMap = new WeakMap();
  let _activeDropdownPanel = null;

  function _closeActiveDropdown() {
    if (_activeDropdownPanel) {
      _activeDropdownPanel.style.display = "none";
      _activeDropdownPanel = null;
    }
  }

  document.addEventListener("click", (e) => {
    if (_activeDropdownPanel && !_activeDropdownPanel.parentElement?.contains(e.target)) {
      _closeActiveDropdown();
    }
  });

  function _collectSelectItems(selectEl) {
    const items = [];
    for (const child of Array.from(selectEl.children)) {
      if (child.tagName === "OPTGROUP") {
        const groupLabel = child.label || "";
        for (const opt of Array.from(child.children)) {
          if (opt.tagName === "OPTION") {
            items.push({ value: opt.value, label: opt.textContent.trim(), group: groupLabel });
          }
        }
      } else if (child.tagName === "OPTION") {
        items.push({ value: child.value, label: child.textContent.trim(), group: "" });
      }
    }
    return items;
  }

  function _syncSearchableSelect(selectEl) {
    if (!selectEl) return;
    const ctrl = _searchableSelectMap.get(selectEl);
    if (!ctrl) return;
    ctrl.sync();
  }

  function _syncAllSearchableSelects() {
    document.querySelectorAll("#view-7 select").forEach((sel) => {
      if (!_searchableSelectMap.has(sel)) {
        _enhanceSearchableSelect(sel);
      } else {
        _syncSearchableSelect(sel);
      }
    });
  }

  function _enhanceSearchableSelect(selectEl) {
    if (!selectEl || _searchableSelectMap.has(selectEl)) return;

    const minW = selectEl.style.minWidth || "";
    const fontSize = selectEl.style.fontSize || "12px";
    const padding = selectEl.style.padding || "6px 8px";

    const wrap = document.createElement("div");
    wrap.className = "cv-search-select";
    wrap.style.cssText = `position:relative;display:inline-flex;flex-direction:column;${
      minW ? `min-width:${minW};` : "width:100%;"
    }`;

    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.style.cssText = `width:100%;display:flex;align-items:center;justify-content:space-between;gap:6px;padding:${padding};border-radius:8px;border:1px solid var(--border-strong);background:var(--bg);color:var(--ink);font-size:${fontSize};cursor:pointer;text-align:left;line-height:1.35;`;
    const labelSpan = document.createElement("span");
    labelSpan.style.cssText = "white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex:1;min-width:0;";
    const arrowSpan = document.createElement("span");
    arrowSpan.textContent = "▾";
    arrowSpan.style.cssText = "font-size:11px;color:var(--ink-muted);flex-shrink:0;";
    trigger.appendChild(labelSpan);
    trigger.appendChild(arrowSpan);

    const panel = document.createElement("div");
    panel.style.cssText =
      "display:none;position:absolute;left:0;top:calc(100% + 4px);min-width:100%;width:max-content;max-width:min(360px,85vw);background:var(--surface);border:1px solid var(--border-strong);border-radius:10px;box-shadow:0 12px 28px rgba(0,0,0,0.32);z-index:320;padding:6px;flex-direction:column;gap:6px;";

    const searchInput = document.createElement("input");
    searchInput.type = "text";
    searchInput.placeholder = "🔍 输入关键词检索...";
    searchInput.style.cssText =
      "width:100%;box-sizing:border-box;padding:6px 8px;border-radius:7px;border:1px solid var(--border-strong);background:var(--bg);color:var(--ink);font-size:12px;outline:none;";

    const listBox = document.createElement("div");
    listBox.style.cssText = "max-height:240px;overflow-y:auto;display:flex;flex-direction:column;gap:2px;";

    panel.appendChild(searchInput);
    panel.appendChild(listBox);

    selectEl.parentNode.insertBefore(wrap, selectEl);
    wrap.appendChild(trigger);
    wrap.appendChild(panel);
    wrap.appendChild(selectEl);
    selectEl.style.display = "none";

    let highlightIdx = -1;
    let visibleItems = [];

    function updateLabel() {
      const opt = selectEl.options[selectEl.selectedIndex];
      labelSpan.textContent = opt ? opt.textContent.trim() : "请选择...";
      trigger.title = labelSpan.textContent;
    }

    function selectValue(val) {
      const changed = selectEl.value !== val;
      selectEl.value = val;
      updateLabel();
      _closeActiveDropdown();
      if (changed) {
        selectEl.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }

    function renderOptions() {
      const kw = (searchInput.value || "").trim().toLowerCase();
      const all = _collectSelectItems(selectEl);
      const filtered = kw
        ? all.filter(
            (it) =>
              it.label.toLowerCase().includes(kw) ||
              it.value.toLowerCase().includes(kw) ||
              it.group.toLowerCase().includes(kw)
          )
        : all;

      visibleItems = filtered;
      highlightIdx = filtered.findIndex((it) => it.value === selectEl.value);
      if (!filtered.length) {
        listBox.innerHTML = `<div style="padding:10px 8px;font-size:12px;color:var(--ink-muted);text-align:center;">未找到匹配项</div>`;
        return;
      }

      let lastGroup = "__NONE__";
      const htmlParts = [];
      filtered.forEach((it, idx) => {
        if (it.group && it.group !== lastGroup) {
          lastGroup = it.group;
          htmlParts.push(
            `<div style="padding:4px 6px 2px;font-size:10.5px;font-weight:700;color:var(--ink-muted);letter-spacing:0.03em;">${_escapeHtml(
              it.group
            )}</div>`
          );
        }
        const selected = it.value === selectEl.value;
        const active = idx === highlightIdx;
        htmlParts.push(
          `<div data-cv-opt-idx="${idx}" style="padding:6px 8px;border-radius:6px;font-size:12px;cursor:pointer;color:${
            selected ? "var(--accent)" : "var(--ink)"
          };font-weight:${selected ? "600" : "400"};background:${
            active ? "rgba(200,169,126,0.16)" : "transparent"
          };white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${_escapeHtml(it.label)}">${
            selected ? "✓ " : ""
          }${_escapeHtml(it.label)}</div>`
        );
      });
      listBox.innerHTML = htmlParts.join("");
      listBox.querySelectorAll("[data-cv-opt-idx]").forEach((row) => {
        row.addEventListener("mouseenter", () => {
          highlightIdx = Number(row.getAttribute("data-cv-opt-idx"));
          row.style.background = "rgba(200,169,126,0.16)";
        });
        row.addEventListener("mouseleave", () => {
          row.style.background = "transparent";
        });
        row.addEventListener("mousedown", (ev) => {
          ev.preventDefault();
          const i = Number(row.getAttribute("data-cv-opt-idx"));
          if (visibleItems[i]) selectValue(visibleItems[i].value);
        });
      });
    }

    trigger.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const isOpen = panel.style.display === "flex";
      _closeActiveDropdown();
      if (!isOpen) {
        searchInput.value = "";
        renderOptions();
        panel.style.display = "flex";
        _activeDropdownPanel = panel;
        setTimeout(() => searchInput.focus(), 10);
      }
    });

    searchInput.addEventListener("input", renderOptions);
    searchInput.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        _closeActiveDropdown();
      } else if (ev.key === "ArrowDown") {
        ev.preventDefault();
        if (visibleItems.length) {
          highlightIdx = (highlightIdx + 1) % visibleItems.length;
          renderOptions();
        }
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        if (visibleItems.length) {
          highlightIdx = (highlightIdx - 1 + visibleItems.length) % visibleItems.length;
          renderOptions();
        }
      } else if (ev.key === "Enter") {
        ev.preventDefault();
        const pick = visibleItems[highlightIdx >= 0 ? highlightIdx : 0];
        if (pick) selectValue(pick.value);
      }
    });

    const observer = new MutationObserver(() => updateLabel());
    observer.observe(selectEl, { childList: true, subtree: true, attributes: true });
    selectEl.addEventListener("change", updateLabel);

    _searchableSelectMap.set(selectEl, {
      sync: () => {
        updateLabel();
        if (panel.style.display === "flex") renderOptions();
      },
    });
    updateLabel();
  }

  async function cvInit() {
    if (state.initialized) return;
    state.initialized = true;
    _syncAllSearchableSelects();
    await Promise.all([cvLoadEnv(), cvLoadStyles(), cvLoadProjects()]);
    _syncAllSearchableSelects();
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
      cvPopulateCopyStyleSelect();
    } catch (err) {
      _setStatus(`加载风格列表失败：${err.message}`);
    }
  }

  function cvPopulateCopyStyleSelect(preferredStyleId) {
    const sel = document.getElementById("cvCopyStyle");
    if (!sel) return;
    const prev = preferredStyleId || sel.value || state.currentProject?.style_id || "whiteboard";
    if (!state.styles.length) {
      sel.innerHTML = `<option value="whiteboard">白板手绘 (whiteboard)</option>`;
      return;
    }
    const groups = {};
    for (const s of state.styles) {
      const cat = s.category || "其他风格";
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(s);
    }
    sel.innerHTML = Object.entries(groups)
      .map(
        ([cat, items]) =>
          `<optgroup label="${_escapeHtml(cat)}">` +
          items
            .map(
              (s) =>
                `<option value="${_escapeHtml(s.id)}" ${s.id === prev ? "selected" : ""}>${_escapeHtml(
                  s.name_zh
                )} (${_escapeHtml(s.id)})${s.supports_characters ? " · 多角色" : ""}</option>`
            )
            .join("") +
          `</optgroup>`
      )
      .join("");
    if (prev && Array.from(sel.options).some((o) => o.value === prev)) {
      sel.value = prev;
    }
    _syncSearchableSelect(sel);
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

    if (countEl) countEl.textContent = `${list.length}`;
    const activeStyle = state.currentProject?.style_id || "whiteboard";
    // 同步左栏顶部常驻「当前风格」提示条
    const activeStyleObj = (state.styles || []).find((s) => s.id === activeStyle);
    const activeLabelEl = document.getElementById("cvActiveStyleLabel");
    if (activeLabelEl) {
      activeLabelEl.textContent = activeStyleObj
        ? `${activeStyleObj.name_zh} (${activeStyleObj.id})`
        : activeStyle;
    }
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
      _syncSearchableSelect(sel);
    } catch (err) {
      _setStatus(`加载项目列表失败：${err.message}`);
    }
  }

  async function cvSelectProject(projectId) {
    if (!projectId) return;
    state.currentProjectId = projectId;
    const projSel = document.getElementById("cvProjectSelect");
    if (projSel && projSel.value !== projectId) {
      projSel.value = projectId;
      _syncSearchableSelect(projSel);
    }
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
    const cntEl = document.getElementById("cvAssetCount");
    if (cntEl) cntEl.textContent = `${(state.assets || []).length}`;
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
    if (cnt) cnt.textContent = `${state.shots.length}`;
    if (!list) return;
    const checkedSet = new Set(state.selectedShotIds || []);
    list.innerHTML = state.shots
      .map((s) => {
        const active = s.shot_id === state.selectedShotId;
        const checked = checkedSet.has(s.shot_id);
        return `<div onclick="cvSelectShot('${s.shot_id}')" style="padding:8px 10px;border-radius:8px;border:1px solid ${
          active ? "var(--accent)" : checked ? "var(--ok)" : "var(--border)"
        };background:${active ? "rgba(200,169,126,0.12)" : checked ? "rgba(87,171,90,0.08)" : "var(--bg)"};cursor:pointer;">
          <div style="display:flex;justify-content:space-between;align-items:center;font-size:11px;color:var(--ink-muted);margin-bottom:3px;gap:6px;">
            <label onclick="event.stopPropagation()" style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
              <input type="checkbox" ${checked ? "checked" : ""} onchange="cvToggleShotCheck('${s.shot_id}')" style="margin:0;cursor:pointer;accent-color:var(--accent);" />
              <span class="mono" style="color:var(--accent);font-weight:600;">${s.shot_id}</span>
            </label>
            <span>${s.start_sec.toFixed(1)}s – ${s.end_sec.toFixed(1)}s</span>
          </div>
          <div style="font-size:12px;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${
            s.dialogue || "（静默画面）"
          }</div>
        </div>`;
      })
      .join("");
    cvSyncLockedShotBanner();
    cvSyncChatScopeBanner();
  }

  function cvToggleShotCheck(shotId) {
    const idx = (state.selectedShotIds || []).indexOf(shotId);
    if (idx >= 0) state.selectedShotIds.splice(idx, 1);
    else state.selectedShotIds.push(shotId);
    cvRenderShots();
  }

  function cvSelectAllShots() {
    state.selectedShotIds = (state.shots || []).map((s) => s.shot_id);
    cvRenderShots();
  }

  function cvClearCheckedShots() {
    state.selectedShotIds = [];
    cvRenderShots();
  }

  function cvSyncChatScopeBanner() {
    const el = document.getElementById("cvChatScopeBanner");
    if (!el) return;
    const ids = state.selectedShotIds || [];
    if (!ids.length) {
      el.textContent = "🌐 修改范围：全片全局";
    } else if (ids.length <= 3) {
      el.textContent = `🎯 已选 ${ids.length} 镜：${ids.join(", ")}`;
    } else {
      el.textContent = `🎯 已选 ${ids.length} 镜：${ids.slice(0, 2).join(", ")} 等`;
    }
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
    const shot = (state.shots || []).find((s) => s.shot_id === shotId);
    const iframe = document.getElementById("cvPreviewIframe");
    if (shot && typeof shot.start_sec === "number" && iframe && iframe.contentWindow) {
      try {
        iframe.contentWindow.postMessage(
          { type: "cv_seek", time: Number(shot.start_sec) || 0, shot_id: shotId },
          window.location.origin
        );
      } catch (_) {}
    }
  }

  function cvSetAspect(ratio) {
    state.aspect = ratio;
    const iframe = document.getElementById("cvPreviewIframe");
    if (iframe) {
      // 清除历史内联尺寸，交由响应式 CSS 类按舞台视口自动最大化适配
      iframe.style.width = "";
      iframe.style.height = "";
      iframe.style.aspectRatio = "";
      iframe.classList.remove("cv-aspect-16-9", "cv-aspect-9-16", "cv-aspect-1-1");
      if (ratio === "9:16") {
        iframe.classList.add("cv-aspect-9-16");
      } else if (ratio === "1:1") {
        iframe.classList.add("cv-aspect-1-1");
      } else {
        iframe.classList.add("cv-aspect-16-9");
      }
    }
    // 同步画幅分段按钮激活态
    document.querySelectorAll(".cv-ratio-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.ratio === ratio);
    });
    cvRefreshPreview();
  }

  // 切换左栏「镜头 / 风格 / 素材」分段面板
  function cvSwitchLeftTab(tab) {
    const map = {
      shots: "cvLeftShotsPane",
      styles: "cvLeftStylesPane",
      assets: "cvLeftAssetsPane",
    };
    Object.entries(map).forEach(([key, id]) => {
      const el = document.getElementById(id);
      if (el) el.classList.toggle("active", key === tab);
    });
    document.querySelectorAll(".cv-ltab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.ltab === tab);
    });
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
    cvPopulateCopyStyleSelect();
    _syncAllSearchableSelects();
    if (!state.copilotMessages.length) {
      state.copilotMessages = _loadCopilotHistory();
    }
    cvRenderCopilotMessages();
    cvUpdateCopyPreviewStats();
  }

  function cvCloseCopyModal() {
    if (state.copilotAbortCtrl) {
      state.copilotAbortCtrl.abort();
      state.copilotAbortCtrl = null;
      state.copilotStreaming = false;
      _syncCopilotSendBtn();
    }
    const m = document.getElementById("cvCopyModal");
    if (m) m.style.display = "none";
  }

  function cvUpdateCopyPreviewStats() {
    const el = document.getElementById("cvCopyStats");
    const txt = (document.getElementById("cvCopyText")?.value || "").trim();
    if (!el) return;
    if (!txt) {
      el.innerHTML = `支持 <code>｜画面：</code> · <code>[静默 1.5s]</code> · <code>角色名：台词</code>`;
      return;
    }
    let shotLines = 0;
    let silenceLines = 0;
    let visualCues = 0;
    let inFacts = false;
    for (const raw of txt.split(/\r?\n/)) {
      const line = raw.trim();
      if (!line) continue;
      if (/^#{1,3}\s+/.test(line)) {
        inFacts = /核心事实|事实清单|事实与数据|事实核查/.test(line);
        continue;
      }
      if (inFacts) continue;
      shotLines += 1;
      if (/[｜|]\s*(?:画面|视觉|动效|镜头)\s*[:：]/.test(line)) visualCues += 1;
      if (/^(?:\[|【|\(|（)\s*(?:静默|定格|留白|空镜|停顿)\s*\d+/.test(line)) silenceLines += 1;
    }
    el.textContent = `预计约 ${shotLines} 镜（含 ${visualCues} 条画面指令、${silenceLines} 个静默定格镜）`;
  }

  function _syncCopilotSendBtn() {
    const btn = document.getElementById("cvCopilotSendBtn");
    const badge = document.getElementById("cvCopilotStatusBadge");
    if (btn) {
      btn.textContent = state.copilotStreaming ? "停止" : "发送";
    }
    if (badge) {
      badge.textContent = state.copilotStreaming ? "AI 导演正在思考与流式输出..." : "多轮对话 · 流式输出";
      badge.style.color = state.copilotStreaming ? "var(--accent)" : "var(--ink-muted)";
    }
  }

  function _renderPlanCard(plan, msgIdx) {
    if (!plan || !plan.copy_markdown) return "";
    const altsHtml = (plan.alternative_styles || [])
      .map(
        (a) =>
          `<button type="button" class="ghost-btn" style="padding:2px 7px;font-size:11px;" title="${_escapeHtml(
            a.reason || ""
          )}" onclick="cvApplyCopilotPlan(${msgIdx}, '${_escapeHtml(a.id)}', false)">备选：${_escapeHtml(
            a.name_zh || a.id
          )}</button>`
      )
      .join("");
    const assetsHtml = (plan.suggested_assets || []).length
      ? `<div style="margin-top:6px;font-size:11px;color:var(--ink-muted);">🖼 建议配图：${plan.suggested_assets
          .map((x) => _escapeHtml(x))
          .join("；")}</div>`
      : "";

    return `<div style="margin-top:8px;padding:10px 11px;border-radius:10px;border:1px solid var(--accent);background:rgba(200,169,126,0.08);">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:6px;">
        <strong style="font-size:12.5px;color:var(--ink);">🎬 拟回填方案：${_escapeHtml(
          plan.title || "未命名代码视频"
        )}</strong>
        <span style="font-size:11px;padding:2px 7px;border-radius:99px;background:var(--accent);color:#111;font-weight:600;">主推：${_escapeHtml(
          plan.recommended_style_name || plan.recommended_style
        )} (${_escapeHtml(plan.recommended_style)})</span>
      </div>
      ${
        plan.style_reason
          ? `<div style="font-size:11.5px;color:var(--ink-muted);margin-bottom:6px;">💡 ${_escapeHtml(
              plan.style_reason
            )}</div>`
          : ""
      }
      <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:6px;font-size:11px;color:var(--ink-muted);">
        <span>画幅 ${_escapeHtml(plan.aspect_ratio || "16:9")}</span>·
        <span>语速 ${_escapeHtml(plan.rate || "+0%")}</span>·
        <span>BGM ${_escapeHtml(plan.bgm || "bright")}</span>
        ${altsHtml ? `<span style="margin-left:4px;display:inline-flex;gap:4px;flex-wrap:wrap;">${altsHtml}</span>` : ""}
      </div>
      ${assetsHtml}
      <div style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap;">
        <button type="button" class="ghost-btn" style="padding:4px 10px;font-size:11.5px;border-color:var(--accent);color:var(--ink);" onclick="cvApplyCopilotPlan(${msgIdx}, '', false)">→ 同步到右侧微调</button>
        <button type="button" class="primary-btn" style="padding:4px 10px;font-size:11.5px;" onclick="cvApplyCopilotPlan(${msgIdx}, '', true)">⚡ 采用方案并直接建项</button>
      </div>
    </div>`;
  }

  function cvRenderCopilotMessages() {
    const box = document.getElementById("cvCopilotMessages");
    if (!box) return;
    if (!state.copilotMessages.length) {
      box.innerHTML = `<div style="padding:12px;border-radius:10px;border:1px dashed var(--border-strong);color:var(--ink-muted);font-size:12px;line-height:1.7;">
        <strong style="color:var(--ink);">👋 你好，我是代码视频 AI 导演助手</strong><br/>
        直接告诉我你想做什么视频（或点上方快捷胶囊），我可以：<br/>
        1. 从 <strong>49 套 BB-Video 风格</strong> 中为你精准选型并给出备选；<br/>
        2. 写出带 <code>｜画面：动作指令</code>、<code>[静默 1.5s]</code> 与多角色分音色的专业分镜稿；<br/>
        3. 支持多轮追问打磨，满意后一键同步到右侧或直接拆镜建项。
      </div>`;
      return;
    }

    box.innerHTML = state.copilotMessages
      .map((m, idx) => {
        const isUser = m.role === "user";
        const bodyText = isUser ? m.content : m.display_text || m.content || "";
        const reasoningHtml =
          !isUser && m.reasoning
            ? `<details style="margin-bottom:6px;font-size:11px;color:var(--ink-muted);"><summary style="cursor:pointer;">💭 思考过程（${m.reasoning.length} 字）</summary><div style="margin-top:4px;white-space:pre-wrap;opacity:0.85;">${_escapeHtml(
                m.reasoning
              )}</div></details>`
            : "";
        const planHtml = !isUser && m.plan ? _renderPlanCard(m.plan, idx) : "";
        return `<div style="display:flex;flex-direction:column;align-items:${isUser ? "flex-end" : "flex-start"};">
          <div style="max-width:92%;padding:9px 11px;border-radius:10px;border:1px solid ${
            isUser ? "var(--accent)" : "var(--border)"
          };background:${isUser ? "rgba(200,169,126,0.14)" : "var(--surface)"};color:var(--ink);">
            ${reasoningHtml}
            <div style="white-space:pre-wrap;word-break:break-word;">${_escapeHtml(bodyText)}${
              m.streaming ? `<span style="opacity:0.65;"> ▍</span>` : ""
            }</div>
            ${planHtml}
          </div>
        </div>`;
      })
      .join("");
    box.scrollTop = box.scrollHeight;
  }

  function cvCopilotClear() {
    if (state.copilotAbortCtrl) {
      state.copilotAbortCtrl.abort();
      state.copilotAbortCtrl = null;
      state.copilotStreaming = false;
      _syncCopilotSendBtn();
    }
    state.copilotMessages = [];
    try {
      localStorage.removeItem(COPILOT_STORAGE_KEY);
    } catch (_) {}
    cvRenderCopilotMessages();
    _setStatus("已清空 AI 导演对话记录");
  }

  function cvCopilotQuickPrompt(promptText) {
    const inp = document.getElementById("cvCopilotInput");
    if (!inp) return;
    inp.value = promptText;
    cvCopilotSend();
  }

  function cvCopilotKeydown(event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      cvCopilotSend();
    }
  }

  async function cvApplyCopilotPlan(msgIdx, styleOverride, createNow) {
    const msg = state.copilotMessages[msgIdx];
    const plan = msg?.plan;
    if (!plan) return;

    const titleEl = document.getElementById("cvCopyTitle");
    const modeEl = document.getElementById("cvCopyWorkflowMode");
    const textEl = document.getElementById("cvCopyText");
    const styleEl = document.getElementById("cvCopyStyle");
    const voiceEl = document.getElementById("cvCopyVoice");
    const bgmEl = document.getElementById("cvCopyBgm");
    const rateEl = document.getElementById("cvCopyRate");

    const chosenStyle = styleOverride || plan.recommended_style || "whiteboard";
    if (titleEl && plan.title) titleEl.value = plan.title;
    if (modeEl && plan.workflow_mode) modeEl.value = plan.workflow_mode;
    if (textEl && plan.copy_markdown) textEl.value = plan.copy_markdown;
    cvPopulateCopyStyleSelect(chosenStyle);
    if (styleEl && chosenStyle) styleEl.value = chosenStyle;
    if (voiceEl && plan.voice) voiceEl.value = plan.voice;
    if (bgmEl && plan.bgm) bgmEl.value = plan.bgm;
    if (rateEl && plan.rate) rateEl.value = plan.rate;
    if (plan.aspect_ratio) {
      state.aspect = plan.aspect_ratio;
    }
    _syncAllSearchableSelects();
    cvUpdateCopyPreviewStats();
    _setStatus(`已将 AI 方案同步到右侧（风格：${chosenStyle}）`);

    if (createNow) {
      await cvSubmitRawCopy();
    }
  }

  async function cvCopilotSend() {
    if (state.copilotStreaming) {
      if (state.copilotAbortCtrl) state.copilotAbortCtrl.abort();
      return;
    }
    const inp = document.getElementById("cvCopilotInput");
    const userText = (inp?.value || "").trim();
    if (!userText) return;
    inp.value = "";

    state.copilotMessages.push({ role: "user", content: userText });
    const assistantMsg = {
      role: "assistant",
      content: "",
      display_text: "",
      reasoning: "",
      plan: null,
      streaming: true,
    };
    state.copilotMessages.push(assistantMsg);
    state.copilotStreaming = true;
    const ctrl = new AbortController();
    state.copilotAbortCtrl = ctrl;
    _syncCopilotSendBtn();
    cvRenderCopilotMessages();

    const apiMessages = state.copilotMessages
      .slice(0, -1)
      .filter((m) => m.role === "user" || m.role === "assistant")
      .map((m) => ({ role: m.role, content: m.content || m.display_text || "" }))
      .filter((m) => m.content.trim());

    try {
      const resp = await fetch("/api/code-video/copy-copilot/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: ctrl.signal,
        body: JSON.stringify({
          messages: apiMessages,
          current_title: (document.getElementById("cvCopyTitle")?.value || "").trim(),
          current_style_id: document.getElementById("cvCopyStyle")?.value || "",
          current_copy: (document.getElementById("cvCopyText")?.value || "").trim(),
          workflow_mode: document.getElementById("cvCopyWorkflowMode")?.value || "explainer",
        }),
      });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.detail || `请求失败（HTTP ${resp.status}）`);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buf = "";
      let curEvent = "message";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split(/\r?\n/);
        buf = lines.pop() || "";

        for (const line of lines) {
          if (line.startsWith("event:")) {
            curEvent = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            const dataStr = line.slice(5).trim();
            if (!dataStr) continue;
            let payload = null;
            try {
              payload = JSON.parse(dataStr);
            } catch (_) {
              continue;
            }
            if (curEvent === "reasoning" && payload.text) {
              assistantMsg.reasoning += payload.text;
              cvRenderCopilotMessages();
            } else if (curEvent === "delta" && payload.text) {
              assistantMsg.content += payload.text;
              // 流式阶段隐藏未闭合的 framemind_copy_plan 原始 JSON，保持界面清爽
              const fenceIdx = assistantMsg.content.indexOf("```framemind_copy_plan");
              assistantMsg.display_text =
                fenceIdx >= 0
                  ? assistantMsg.content.slice(0, fenceIdx).trim() + "\n\n⏳ 正在组装结构化分镜方案卡..."
                  : assistantMsg.content;
              cvRenderCopilotMessages();
            } else if (curEvent === "done") {
              assistantMsg.content = payload.raw_text || assistantMsg.content;
              assistantMsg.display_text = payload.display_text || assistantMsg.content;
              assistantMsg.plan = payload.plan || null;
              assistantMsg.streaming = false;
              cvRenderCopilotMessages();
            } else if (curEvent === "error") {
              throw new Error(payload.detail || "AI 导演流式生成失败");
            }
          }
        }
      }
    } catch (err) {
      if (err.name === "AbortError") {
        assistantMsg.display_text = (assistantMsg.display_text || assistantMsg.content || "") + "\n（已手动停止）";
      } else {
        assistantMsg.display_text = `⚠ ${err.message}`;
      }
    } finally {
      assistantMsg.streaming = false;
      state.copilotStreaming = false;
      state.copilotAbortCtrl = null;
      _syncCopilotSendBtn();
      _saveCopilotHistory();
      cvRenderCopilotMessages();
    }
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
    const style_id = document.getElementById("cvCopyStyle")?.value || state.currentProject?.style_id || "whiteboard";
    const workflow_mode = document.getElementById("cvCopyWorkflowMode")?.value || "explainer";
    const voice = document.getElementById("cvCopyVoice")?.value || "zh-CN-XiaoxiaoNeural";
    const bgm = document.getElementById("cvCopyBgm")?.value || "bright";
    const rate = document.getElementById("cvCopyRate")?.value || "+0%";
    if (!raw_text) {
      _setStatus("请先在右侧粘贴文案，或从左侧 AI 方案一键同步");
      return;
    }
    _setStatus(`正在按风格 ${style_id}（${workflow_mode === "promo" ? "宣传片模式" : "解说模式"}）拆镜并初始化工程...`);
    try {
      const data = await _api("/api/code-video/projects/import-copy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, raw_text, style_id, workflow_mode, voice, rate, bgm }),
      });
      cvCloseCopyModal();
      state.currentProjectId = data.project.project_id;
      await cvLoadProjects();
      await cvSelectProject(data.project.project_id);
      _setStatus(
        workflow_mode === "promo"
          ? `宣传片项目创建成功（风格 ${style_id}，${data.shots.length} 镜）！无需合成 TTS，可直接点击「AI 生成代码」。`
          : `导入成功！风格 ${style_id}，已自动拆分为 ${data.shots.length} 个镜头（已同步专属配乐与音效）。`
      );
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

  const _taskProgress = {
    running: false,
    startTs: 0,
    timerId: null,
    hideTimerId: null,
    logs: [],
  };

  function _formatElapsed(sec) {
    const m = String(Math.floor(sec / 60)).padStart(2, "0");
    const s = String(sec % 60).padStart(2, "0");
    return `${m}:${s}`;
  }

  function _setBusyLock(locked) {
    document.querySelectorAll('#view-7 [data-cv-busy-lock="1"]').forEach((btn) => {
      btn.disabled = Boolean(locked);
      btn.style.opacity = locked ? "0.55" : "";
      btn.style.cursor = locked ? "not-allowed" : "";
    });
  }

  function cvToggleProgressLog() {
    const box = document.getElementById("cvProgressLogBox");
    if (!box) return;
    box.style.display = box.style.display === "none" ? "block" : "none";
    box.scrollTop = box.scrollHeight;
  }

  function cvHideProgressCard() {
    if (_taskProgress.running) return;
    const card = document.getElementById("cvProgressCard");
    if (card) card.style.display = "none";
  }

  function _cvTaskStart(title, stage) {
    if (_taskProgress.hideTimerId) {
      clearTimeout(_taskProgress.hideTimerId);
      _taskProgress.hideTimerId = null;
    }
    if (_taskProgress.timerId) {
      clearInterval(_taskProgress.timerId);
    }
    _taskProgress.running = true;
    _taskProgress.startTs = Date.now();
    _taskProgress.logs = [];
    _setBusyLock(true);

    const card = document.getElementById("cvProgressCard");
    const dot = document.getElementById("cvProgressDot");
    const titleEl = document.getElementById("cvProgressTitle");
    const stageEl = document.getElementById("cvProgressStage");
    const pctEl = document.getElementById("cvProgressPct");
    const timerEl = document.getElementById("cvProgressTimer");
    const fillEl = document.getElementById("cvProgressFill");
    const closeBtn = document.getElementById("cvProgressCloseBtn");
    const logBox = document.getElementById("cvProgressLogBox");

    if (card) card.style.display = "flex";
    if (dot) dot.style.background = "var(--accent)";
    if (titleEl) titleEl.textContent = title || "处理中";
    if (stageEl) stageEl.textContent = stage || "正在启动...";
    if (pctEl) {
      pctEl.textContent = "5%";
      pctEl.style.color = "var(--accent)";
    }
    if (timerEl) timerEl.textContent = "00:00";
    if (fillEl) {
      fillEl.style.width = "5%";
      fillEl.style.background = "var(--accent)";
    }
    if (closeBtn) closeBtn.style.display = "none";
    if (logBox) logBox.textContent = "";

    _taskProgress.timerId = setInterval(() => {
      const elapsed = Math.floor((Date.now() - _taskProgress.startTs) / 1000);
      if (timerEl) timerEl.textContent = _formatElapsed(elapsed);
    }, 1000);
  }

  function _cvTaskUpdate(percent, stage, logLine) {
    const pct = Math.max(0, Math.min(100, Math.round(Number(percent) || 0)));
    const stageEl = document.getElementById("cvProgressStage");
    const pctEl = document.getElementById("cvProgressPct");
    const fillEl = document.getElementById("cvProgressFill");
    const logBox = document.getElementById("cvProgressLogBox");

    if (stage && stageEl) stageEl.textContent = stage;
    if (pctEl) pctEl.textContent = `${pct}%`;
    if (fillEl) fillEl.style.width = `${pct}%`;
    if (logLine) {
      _taskProgress.logs.push(logLine);
      if (_taskProgress.logs.length > 200) _taskProgress.logs.shift();
      if (logBox) {
        logBox.textContent = _taskProgress.logs.join("\n");
        logBox.scrollTop = logBox.scrollHeight;
      }
    }
  }

  function _cvTaskFinish(ok, message) {
    _taskProgress.running = false;
    if (_taskProgress.timerId) {
      clearInterval(_taskProgress.timerId);
      _taskProgress.timerId = null;
    }
    _setBusyLock(false);

    const dot = document.getElementById("cvProgressDot");
    const stageEl = document.getElementById("cvProgressStage");
    const pctEl = document.getElementById("cvProgressPct");
    const fillEl = document.getElementById("cvProgressFill");
    const closeBtn = document.getElementById("cvProgressCloseBtn");
    const color = ok ? "var(--ok)" : "var(--danger)";

    if (dot) dot.style.background = color;
    if (stageEl && message) stageEl.textContent = message;
    if (pctEl) {
      pctEl.textContent = ok ? "100%" : "失败";
      pctEl.style.color = color;
    }
    if (fillEl) {
      if (ok) fillEl.style.width = "100%";
      fillEl.style.background = color;
    }
    if (closeBtn) closeBtn.style.display = "inline-block";

    if (ok) {
      _taskProgress.hideTimerId = setTimeout(() => {
        if (!_taskProgress.running) cvHideProgressCard();
      }, 5000);
    }
  }

  async function _cvConsumeSse(url, bodyObj, onProgress) {
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: bodyObj !== undefined ? JSON.stringify(bodyObj) : undefined,
    });
    if (!resp.ok) {
      const errData = await resp.json().catch(() => ({}));
      throw new Error(errData.detail || `请求失败（HTTP ${resp.status}）`);
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buf = "";
    let curEvent = "message";
    let donePayload = null;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split(/\r?\n/);
      buf = lines.pop() || "";

      for (const line of lines) {
        if (line.startsWith("event:")) {
          curEvent = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          const dataStr = line.slice(5).trim();
          if (!dataStr) continue;
          let payload = null;
          try {
            payload = JSON.parse(dataStr);
          } catch (_) {
            continue;
          }
          if (curEvent === "progress") {
            if (typeof onProgress === "function") onProgress(payload);
          } else if (curEvent === "done") {
            donePayload = payload;
          } else if (curEvent === "error") {
            throw new Error(payload.detail || "任务执行失败");
          }
        }
      }
    }
    if (!donePayload) {
      throw new Error("服务端流意外中断，未返回完成结果");
    }
    return donePayload;
  }

  async function cvRunTts() {
    if (!state.currentProjectId || _taskProgress.running) return;
    _setStatus("正在合成旁白语音与词级时间轴...");
    _cvTaskStart("合成配音 TTS", "正在连接 edge-tts 引擎...");
    try {
      const data = await _cvConsumeSse(
        `/api/code-video/projects/${state.currentProjectId}/tts/stream`,
        undefined,
        (p) => _cvTaskUpdate(p.percent, p.stage, p.log)
      );
      state.shots = data.shots || [];
      cvRenderShots();
      cvRefreshPreview();
      const msg = `配音合成完成，总时长 ${(data.timeline?.duration || 0).toFixed(1)}s`;
      _cvTaskFinish(true, msg);
      _setStatus(msg);
    } catch (err) {
      _cvTaskFinish(false, err.message);
      _setStatus(`配音合成失败：${err.message}`);
    }
  }

  async function cvGenerateCode(mode) {
    if (!state.currentProjectId) return;
    if (mode === "export_prompt") {
      _setStatus("正在打包零 API Prompt...");
      try {
        const data = await _api(`/api/code-video/projects/${state.currentProjectId}/generate-code`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode }),
        });
        await navigator.clipboard.writeText(data.prompt || "").catch(() => {});
        _setStatus("零 API Prompt 已复制到剪贴板，可粘贴到 Google AI Studio 生成代码。");
      } catch (err) {
        _setStatus(`导出 Prompt 失败：${err.message}`);
      }
      return;
    }

    if (_taskProgress.running) return;
    _setStatus("正在流式调用 AI 生成代码视频...");
    _cvTaskStart("AI 生成代码", "正在组装风格规范与镜头时间轴...");
    try {
      await _cvConsumeSse(
        `/api/code-video/projects/${state.currentProjectId}/generate-code/stream`,
        { mode: "api" },
        (p) => _cvTaskUpdate(p.percent, p.stage, p.log)
      );
      await cvSelectProject(state.currentProjectId);
      _cvTaskFinish(true, "AI 初始视频代码生成完成，画布已刷新！");
      _setStatus("AI 初始视频代码生成完成，画布已刷新！");
    } catch (err) {
      _cvTaskFinish(false, err.message);
      _setStatus(`生成失败：${err.message}`);
    }
  }

  function cvSwitchRightTab(tab) {
    const chatPane = document.getElementById("cvRightChatPane");
    const patchPane = document.getElementById("cvRightPatchPane");
    const lintPane = document.getElementById("cvRightLintPane");
    const snapsPane = document.getElementById("cvRightSnapsPane");
    if (chatPane) chatPane.style.display = tab === "chat" ? "flex" : "none";
    if (patchPane) patchPane.style.display = tab === "patch" ? "block" : "none";
    if (lintPane) lintPane.style.display = tab === "lint" ? "block" : "none";
    if (snapsPane) snapsPane.style.display = tab === "snaps" ? "block" : "none";
    // 同步右栏分段按钮激活态
    document.querySelectorAll(".cv-rtab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.rtab === tab);
    });
  }

  function cvChatEditQuickPrompt(text) {
    const inp = document.getElementById("cvChatEditInput");
    if (inp) {
      inp.value = text;
      inp.focus();
    }
  }

  function cvChatEditClear() {
    state.chatEditMessages = [];
    cvRenderChatEditMessages();
  }

  function cvChatEditKeydown(e) {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      cvSendChatEdit();
    }
  }

  function cvRenderChatEditMessages() {
    const box = document.getElementById("cvChatEditMessages");
    if (!box) return;
    if (!state.chatEditMessages.length) {
      box.innerHTML = `<div style="color:var(--ink-muted);font-size:11.5px;">💬 直接说出你的全局或多镜头修改需求（左侧勾选镜头可限定范围，不勾选默认改全片）。每次修改都会自动保存快照，随时可一键回滚。</div>`;
      return;
    }
    box.innerHTML = state.chatEditMessages
      .map((m) => {
        const isUser = m.role === "user";
        return `<div style="align-self:${isUser ? "flex-end" : "flex-start"};max-width:92%;padding:7px 10px;border-radius:9px;background:${
          isUser ? "rgba(200,169,126,0.18)" : "var(--surface)"
        };border:1px solid ${isUser ? "var(--accent)" : "var(--border)"};white-space:pre-wrap;word-break:break-word;">
          <div style="font-size:10.5px;color:var(--ink-muted);margin-bottom:2px;">${isUser ? "你" : "✨ AI 导演"}${m.meta ? ` · ${_escapeHtml(m.meta)}` : ""}</div>
          <div>${_escapeHtml(m.content)}</div>
        </div>`;
      })
      .join("");
    box.scrollTop = box.scrollHeight;
  }

  async function cvSendChatEdit() {
    if (!state.currentProjectId) {
      _setStatus("请先选择或创建一个代码视频项目");
      return;
    }
    if (_taskProgress.running) return;
    const inp = document.getElementById("cvChatEditInput");
    const text = (inp?.value || "").trim();
    if (!text) return;

    const shotIds = [...(state.selectedShotIds || [])];
    const scopeText = shotIds.length ? `已选 ${shotIds.length} 镜` : "全片全局";
    state.chatEditMessages.push({ role: "user", content: text, meta: scopeText });
    if (inp) inp.value = "";
    cvRenderChatEditMessages();

    _setStatus(`正在通过 AI 对话修改（${scopeText}）...`);
    _cvTaskStart(`AI 对话改片（${scopeText}）`, "正在备份快照并流式重写画面代码...");

    try {
      const done = await _cvConsumeSse(
        `/api/code-video/projects/${state.currentProjectId}/chat-edit/stream`,
        {
          messages: state.chatEditMessages.map((m) => ({ role: m.role, content: m.content })),
          shot_ids: shotIds,
          aspect: state.aspect,
          auto_check: true,
        },
        (ev) => {
          if (typeof ev.percent === "number") _cvTaskUpdate(ev.percent, ev.stage || "");
        }
      );

      state.shots = done.shots || state.shots;
      state.snapshots = done.snapshots || state.snapshots;
      state.lintIssues = done.issues || [];
      cvRenderShots();
      cvRenderLint();
      cvRenderSnapshots();
      cvRefreshPreview();

      const statusNote = done.ok
        ? `✓ 质检通过 · 快照 ${done.snapshot_id}`
        : `⚠ 仍有 ${done.remaining_errors} 个错误 · 快照 ${done.snapshot_id}`;
      state.chatEditMessages.push({
        role: "assistant",
        content: done.reply || "已完成修改并刷新预览。",
        meta: statusNote,
      });
      cvRenderChatEditMessages();
      _cvTaskFinish(Boolean(done.ok), `AI 对话改片完成（${scopeText}）：${statusNote}`);
      _setStatus(`AI 对话改片完成（${scopeText}）：${statusNote}`);
    } catch (err) {
      state.chatEditMessages.push({
        role: "assistant",
        content: `修改失败：${err.message}`,
        meta: "错误",
      });
      cvRenderChatEditMessages();
      _cvTaskFinish(false, err.message);
      _setStatus(`AI 对话改片失败：${err.message}`);
    }
  }

  async function cvApplySegmentPatch() {
    if (!state.currentProjectId || !state.selectedShotId) {
      _setStatus("请先在左侧点击锁定一个镜头片段");
      return;
    }
    if (_taskProgress.running) return;
    const instruction = (document.getElementById("cvPatchInstruction")?.value || "").trim();
    const new_dialogue = document.getElementById("cvPatchDialogue")?.value;
    _setStatus(`正在对 ${state.selectedShotId} 执行 AI 局部微创修复与 --check 自愈...`);
    _cvTaskStart(`AI 片段微创修复 (${state.selectedShotId})`, "正在备份快照、局部重写与 --check 校验...");
    _cvTaskUpdate(30, `正在重写 ${state.selectedShotId} 并执行质检自愈...`);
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
      const msg = res.ok
        ? `✓ ${state.selectedShotId} 局部修复通过（共 ${res.attempts} 轮），已自动保存快照 ${res.snapshot_id}`
        : `⚠ 修复完成但仍有 ${res.remaining_errors} 个错误，可查看 Lint 面板或一键回滚`;
      _cvTaskFinish(Boolean(res.ok), msg);
      _setStatus(msg);
    } catch (err) {
      _cvTaskFinish(false, err.message);
      _setStatus(`局部修复失败：${err.message}`);
    }
  }

  async function cvRunCheck() {
    if (!state.currentProjectId || _taskProgress.running) return;
    _setStatus("正在运行 render.mjs --check 自动质检...");
    _cvTaskStart("运行 --check 质检", `正在启动无头浏览器检查 ${state.aspect} 画面与排版...`);
    _cvTaskUpdate(45, "正在逐帧采样并检查重叠/越界/运行时错误...");
    try {
      const data = await _api(`/api/code-video/projects/${state.currentProjectId}/check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ aspect: state.aspect }),
      });
      state.lintIssues = data.issues || [];
      cvRenderLint();
      cvSwitchRightTab("lint");
      const msg = `质检完成：${data.error_count} 个错误，${data.warning_count} 条提醒`;
      _cvTaskFinish(Boolean(data.ok), msg);
      _setStatus(msg);
    } catch (err) {
      _cvTaskFinish(false, err.message);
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
    if (!state.currentProjectId || _taskProgress.running) return;
    _toggleRenderForceBar(false);
    const label = mode === "runtime" ? "预览运行时报错" : "全部质检错误";
    _setStatus(`正在启动全局自愈（确定性预修 + 最多 3 轮 AI 闭环修复：${label}）...`);
    _cvTaskStart("一键 AI 全局自愈", `正在备份快照并准备修复（${label}）...`);
    try {
      const data = await _cvConsumeSse(
        `/api/code-video/projects/${state.currentProjectId}/fix-runtime/stream`,
        {
          error_message: state.lastRuntimeError || "",
          include_check: true,
          aspect: state.aspect,
          max_retries: 3,
          offline: false,
        },
        (p) => _cvTaskUpdate(p.percent, p.stage, p.log)
      );
      state.shots = data.shots || state.shots;
      state.snapshots = data.snapshots || state.snapshots;
      state.lintIssues = data.issues || [];
      cvRenderShots();
      cvRenderSnapshots();
      cvRenderLint();
      cvRefreshPreview();

      const passed = Boolean(data.check_ok) && Number(data.remaining_errors || 0) === 0;
      if (passed) {
        cvDismissRuntimeError();
        const msg =
          data.fixed_by === "deterministic"
            ? `✓ 确定性预修复（依赖/importmap 同步）已直接通过质检（零 Token）！已备份快照 ${data.snapshot_id}。`
            : `✓ AI 全局自愈完成且质检通过（共 ${data.attempts || 1} 轮）！已备份快照 ${data.snapshot_id}，现在可直接导出 MP4。`;
        _cvTaskFinish(true, msg);
        _setStatus(msg);
      } else {
        cvSwitchRightTab("lint");
        if (data.check_error_detail) {
          _showRuntimeError(data.check_error_detail);
        }
        const msg = `⚠ 已尝试 ${data.attempts || 0} 轮全局修复（快照 ${data.snapshot_id}），仍有 ${
          data.remaining_errors || 1
        } 个错误，已展开诊断详情。`;
        _cvTaskFinish(false, msg);
        _setStatus(msg);
      }
    } catch (err) {
      _cvTaskFinish(false, err.message);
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
    if (!state.currentProjectId || !state.selectedShotId || _taskProgress.running) return;
    _setStatus(`正在快速试看渲染 ${state.selectedShotId}...`);
    _cvTaskStart(`片段试看 (${state.selectedShotId})`, `正在启动 ${state.aspect} 半分辨率草稿渲染...`);
    try {
      const data = await _cvConsumeSse(
        `/api/code-video/projects/${state.currentProjectId}/render-segment/stream`,
        { shot_id: state.selectedShotId, aspect: state.aspect },
        (p) => _cvTaskUpdate(p.percent, p.stage, p.log)
      );
      _renderOutputsBar(data.outputs);
      const vurl = data.outputs?.video;
      const msg = vurl ? `片段试看渲染完成！可在下方产物栏直接播放或下载。` : "片段试看渲染完成";
      _cvTaskFinish(true, msg);
      _setStatus(msg);
      if (vurl) _triggerDownload(vurl);
    } catch (err) {
      _cvTaskFinish(false, err.message);
      _setStatus(`片段试看失败：${err.message}`);
    }
  }

  async function cvRenderVideo(draft, force = false) {
    if (!state.currentProjectId || _taskProgress.running) return;
    _toggleRenderForceBar(false);
    const blurEnabled = Boolean(document.getElementById("cvMotionBlurToggle")?.checked);
    const motion_blur = blurEnabled && !draft ? 6 : 1;
    const modeLabel = force ? "强制成片 (--force)" : draft ? "草稿" : blurEnabled ? "电影运动模糊 6x 成片" : "成片";
    _setStatus(`正在渲染 ${state.aspect} ${modeLabel} MP4...`);
    _cvTaskStart(`导出 ${state.aspect} ${modeLabel} MP4`, "正在初始化无头浏览器与 FFmpeg 渲染管线...");
    try {
      const data = await _cvConsumeSse(
        `/api/code-video/projects/${state.currentProjectId}/render/stream`,
        { aspect: state.aspect, draft: Boolean(draft), force: Boolean(force), motion_blur },
        (p) => _cvTaskUpdate(p.percent, p.stage, p.log)
      );
      _renderOutputsBar(data.outputs);
      const vurl = data.outputs?.video;
      const msg = vurl ? `✓ 渲染完成！已触发自动下载，也可在下方产物栏随时播放/下载。` : "渲染完成";
      _cvTaskFinish(true, msg);
      _setStatus(msg);
      if (vurl) _triggerDownload(vurl);
    } catch (err) {
      const msg = String(err.message || "");
      _cvTaskFinish(false, msg);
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
    cvToggleShotCheck,
    cvSelectAllShots,
    cvClearCheckedShots,
    cvChatEditQuickPrompt,
    cvChatEditClear,
    cvChatEditKeydown,
    cvSendChatEdit,
    cvSetAspect,
    cvRefreshPreview,
    cvOpenCopyModal,
    cvCloseCopyModal,
    cvUpdateCopyPreviewStats,
    cvCopilotClear,
    cvCopilotQuickPrompt,
    cvCopilotKeydown,
    cvCopilotSend,
    cvApplyCopilotPlan,
    cvOpenGuideModal,
    cvCloseGuideModal,
    cvSubmitRawCopy,
    cvSwitchStyle,
    cvUploadAssets,
    cvToggleAssetBind,
    cvRunTts,
    cvGenerateCode,
    cvSwitchLeftTab,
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
    cvToggleProgressLog,
    cvHideProgressCard,
  });

  // 监听点击「代码视频」Tab 时懒加载初始化
  document.addEventListener("click", (e) => {
    const btn = e.target?.closest?.('.step-btn[data-step="7"]');
    if (btn) cvInit();
  });
  if (window.location.hash === "#step-7") {
    window.addEventListener("DOMContentLoaded", () => {
      document.body.classList.add("cv-studio-active");
      cvInit();
    });
  }
})();
