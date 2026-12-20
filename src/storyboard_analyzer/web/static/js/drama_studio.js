/* Step 6: Drama Studio — Project-based Drama Storyboard & Sequel Workspace */

let dramaProjects = [];
let activeDramaProjectId = "";
let activeDramaEpisodes = [];
let currentDramaEpisode = null;
let currentDramaMarkdown = "";
let currentDramaActorMarkdown = "";
let currentDramaViewMode = "director";
let currentDramaActorFilter = "";
let pendingDramaVersionTag = "";
let dramaEditProjectId = "";
let dramaAbortController = null;

function _dsEsc(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

let currentDramaSubTab = "writer";

function switchDramaSubTab(tab) {
  const valid = ["writer", "edit", "result", "storyline"];
  currentDramaSubTab = valid.includes(tab) ? tab : "writer";
  valid.forEach((name) => {
    const pane = document.getElementById(`dsPane_${name}`);
    const btn = document.getElementById(`dsSubTabBtn_${name}`);
    if (pane) pane.style.display = name === currentDramaSubTab ? "block" : "none";
    if (btn) btn.className = name === currentDramaSubTab ? "primary-btn" : "ghost-btn";
  });
  if (currentDramaSubTab === "storyline") {
    loadDramaStoryline();
  }
}

async function initDramaStudioView() {
  switchDramaSubTab(currentDramaSubTab);
  await Promise.all([loadDramaProjects(), loadDramaWriterPresets()]);
}

async function loadDramaProjects(selectId = "") {
  try {
    const res = await fetch("/api/drama/projects");
    dramaProjects = await res.json();
    const listEl = document.getElementById("dsProjectList");
    const countEl = document.getElementById("dsProjectCount");
    if (countEl) countEl.textContent = `共 ${dramaProjects.length} 个项目`;

    if (!dramaProjects.length) {
      listEl.innerHTML =
        '<div style="font-size:12px; color:var(--ink-muted);">暂无剧情项目，点击右上角「+ 新建项目」开始（例如：CC的店）。</div>';
      activeDramaProjectId = "";
      document.getElementById("dsActiveProjectHeading").textContent = "请先新建一个剧集项目";
      document.getElementById("dsActiveProjectMeta").textContent = "";
      document.getElementById("dsEpisodeList").innerHTML =
        '<div style="font-size:12px; color:var(--ink-muted);">暂无分集记录</div>';
      return;
    }

    const targetId =
      selectId ||
      (dramaProjects.some((p) => p.project_id === activeDramaProjectId)
        ? activeDramaProjectId
        : dramaProjects[0].project_id);

    listEl.innerHTML = dramaProjects
      .map((p) => {
        const isActive = p.project_id === targetId;
        return `<button class="${isActive ? "primary-btn" : "ghost-btn"}" style="font-size:12px; padding:6px 12px;" onclick="selectDramaProject('${_dsEsc(p.project_id)}')">
          ${_dsEsc(p.name)} <span style="opacity:0.75; margin-left:4px;">(${p.episode_count || 0}集 / ${p.version_count || 0}版)</span>
        </button>`;
      })
      .join("");

    await selectDramaProject(targetId);
  } catch (err) {
    showToast("加载剧情项目失败: " + err.message);
  }
}

async function selectDramaProject(projectId) {
  activeDramaProjectId = projectId;
  const proj = dramaProjects.find((p) => p.project_id === projectId);
  if (!proj) return;

  // Update active pill styling
  const listEl = document.getElementById("dsProjectList");
  listEl.innerHTML = dramaProjects
    .map((p) => {
      const isActive = p.project_id === projectId;
      return `<button class="${isActive ? "primary-btn" : "ghost-btn"}" style="font-size:12px; padding:6px 12px;" onclick="selectDramaProject('${_dsEsc(p.project_id)}')">
        ${_dsEsc(p.name)} <span style="opacity:0.75; margin-left:4px;">(${p.episode_count || 0}集 / ${p.version_count || 0}版)</span>
      </button>`;
    })
    .join("");

  document.getElementById("dsActiveProjectHeading").textContent = `项目：${proj.name}`;
  const metaParts = [];
  if (proj.recurring_locations) metaParts.push(`场景：${proj.recurring_locations}`);
  if (proj.recurring_characters) metaParts.push(`人物：${proj.recurring_characters}`);
  if (proj.default_camera_setup) metaParts.push(`机位：${proj.default_camera_setup}`);
  document.getElementById("dsActiveProjectMeta").textContent = metaParts.join(" ｜ ");

  renderDramaBiblePanel(proj);
  await loadDramaEpisodes();
  await loadDramaStoryline();
}

function toggleDramaProjectForm(isNew) {
  const box = document.getElementById("dsProjectFormBox");
  box.style.display = "block";
  if (isNew || !activeDramaProjectId) {
    dramaEditProjectId = "";
    document.getElementById("dsProjName").value = "";
    document.getElementById("dsProjLogline").value = "";
    document.getElementById("dsProjLocations").value = "";
    document.getElementById("dsProjCharacters").value = "";
    document.getElementById("dsProjCamera").value = "单机位多角度补拍";
    document.getElementById("dsProjGear").value = "手机/微单 + 三脚架 + 领夹麦";
    document.getElementById("dsProjStyle").value = "";
  } else {
    const proj = dramaProjects.find((p) => p.project_id === activeDramaProjectId);
    if (!proj) return;
    dramaEditProjectId = proj.project_id;
    document.getElementById("dsProjName").value = proj.name || "";
    document.getElementById("dsProjLogline").value = proj.logline || "";
    document.getElementById("dsProjLocations").value = proj.recurring_locations || "";
    document.getElementById("dsProjCharacters").value = proj.recurring_characters || "";
    document.getElementById("dsProjCamera").value = proj.default_camera_setup || "";
    document.getElementById("dsProjGear").value = proj.default_gear || "";
    document.getElementById("dsProjStyle").value = proj.style_reference || "";
  }
}

function closeDramaProjectForm() {
  document.getElementById("dsProjectFormBox").style.display = "none";
}

async function saveDramaProject() {
  const name = document.getElementById("dsProjName").value.trim();
  if (!name) {
    showToast("请填写项目 / 系列名称");
    return;
  }
  const payload = {
    project_id: dramaEditProjectId,
    name,
    logline: document.getElementById("dsProjLogline").value.trim(),
    recurring_locations: document.getElementById("dsProjLocations").value.trim(),
    recurring_characters: document.getElementById("dsProjCharacters").value.trim(),
    default_camera_setup: document.getElementById("dsProjCamera").value.trim(),
    default_gear: document.getElementById("dsProjGear").value.trim(),
    style_reference: document.getElementById("dsProjStyle").value.trim(),
  };
  try {
    const res = await fetch("/api/drama/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "保存失败");
    closeDramaProjectForm();
    showToast(`已保存项目「${data.name}」`);
    await loadDramaProjects(data.project_id);
  } catch (err) {
    showToast("保存项目失败: " + err.message);
  }
}

let currentDramaStarFilter = "all"; // "all" | "starred" | "unstarred"

function setDramaStarFilter(mode) {
  currentDramaStarFilter = ["all", "starred", "unstarred"].includes(mode) ? mode : "all";
  renderDramaEpisodeList();
}

async function loadDramaEpisodes() {
  if (!activeDramaProjectId) return;
  const q = (document.getElementById("dsEpisodeSearch")?.value || "").trim();
  const params = new URLSearchParams();
  if (q) params.set("q", q);

  try {
    const res = await fetch(
      `/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/episodes?${params.toString()}`
    );
    activeDramaEpisodes = await res.json();
    renderDramaEpisodeList();
    renderDramaContinuityChecklist();
  } catch (err) {
    showToast("加载分集记录失败: " + err.message);
  }
}

function renderDramaEpisodeList() {
  const listEl = document.getElementById("dsEpisodeList");
  const totalCount = activeDramaEpisodes.length;
  const starredCount = activeDramaEpisodes.filter((e) => e.starred).length;
  const unstarredCount = totalCount - starredCount;

  // 更新三态筛选按钮的高亮样式与实时计数
  const btnAll = document.getElementById("dsFilterBtn_all");
  const btnStarred = document.getElementById("dsFilterBtn_starred");
  const btnUnstarred = document.getElementById("dsFilterBtn_unstarred");
  if (btnAll) {
    btnAll.textContent = `全部 (${totalCount})`;
    btnAll.className = currentDramaStarFilter === "all" ? "primary-btn" : "ghost-btn";
  }
  if (btnStarred) {
    btnStarred.textContent = `★ 仅定稿 (${starredCount})`;
    btnStarred.className = currentDramaStarFilter === "starred" ? "primary-btn" : "ghost-btn";
  }
  if (btnUnstarred) {
    btnUnstarred.textContent = `☆ 非定稿 (${unstarredCount})`;
    btnUnstarred.className = currentDramaStarFilter === "unstarred" ? "primary-btn" : "ghost-btn";
  }

  const filtered = activeDramaEpisodes.filter((ep) => {
    if (currentDramaStarFilter === "starred") return !!ep.starred;
    if (currentDramaStarFilter === "unstarred") return !ep.starred;
    return true;
  });

  if (!filtered.length) {
    const emptyMsg =
      currentDramaStarFilter === "starred"
        ? "当前暂无 ★ 定稿版本。"
        : currentDramaStarFilter === "unstarred"
          ? "当前暂无 ☆ 非定稿版本。"
          : "暂无匹配的分集记录。在下方粘贴剧本生成第 1 集吧！";
    listEl.innerHTML = `<div style="font-size:12px; color:var(--ink-muted);">${emptyMsg}</div>`;
    return;
  }
  listEl.innerHTML = filtered
    .map((ep) => {
      const isCurrent = currentDramaEpisode && currentDramaEpisode.filename === ep.filename;
      const starMark = ep.starred ? "★ " : "";
      const tagBadge = ep.version_tag
        ? ` <span style="font-size:10px; padding:1px 5px; border-radius:4px; background:var(--accent, #0f766e); color:#fff; font-weight:600; vertical-align:middle;">${_dsEsc(ep.version_tag)}</span>`
        : "";
      return `<div onclick="openDramaEpisode('${_dsEsc(ep.filename)}')" style="cursor:pointer; padding:10px 12px; border:1px solid ${isCurrent ? "var(--accent)" : "var(--border)"}; border-radius:10px; background:${isCurrent ? "var(--surface-soft, rgba(128,128,128,0.08))" : "transparent"};">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
          <label style="display:flex; align-items:center; gap:6px; cursor:pointer;" onclick="event.stopPropagation()">
            <input type="checkbox" class="ds-ep-select-chk" value="${_dsEsc(ep.filename)}" data-label="${_dsEsc(ep.episode_label)} v${ep.version}" onchange="updateDramaBatchDeleteBtn()" />
            <span style="font-size:13px; font-weight:600; color:var(--ink);">${starMark}${_dsEsc(ep.episode_label)} · v${ep.version}${tagBadge}</span>
          </label>
          <span style="font-size:11px; color:var(--ink-muted);">${ep.shot_count}镜 · ${Math.round(ep.total_estimated_sec || 0)}s</span>
        </div>
        <div style="font-size:12px; color:var(--ink); margin-top:4px; font-weight:500;">${_dsEsc(ep.episode_title)}</div>
        ${ep.episode_summary ? `<div style="font-size:11px; color:var(--ink-muted); margin-top:4px; line-height:1.4;">${_dsEsc(ep.episode_summary)}</div>` : ""}
        <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; margin-top:6px;">
          <span style="font-size:11px; color:var(--ink-muted);">${_dsEsc(ep.created_at)}</span>
          <div style="display:flex; gap:4px; align-items:center;">
            <button class="${ep.starred ? "primary-btn" : "ghost-btn"}" style="font-size:11px; padding:2px 8px;" onclick="toggleDramaEpisodeStarByFile(event, '${_dsEsc(ep.filename)}', '${_dsEsc(ep.episode_label)}')">${ep.starred ? "★ 已定稿" : "☆ 定稿"}</button>
            <button class="ghost-btn" style="font-size:11px; padding:2px 7px; color:var(--danger, #dc2626); border-color:var(--danger, #dc2626);" onclick="deleteDramaEpisodeByFile(event, '${_dsEsc(ep.filename)}', '${_dsEsc(ep.episode_label)}', ${ep.version}, '${_dsEsc(ep.episode_title)}')">删除</button>
          </div>
        </div>
      </div>`;
    })
    .join("");
  updateDramaBatchDeleteBtn();
}

function updateDramaBatchDeleteBtn() {
  const chks = Array.from(document.querySelectorAll(".ds-ep-select-chk"));
  const checkedCount = chks.filter((c) => c.checked).length;
  const delBtn = document.getElementById("dsBatchDeleteEpBtn");
  const allBtn = document.getElementById("dsSelectAllEpBtn");
  if (delBtn) {
    delBtn.textContent = checkedCount > 0 ? `批量删除 (${checkedCount})` : "批量删除";
  }
  if (allBtn) {
    allBtn.textContent = chks.length > 0 && checkedCount === chks.length ? "取消全选" : "全选当前";
  }
}

function toggleSelectAllDramaEpisodes() {
  const chks = Array.from(document.querySelectorAll(".ds-ep-select-chk"));
  if (!chks.length) return;
  const allChecked = chks.every((c) => c.checked);
  chks.forEach((c) => {
    c.checked = !allChecked;
  });
  updateDramaBatchDeleteBtn();
}

async function batchDeleteSelectedDramaEpisodes() {
  if (!activeDramaProjectId) return;
  const selected = Array.from(document.querySelectorAll(".ds-ep-select-chk:checked"));
  if (!selected.length) {
    showToast("请先勾选需要删除的分集版本");
    return;
  }
  const filenames = selected.map((el) => el.value);
  const labels = selected.map((el) => el.dataset.label || el.value);
  const preview = labels.slice(0, 8).join("、") + (labels.length > 8 ? ` 等共 ${labels.length} 条` : "");
  const ok = await showConfirmDialog(
    `确定要永久批量删除以下 ${filenames.length} 条分集版本吗？\n\n${preview}\n\n删除后无法恢复！`,
    { title: "批量删除分集版本", okText: "确认删除", danger: true }
  );
  if (!ok) return;

  try {
    const res = await fetch(
      `/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/episodes/batch-delete`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filenames }),
      }
    );
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "批量删除失败");
    if (currentDramaEpisode && filenames.includes(currentDramaEpisode.filename)) {
      currentDramaEpisode = null;
      currentDramaMarkdown = "";
      currentDramaActorMarkdown = "";
      const box = document.getElementById("dsResultBox");
      const emptyHint = document.getElementById("dsResultEmptyHint");
      if (box) box.style.display = "none";
      if (emptyHint) emptyHint.style.display = "block";
    }
    showToast(`已批量删除 ${data.count || filenames.length} 条分集版本`);
    await loadDramaProjects(activeDramaProjectId);
    await loadDramaStoryline();
  } catch (err) {
    showToast("批量删除失败: " + err.message);
  }
}

function renderDramaContinuityChecklist(precheckedFiles = []) {
  const box = document.getElementById("dsContinuityBox");
  const container = document.getElementById("dsPrevEpisodeChecklist");
  if (!activeDramaEpisodes.length) {
    box.style.display = "none";
    container.innerHTML = "";
    return;
  }
  box.style.display = "block";
  const checkedSet = new Set(precheckedFiles);
  container.innerHTML = activeDramaEpisodes
    .map((ep) => {
      const checked = checkedSet.has(ep.filename) ? "checked" : "";
      const star = ep.starred ? "★ " : "";
      return `<label style="display:flex; align-items:flex-start; gap:8px; font-size:12px; color:var(--ink); cursor:pointer;">
        <input type="checkbox" class="ds-prev-ep-check" value="${_dsEsc(ep.filename)}" ${checked} style="margin-top:2px;" />
        <span><b>${star}${_dsEsc(ep.episode_label)} v${ep.version}</b> 《${_dsEsc(ep.episode_title)}》${ep.ending_hook ? ` — <span style="color:var(--ink-muted);">钩子：${_dsEsc(ep.ending_hook)}</span>` : ""}</span>
      </label>`;
    })
    .join("");
}

function getSelectedPrevEpisodeFiles() {
  return Array.from(document.querySelectorAll(".ds-prev-ep-check:checked")).map((el) => el.value);
}

async function openDramaEpisode(filename) {
  if (!activeDramaProjectId) return;
  try {
    const res = await fetch(
      `/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/episodes/${encodeURIComponent(filename)}`
    );
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "加载失败");

    currentDramaEpisode = data;
    currentDramaMarkdown = data.markdown || "";
    currentDramaActorMarkdown = data.actor_markdown || "";
    currentDramaActorFilter = "";

    // Fill editor with this episode's inputs so user can tweak & regenerate v(n+1)
    document.getElementById("dsEpNumber").value = data.episode_number || 1;
    document.getElementById("dsEpTitle").value = data.episode_title || "";
    document.getElementById("dsEpDuration").value = data.target_duration_sec || 160;
    document.getElementById("dsEpCamera").value = data.camera_setup || "";
    document.getElementById("dsEpGear").value = data.gear || "";
    document.getElementById("dsRawScript").value = data.raw_script || "";
    document.getElementById("dsExtraNotes").value = data.extra_notes || "";
    renderDramaContinuityChecklist(data.previous_episode_files || []);

    showDramaResult(data);
    renderDramaEpisodeList();
  } catch (err) {
    showToast("打开分集失败: " + err.message);
  }
}

function showDramaResult(data) {
  const box = document.getElementById("dsResultBox");
  const emptyHint = document.getElementById("dsResultEmptyHint");
  if (emptyHint) emptyHint.style.display = "none";
  box.style.display = "block";
  const vLabel = data.version_tag ? `v${data.version} · ${data.version_tag}` : `v${data.version}`;
  document.getElementById("dsResultTitle").textContent =
    `${data.episode_label} · ${vLabel}《${data.episode_title}》`;
  const starBtn = document.getElementById("dsStarBtn");
  starBtn.textContent = data.starred ? "★ 已定稿" : "☆ 标为定稿";
  if (data.actor_markdown !== undefined) {
    currentDramaActorMarkdown = data.actor_markdown || "";
  }
  _renderCurrentDramaView();
  switchDramaSubTab("result");
}

function switchDramaResultView(mode) {
  currentDramaViewMode = mode === "actor" ? "actor" : "director";
  _renderCurrentDramaView();
}

function setDramaActorRoleFilter(role) {
  currentDramaActorFilter = role || "";
  _renderCurrentDramaView();
}

function _inferSpeakerJs(shot) {
  const sp = (shot.speaker || "").trim();
  if (sp) return sp;
  const dlg = (shot.dialogue || "").trim();
  if (!dlg || ["（无台词/静默）", "(无台词/静默)", "（无台词）", "(无台词)", "无台词", "静默", "—", "-"].includes(dlg)) {
    return "无台词 / 动作戏";
  }
  const idx = dlg.search(/[：:]/);
  if (idx > 0) {
    let head = dlg.slice(0, idx).trim();
    const pIdx = head.search(/[（(]/);
    if (pIdx > 0) head = head.slice(0, pIdx).trim();
    if (head.length > 0 && head.length <= 12) return head;
  }
  return "角色";
}

function _isSilentDialogueJs(dlg) {
  const d = (dlg || "").trim();
  return !d || ["（无台词/静默）", "(无台词/静默)", "（无台词）", "(无台词)", "无台词", "静默", "—", "-"].includes(d);
}

function _renderDramaActorView(ep) {
  const plan = ep.plan || {};
  const shots = plan.shots || [];
  const briefs = (plan.actor_briefs && plan.actor_briefs.length)
    ? plan.actor_briefs
    : ((plan.continuity && plan.continuity.character_states) || []);

  // 去重汇总道具
  const props = [];
  shots.forEach((s) => {
    (s.props_in_frame || []).forEach((p) => {
      const clean = (p || "").trim();
      if (clean && !props.includes(clean)) props.push(clean);
    });
  });

  // 收集角色列表供高亮筛选
  const speakers = [];
  shots.forEach((s) => {
    const sp = _inferSpeakerJs(s);
    if (sp && sp !== "无台词 / 动作戏" && !speakers.includes(sp)) {
      speakers.push(sp);
    }
  });

  const parts = [];

  // 角色高亮筛选条
  if (speakers.length) {
    const pills = [
      `<button class="${!currentDramaActorFilter ? "primary-btn" : "ghost-btn"}" style="font-size:12px; padding:4px 12px; border-radius:999px;" onclick="setDramaActorRoleFilter('')">全部角色</button>`,
      ...speakers.map((sp) => {
        const active = currentDramaActorFilter === sp;
        return `<button class="${active ? "primary-btn" : "ghost-btn"}" style="font-size:12px; padding:4px 12px; border-radius:999px;" onclick="setDramaActorRoleFilter('${_dsEsc(sp)}')">${_dsEsc(sp)}</button>`;
      }),
    ].join("");
    parts.push(
      `<div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:14px;">
        <span style="font-size:12px; color:var(--ink-muted); font-weight:600;">高亮我的台词：</span>
        ${pills}
      </div>`
    );
  }

  // 角色表演基调卡 + 道具清单
  if (briefs.length || props.length) {
    let topCard = `<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(260px, 1fr)); gap:12px; margin-bottom:18px;">`;
    if (briefs.length) {
      topCard += `<div style="padding:12px 14px; border:1px solid var(--border); border-radius:10px; background:var(--surface-soft, rgba(128,128,128,0.05));">
        <div style="font-size:13px; font-weight:700; margin-bottom:6px;">🎭 角色表演基调</div>
        <ul style="margin:0; padding-left:18px; font-size:13px; line-height:1.6;">
          ${briefs.map((b) => `<li>${_dsEsc(b)}</li>`).join("")}
        </ul>
      </div>`;
    }
    if (props.length) {
      topCard += `<div style="padding:12px 14px; border:1px solid var(--border); border-radius:10px; background:var(--surface-soft, rgba(128,128,128,0.05));">
        <div style="font-size:13px; font-weight:700; margin-bottom:8px;">👜 随身与入画道具自查</div>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          ${props.map((p) => `<span style="padding:3px 10px; border-radius:6px; border:1px solid var(--border); font-size:12px; font-weight:600;">${_dsEsc(p)}</span>`).join("")}
        </div>
      </div>`;
    }
    topCard += `</div>`;
    parts.push(topCard);
  }

  // 沉浸式台词走戏流
  let lastScene = "";
  shots.forEach((s) => {
    const scene = (s.scene_block || "").trim();
    if (scene && scene !== lastScene) {
      lastScene = scene;
      parts.push(
        `<div style="margin:18px 0 10px; padding:6px 12px; border-radius:8px; background:var(--surface-soft, rgba(128,128,128,0.12)); font-size:14px; font-weight:700;">📍 ${_dsEsc(scene)}</div>`
      );
    }

    const sp = _inferSpeakerJs(s);
    const cue = (s.acting_cue || s.visual_and_acting || "").trim();
    const rhythm = (s.audio_and_rhythm || "").trim();
    const silent = _isSilentDialogueJs(s.dialogue);
    const isHl = currentDramaActorFilter && sp === currentDramaActorFilter;
    const isDim = currentDramaActorFilter && sp !== currentDramaActorFilter;

    const borderLeft = isHl ? "4px solid var(--accent, #0f766e)" : "4px solid var(--border)";
    const opacity = isDim ? "0.4" : "1";
    const bg = isHl ? "var(--surface-soft, rgba(15,118,110,0.08))" : "transparent";

    const cueLines = [];
    if (cue) cueLines.push(`<div><strong>表演与动作：</strong>${_dsEsc(cue)}</div>`);
    if (rhythm) cueLines.push(`<div><strong>节奏与停顿：</strong>${_dsEsc(rhythm)}</div>`);
    if (s.props_in_frame && s.props_in_frame.length) {
      cueLines.push(`<div><strong>道具：</strong>${_dsEsc(s.props_in_frame.join("、"))}</div>`);
    }

    parts.push(
      `<div style="border:1px solid var(--border); border-left:${borderLeft}; border-radius:10px; padding:12px 14px; margin-bottom:10px; opacity:${opacity}; background:${bg};">
        <div style="display:flex; align-items:center; gap:8px; margin-bottom:6px;">
          <span class="mono" style="font-size:11px; padding:2px 6px; border-radius:4px; border:1px solid var(--border); font-weight:700;">#${String(s.shot_id).padStart(2, "0")}</span>
          <span style="font-size:15px; font-weight:700; color:var(--accent, #0f766e);">${_dsEsc(sp)}</span>
          <span style="margin-left:auto; font-size:12px; color:var(--ink-muted);">约 ${Math.round(s.estimated_duration_sec || 0)}s</span>
        </div>
        ${
          silent
            ? `<div style="font-size:14px; color:var(--ink-muted); font-style:italic; margin:4px 0 8px;">（无台词 / 动作与眼神戏）</div>`
            : `<div style="font-size:17px; font-weight:700; line-height:1.6; margin:4px 0 8px;">${_dsEsc((s.dialogue || "").trim())}</div>`
        }
        ${
          cueLines.length
            ? `<div style="font-size:13px; color:var(--ink-muted); line-height:1.6; display:flex; flex-direction:column; gap:2px;">${cueLines.join("")}</div>`
            : ""
        }
      </div>`
    );
  });

  return parts.join("");
}

function _renderCurrentDramaView() {
  const dirBtn = document.getElementById("dsTabDirector");
  const actBtn = document.getElementById("dsTabActor");
  if (dirBtn && actBtn) {
    dirBtn.className = currentDramaViewMode === "director" ? "primary-btn" : "ghost-btn";
    actBtn.className = currentDramaViewMode === "actor" ? "primary-btn" : "ghost-btn";
  }

  const bodyEl = document.getElementById("dsResultBody");
  if (!bodyEl || !currentDramaEpisode) return;

  if (currentDramaViewMode === "actor") {
    bodyEl.innerHTML = _renderDramaActorView(currentDramaEpisode);
  } else {
    if (typeof renderMarkdownToHtml === "function") {
      bodyEl.innerHTML = renderMarkdownToHtml(currentDramaEpisode.markdown || "");
    } else {
      bodyEl.textContent = currentDramaEpisode.markdown || "";
    }
  }
}

async function deleteDramaEpisodeByFile(ev, filename, epLabel, version, epTitle) {
  if (ev) ev.stopPropagation();
  if (!activeDramaProjectId || !filename) return;
  const ok = await showConfirmDialog(
    `确定要永久删除 ${epLabel} · v${version}《${epTitle || ""}》吗？\n\n删除后无法恢复。`,
    { title: "删除分集版本", okText: "确认删除", danger: true }
  );
  if (!ok) return;
  try {
    const res = await fetch(
      `/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/episodes/${encodeURIComponent(filename)}`,
      { method: "DELETE" }
    );
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "删除失败");
    if (currentDramaEpisode && currentDramaEpisode.filename === filename) {
      currentDramaEpisode = null;
      currentDramaMarkdown = "";
      currentDramaActorMarkdown = "";
      const box = document.getElementById("dsResultBox");
      const emptyHint = document.getElementById("dsResultEmptyHint");
      if (box) box.style.display = "none";
      if (emptyHint) emptyHint.style.display = "block";
    }
    showToast(`已删除 ${epLabel} · v${version}`);
    await loadDramaProjects(activeDramaProjectId);
    await loadDramaStoryline();
  } catch (err) {
    showToast("删除失败: " + err.message);
  }
}

async function toggleDramaEpisodeStarByFile(ev, filename, epLabel) {
  if (ev) ev.stopPropagation();
  if (!activeDramaProjectId || !filename) return;
  try {
    const res = await fetch(
      `/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/episodes/${encodeURIComponent(filename)}/star`,
      { method: "POST" }
    );
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "操作失败");
    if (currentDramaEpisode && currentDramaEpisode.filename === filename) {
      currentDramaEpisode.starred = data.starred;
      const starBtn = document.getElementById("dsStarBtn");
      if (starBtn) starBtn.textContent = data.starred ? "★ 已定稿" : "☆ 标为定稿";
    }
    if (data.starred) {
      const replaced = (data.cleared_files && data.cleared_files.length)
        ? "（已自动取消同集旧定稿）"
        : "";
      showToast(`已标为 ${epLabel || "本集"} ★ 唯一定稿${replaced}`);
    } else {
      showToast("已取消定稿标记");
    }
    await loadDramaEpisodes();
    await loadDramaStoryline();
  } catch (err) {
    showToast("操作失败: " + err.message);
  }
}

async function toggleCurrentDramaStar() {
  if (!activeDramaProjectId || !currentDramaEpisode) return;
  try {
    const res = await fetch(
      `/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/episodes/${encodeURIComponent(currentDramaEpisode.filename)}/star`,
      { method: "POST" }
    );
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "操作失败");
    currentDramaEpisode.starred = data.starred;
    document.getElementById("dsStarBtn").textContent = data.starred ? "★ 已定稿" : "☆ 标为定稿";
    if (data.starred) {
      const replaced = (data.cleared_files && data.cleared_files.length)
        ? "（已自动取消同集旧定稿）"
        : "";
      showToast(`已标为 ${currentDramaEpisode.episode_label} ★ 唯一定稿${replaced}`);
    } else {
      showToast("已取消定稿标记");
    }
    await loadDramaEpisodes();
    await loadDramaStoryline();
  } catch (err) {
    showToast("操作失败: " + err.message);
  }
}

function prepareNewDramaEpisode() {
  const maxEp = activeDramaEpisodes.reduce((m, e) => Math.max(m, e.episode_number || 0), 0);
  document.getElementById("dsEpNumber").value = maxEp + 1;
  document.getElementById("dsEpTitle").value = "";
  document.getElementById("dsRawScript").value = "";
  document.getElementById("dsExtraNotes").value = "";
  renderDramaContinuityChecklist([]);
  pendingDramaVersionTag = "";
  switchDramaSubTab("edit");
  showToast(`已准备好新建 EP${String(maxEp + 1).padStart(2, "0")}`);
}

function startSequelFromCurrent() {
  if (!currentDramaEpisode) return;
  const nextNum = (currentDramaEpisode.episode_number || 1) + 1;
  const nextLbl = `EP${String(nextNum).padStart(2, "0")}`;
  document.getElementById("dsSequelModalTitle").textContent = `续集编剧室 · 构思 ${nextLbl}`;

  const cont = (currentDramaEpisode.plan && currentDramaEpisode.plan.continuity) || {};
  const hookParts = [];
  hookParts.push(`前作：${currentDramaEpisode.episode_label}《${currentDramaEpisode.episode_title}》`);
  if (cont.ending_hook) hookParts.push(`结尾钩子：${cont.ending_hook}`);
  if (cont.key_props_state && cont.key_props_state.length) {
    hookParts.push(`道具去向：${cont.key_props_state.join("；")}`);
  }
  const memEps = ((currentDramaStorylineData && currentDramaStorylineData.episodes) || []).filter(
    (e) => (e.episode_number || 0) < nextNum
  );
  if (memEps.length) {
    hookParts.push(`已自动载入全剧记忆归档：${memEps.map((e) => e.episode_label).join("、")}`);
  }
  document.getElementById("dsSequelPrevHook").textContent = hookParts.join(" ｜ ");
  const proj = dramaProjects.find((p) => p.project_id === activeDramaProjectId) || {};
  document.getElementById("dsSequelAllowedChars").value = proj.recurring_characters || "";
  document.getElementById("dsSequelAllowedLocs").value = proj.recurring_locations || "";
  document.getElementById("dsSequelStrictLock").checked = true;
  document.getElementById("dsSequelDurationInput").value = currentDramaEpisode.target_duration_sec || 160;
  document.getElementById("dsSequelIdeaInput").value = "";
  document.getElementById("dsSequelDraftArea").value = "";
  document.getElementById("dsSequelDraftBox").style.display = "none";
  setDramaSequelDraftPreviewMode(false);
  document.getElementById("dsSequelStatus").textContent = "可先点「给我 3 个续集脑洞」，或直接输入想法让 AI 写完整剧本";
  document.getElementById("dsSequelIdeasBox").innerHTML =
    '<div style="font-size:12px; color:var(--ink-muted);">点击右上角按钮，AI 将结合上一集结尾钩子与道具状态，提供 3 个不同张力方向的续集脑洞。</div>';

  document.getElementById("dsSequelBackdrop").classList.add("open");
}

function closeDramaSequelModal() {
  document.getElementById("dsSequelBackdrop").classList.remove("open");
}

function skipSequelModalToManual() {
  if (!currentDramaEpisode) return;
  const nextNum = (currentDramaEpisode.episode_number || 1) + 1;
  closeDramaSequelModal();
  document.getElementById("dsEpNumber").value = nextNum;
  document.getElementById("dsEpTitle").value = "";
  document.getElementById("dsRawScript").value = "";
  document.getElementById("dsExtraNotes").value = "";
  renderDramaContinuityChecklist([currentDramaEpisode.filename]);
  pendingDramaVersionTag = "";
  switchDramaSubTab("edit");
  window.scrollTo({ top: 0, behavior: "smooth" });
  showToast(`已切换为 EP${String(nextNum).padStart(2, "0")}，并自动勾选 ${currentDramaEpisode.episode_label} 连续性档案`);
}

let _dsSequelIdeasCache = [];

async function generateDramaSequelIdeas() {
  if (!activeDramaProjectId || !currentDramaEpisode) return;
  const btn = document.getElementById("dsBrainstormBtn");
  const box = document.getElementById("dsSequelIdeasBox");
  const nextNum = (currentDramaEpisode.episode_number || 1) + 1;
  const userHint = document.getElementById("dsSequelIdeaInput").value.trim();

  btn.disabled = true;
  btn.textContent = "构思中…";
  box.innerHTML = '<div style="font-size:12px; color:var(--ink-muted);">编剧大师正在结合前作钩子头脑风暴 3 个续集方向…</div>';
  try {
    const res = await fetch("/api/drama/sequel/ideas", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: activeDramaProjectId,
        prev_episode_file: currentDramaEpisode.filename,
        next_episode_number: nextNum,
        user_hint: userHint,
        allowed_characters: document.getElementById("dsSequelAllowedChars").value.trim(),
        allowed_locations: document.getElementById("dsSequelAllowedLocs").value.trim(),
        strict_cast_location: document.getElementById("dsSequelStrictLock").checked,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "生成失败");
    _dsSequelIdeasCache = data.ideas || [];
    if (!_dsSequelIdeasCache.length) {
      box.innerHTML = '<div style="font-size:12px; color:var(--ink-muted);">未生成有效灵感，请重试。</div>';
      return;
    }
    box.innerHTML = _dsSequelIdeasCache
      .map(
        (idea, idx) => `<div onclick="selectDramaSequelIdea(${idx})" style="cursor:pointer; padding:10px 12px; border:1px solid var(--border); border-radius:8px;">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
            <span style="font-size:13px; font-weight:600; color:var(--ink);">《${_dsEsc(idea.title)}》</span>
            <span style="font-size:11px; padding:2px 6px; border-radius:999px; border:1px solid var(--border); color:var(--ink-muted);">${_dsEsc(idea.angle || "方向" + (idx + 1))}</span>
          </div>
          <div style="font-size:12px; color:var(--ink); margin-top:4px; line-height:1.5;">${_dsEsc(idea.summary || idea.core_conflict)}</div>
          ${idea.ending_hook ? `<div style="font-size:11px; color:var(--ink-muted); margin-top:4px;">新钩子：${_dsEsc(idea.ending_hook)}</div>` : ""}
        </div>`
      )
      .join("");
  } catch (err) {
    box.innerHTML = `<div style="font-size:12px; color:var(--danger);">生成脑洞失败：${_dsEsc(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "换 3 个续集脑洞";
  }
}

function selectDramaSequelIdea(idx) {
  const idea = _dsSequelIdeasCache[idx];
  if (!idea) return;
  const text = `标题：《${idea.title}》\n方向：${idea.angle || ""}\n核心冲突：${idea.core_conflict || ""}\n剧情梗概：${idea.summary || ""}\n结尾新钩子：${idea.ending_hook || ""}`;
  document.getElementById("dsSequelIdeaInput").value = text;
  document.getElementById("dsSequelStatus").textContent = `已选中脑洞《${idea.title}》，点右侧「AI 写完整续集剧本」即可执笔`;
}

async function runDramaSequelWriteStream() {
  if (!activeDramaProjectId || !currentDramaEpisode) return;
  if (typeof ensureLlmConfigured === "function" && !(await ensureLlmConfigured())) return;
  const btn = document.getElementById("dsWriteSequelBtn");
  const statusEl = document.getElementById("dsSequelStatus");
  const draftBox = document.getElementById("dsSequelDraftBox");
  const draftArea = document.getElementById("dsSequelDraftArea");
  const nextNum = (currentDramaEpisode.episode_number || 1) + 1;

  btn.disabled = true;
  btn.textContent = "执笔写作中…";
  statusEl.textContent = "编剧大师正在按实拍格式流式撰写续集完整剧本…";
  draftBox.style.display = "block";
  setDramaSequelDraftPreviewMode(false);
  draftArea.value = "";

  try {
    const res = await fetch("/api/drama/sequel/write/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: activeDramaProjectId,
        prev_episode_file: currentDramaEpisode.filename,
        next_episode_number: nextNum,
        target_duration_sec: parseInt(document.getElementById("dsSequelDurationInput").value, 10) || 160,
        user_idea: document.getElementById("dsSequelIdeaInput").value.trim(),
        allowed_characters: document.getElementById("dsSequelAllowedChars").value.trim(),
        allowed_locations: document.getElementById("dsSequelAllowedLocs").value.trim(),
        strict_cast_location: document.getElementById("dsSequelStrictLock").checked,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buf = "";
    let eventName = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop() || "";
      for (const line of lines) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          const raw = line.slice(5).trim();
          if (!raw) continue;
          const obj = JSON.parse(raw);
          if (eventName === "chunk") {
            draftArea.value += obj.text || "";
            draftArea.scrollTop = draftArea.scrollHeight;
          } else if (eventName === "error") {
            throw new Error(obj.detail || "写作失败");
          } else if (eventName === "done") {
            statusEl.textContent = "续集剧本初稿已完成！已自动排版预览，点「✏️ 编辑原文」可随时修改";
            setDramaSequelDraftPreviewMode(true);
          }
        }
      }
    }
  } catch (err) {
    statusEl.textContent = "生成失败: " + err.message;
    showToast("生成续集剧本失败: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "AI 写完整续集剧本";
  }
}

let _dsSequelPreviewMode = false;

function formatDramaScriptPreviewHtml(rawText) {
  const lines = String(rawText || "").replace(/\r\n/g, "\n").split("\n");
  const out = [];
  let inMeta = false;
  const metaLines = [];

  function flushMeta() {
    if (!metaLines.length) return;
    out.push(
      `<div style="display:flex; flex-direction:column; gap:4px; padding:10px 14px; margin:8px 0 14px; border:1px solid var(--border); border-radius:8px; background:var(--surface, rgba(128,128,128,0.06)); font-size:13px;">
        ${metaLines.map((m) => `<div>${m}</div>`).join("")}
      </div>`
    );
    metaLines.length = 0;
    inMeta = false;
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) {
      flushMeta();
      continue;
    }

    // 1. 剧集标题 《...》
    if (/^《[^》]+》$/.test(line)) {
      flushMeta();
      out.push(`<h3 class="serif" style="margin:0 0 8px; font-size:20px; color:var(--ink);">${_dsEsc(line)}</h3>`);
      continue;
    }

    // 2. 元信息行（时长 / 场景 / 道具 / 出镜）
    const metaMatch = line.match(/^(时长|场景|道具|出镜|人物|地点)[\s：:]+(.+)$/);
    if (metaMatch) {
      inMeta = true;
      metaLines.push(`<strong style="color:var(--accent, #0f766e);">${_dsEsc(metaMatch[1])}：</strong>${_dsEsc(metaMatch[2])}`);
      continue;
    }
    flushMeta();

    // 3. 时间段场次横幅（00:00–00:25｜段落名）
    if (/^\d{1,2}:\d{2}\s*[–\-—~]\s*\d{1,2}:\d{2}/.test(line)) {
      out.push(
        `<div style="margin:18px 0 8px; padding:6px 12px; border-radius:8px; background:var(--surface-soft, rgba(128,128,128,0.14)); font-size:14px; font-weight:700; color:var(--ink);">📍 ${_dsEsc(line)}</div>`
      );
      continue;
    }

    // 4. 底部专项小节（抖音封面文案 / 表演节奏）
    if (/^(抖音封面文案|封面文案|表演节奏|导演提示)$/.test(line)) {
      out.push(
        `<div style="margin:18px 0 6px; font-size:13px; font-weight:700; color:var(--accent, #0f766e); border-top:1px dashed var(--border); padding-top:10px;">✨ ${_dsEsc(line)}</div>`
      );
      continue;
    }

    // 5. 动作/微表情/道具提示 【...】
    if (/^【.+】$/.test(line)) {
      out.push(
        `<div style="margin:8px 0 4px; padding:6px 10px; border-left:3px solid var(--border); font-size:13px; color:var(--ink-muted); background:rgba(128,128,128,0.05); border-radius:0 6px 6px 0;">${_dsEsc(line)}</div>`
      );
      continue;
    }

    // 6. 角色名（状态提示）独立行，且下一行通常是台词
    const nextLine = (lines[i + 1] || "").trim();
    if (
      line.length <= 24 &&
      !/[。！？.!?…]$/.test(line) &&
      nextLine &&
      !/^(【|\d{1,2}:\d{2})/.test(nextLine)
    ) {
      out.push(
        `<div style="margin-top:10px; font-size:14px; font-weight:700; color:var(--accent, #0f766e);">${_dsEsc(line)}</div>`
      );
      continue;
    }

    // 7. 切黑等转场提示
    if (line === "切黑。" || line === "切黑") {
      out.push(
        `<div style="margin:12px 0; text-align:center; font-size:12px; font-weight:700; letter-spacing:2px; color:var(--ink-muted);">— ${_dsEsc(line)} —</div>`
      );
      continue;
    }

    // 8. 普通台词 / 旁白正文
    out.push(`<div style="margin:2px 0 6px; font-size:15px; color:var(--ink);">${_dsEsc(line)}</div>`);
  }
  flushMeta();
  return out.join("") || '<div style="font-size:13px; color:var(--ink-muted);">暂无内容</div>';
}

function setDramaSequelDraftPreviewMode(isPreview) {
  _dsSequelPreviewMode = !!isPreview;
  const area = document.getElementById("dsSequelDraftArea");
  const preview = document.getElementById("dsSequelDraftPreview");
  const btn = document.getElementById("dsSequelDraftToggleBtn");
  if (!area || !preview || !btn) return;
  if (_dsSequelPreviewMode) {
    preview.innerHTML = formatDramaScriptPreviewHtml(area.value);
    area.style.display = "none";
    preview.style.display = "block";
    btn.textContent = "✏️ 编辑原文";
  } else {
    area.style.display = "block";
    preview.style.display = "none";
    btn.textContent = "📖 排版查看";
  }
}

function toggleDramaSequelDraftPreview() {
  setDramaSequelDraftPreviewMode(!_dsSequelPreviewMode);
}

function adoptDramaSequelDraft() {
  if (!currentDramaEpisode) return;
  const draft = document.getElementById("dsSequelDraftArea").value.trim();
  if (!draft) {
    showToast("续集剧本为空");
    return;
  }
  const nextNum = (currentDramaEpisode.episode_number || 1) + 1;
  const dur = parseInt(document.getElementById("dsSequelDurationInput").value, 10) || 160;
  closeDramaSequelModal();
  document.getElementById("dsEpNumber").value = nextNum;
  document.getElementById("dsEpDuration").value = dur;
  document.getElementById("dsRawScript").value = draft;
  document.getElementById("dsEpTitle").value = "";
  autoParseDramaScriptHeader();
  renderDramaContinuityChecklist([currentDramaEpisode.filename]);
  pendingDramaVersionTag = "";
  switchDramaSubTab("edit");
  window.scrollTo({ top: 0, behavior: "smooth" });
  showToast(`已采纳 EP${String(nextNum).padStart(2, "0")} 续集剧本，可直接点击「一键生成导演分镜」`);
}

function autoParseDramaScriptHeader() {
  const txt = document.getElementById("dsRawScript").value || "";
  const titleMatch = txt.match(/《([^》]+)》/);
  if (titleMatch && !document.getElementById("dsEpTitle").value.trim()) {
    document.getElementById("dsEpTitle").value = titleMatch[1].trim();
  }
  const durMatch = txt.match(/(\d+)\s*分\s*(\d+)?\s*秒?/);
  if (durMatch) {
    const mins = parseInt(durMatch[1], 10) || 0;
    const secs = parseInt(durMatch[2] || "0", 10) || 0;
    const total = mins * 60 + secs;
    if (total >= 15 && total <= 1800) {
      document.getElementById("dsEpDuration").value = total;
    }
  }
  showToast("已尝试从剧本提取标题与时长");
}

function _buildDramaRequestPayload() {
  if (!activeDramaProjectId) {
    showToast("请先新建或选择一个剧集项目");
    return null;
  }
  const rawScript = document.getElementById("dsRawScript").value.trim();
  let title = document.getElementById("dsEpTitle").value.trim();
  if (!title && rawScript) {
    const m = rawScript.match(/《([^》]+)》/);
    if (m) {
      title = m[1].trim();
      document.getElementById("dsEpTitle").value = title;
    }
  }
  if (!title) {
    showToast("请填写本集标题");
    return null;
  }
  if (rawScript.length < 10) {
    showToast("请粘贴完整剧情剧本");
    return null;
  }
  return {
    project_id: activeDramaProjectId,
    episode_number: parseInt(document.getElementById("dsEpNumber").value, 10) || 1,
    episode_title: title,
    target_duration_sec: parseInt(document.getElementById("dsEpDuration").value, 10) || 160,
    raw_script: rawScript,
    camera_setup: document.getElementById("dsEpCamera").value.trim(),
    gear: document.getElementById("dsEpGear").value.trim(),
    extra_notes: document.getElementById("dsExtraNotes").value.trim(),
    previous_episode_files: getSelectedPrevEpisodeFiles(),
    version_tag: pendingDramaVersionTag || "",
  };
}

async function copyDramaPrompt() {
  const payload = _buildDramaRequestPayload();
  if (!payload) return;
  try {
    const res = await fetch("/api/drama/prompt", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "生成 Prompt 失败");
    await copyText(data.combined_prompt, `已复制导演 Prompt（约 ${data.estimated_tokens} tokens）`);
  } catch (err) {
    showToast("复制失败: " + err.message);
  }
}

async function renderDramaRawJson() {
  const payload = _buildDramaRequestPayload();
  if (!payload) return;
  const rawJson = document.getElementById("dsRawJsonInput").value.trim();
  if (!rawJson) {
    showToast("请先粘贴大模型返回的 JSON");
    return;
  }
  try {
    const res = await fetch("/api/drama/render", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ request: payload, raw_json: rawJson }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "渲染失败");
    currentDramaEpisode = data;
    currentDramaMarkdown = data.markdown || "";
    currentDramaActorMarkdown = data.actor_markdown || "";
    currentDramaActorFilter = "";
    showDramaResult(data);
    await loadDramaEpisodes();
    showToast(`已保存为 ${data.episode_label} v${data.version}`);
  } catch (err) {
    showToast("校验或渲染失败: " + err.message);
  }
}

function stopDramaGeneration() {
  if (dramaAbortController) {
    dramaAbortController.abort();
    dramaAbortController = null;
  }
}

async function runDramaStreamGenerate() {
  const payload = _buildDramaRequestPayload();
  if (!payload) return;
  if (typeof ensureLlmConfigured === "function" && !(await ensureLlmConfigured())) return;

  const btn = document.getElementById("dsGenerateBtn");
  const stopBtn = document.getElementById("dsStopBtn");
  const statusEl = document.getElementById("dsStatus");
  const resultBox = document.getElementById("dsResultBox");
  const resultBody = document.getElementById("dsResultBody");

  btn.disabled = true;
  stopBtn.style.display = "inline-flex";
  statusEl.textContent = "正在调用大模型拆解导演分镜…";
  resultBox.style.display = "block";
  const emptyHint = document.getElementById("dsResultEmptyHint");
  if (emptyHint) emptyHint.style.display = "none";
  switchDramaSubTab("result");
  document.getElementById("dsResultTitle").textContent = `生成中：EP${String(payload.episode_number).padStart(2, "0")}《${payload.episode_title}》`;
  resultBody.innerHTML = '<pre class="mono" style="white-space:pre-wrap; font-size:12px; opacity:0.8;"></pre>';
  const preEl = resultBody.querySelector("pre");

  dramaAbortController = new AbortController();
  try {
    const res = await fetch("/api/drama/generate/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: dramaAbortController.signal,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buf = "";
    let eventName = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop() || "";
      for (const line of lines) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          const raw = line.slice(5).trim();
          if (!raw) continue;
          const obj = JSON.parse(raw);
          if (eventName === "chunk") {
            preEl.textContent += obj.text || "";
          } else if (eventName === "error") {
            throw new Error(obj.detail || "生成失败");
          } else if (eventName === "done") {
            currentDramaEpisode = obj;
            currentDramaMarkdown = obj.markdown || "";
            currentDramaActorMarkdown = obj.actor_markdown || "";
            currentDramaActorFilter = "";
            pendingDramaVersionTag = "";
            showDramaResult(obj);
            const starNote = obj.starred ? "，已自动设为本集最新 ★ 定稿" : "";
            statusEl.textContent = `生成完成，已自动保存为 ${obj.episode_label} v${obj.version}（${obj.shot_count} 镜${starNote}）`;
            await loadDramaProjects(activeDramaProjectId);
            await loadDramaStoryline();
          }
        }
      }
    }
  } catch (err) {
    if (err.name === "AbortError") {
      statusEl.textContent = "已手动停止生成";
    } else {
      statusEl.textContent = "生成失败: " + err.message;
      showToast("生成失败: " + err.message);
    }
  } finally {
    btn.disabled = false;
    stopBtn.style.display = "none";
    dramaAbortController = null;
  }
}

async function exportDramaToExcel() {
  if (!currentDramaEpisode || !currentDramaEpisode.plan) {
    showToast("请先生成或打开一份分镜");
    return;
  }
  try {
    const res = await fetch("/api/drama/export-xlsx", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_name: currentDramaEpisode.project_name || "剧情项目",
        episode_label: currentDramaEpisode.episode_label || "EP01",
        plan: currentDramaEpisode.plan,
      }),
    });
    if (!res.ok) throw new Error("导出失败");
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${currentDramaEpisode.project_name}_${currentDramaEpisode.episode_label}_${currentDramaEpisode.episode_title}.xlsx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast("已导出导演分镜 Excel");
  } catch (err) {
    showToast("导出 Excel 失败: " + err.message);
  }
}

async function exportDramaActorToExcel() {
  if (!currentDramaEpisode || !currentDramaEpisode.plan) {
    showToast("请先生成或打开一份分镜");
    return;
  }
  try {
    const res = await fetch("/api/drama/export-actor-xlsx", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_name: currentDramaEpisode.project_name || "剧情项目",
        episode_label: currentDramaEpisode.episode_label || "EP01",
        plan: currentDramaEpisode.plan,
      }),
    });
    if (!res.ok) throw new Error("导出失败");
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${currentDramaEpisode.project_name}_${currentDramaEpisode.episode_label}_${currentDramaEpisode.episode_title}_演员走戏本.xlsx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast("已导出演员走戏本 Excel");
  } catch (err) {
    showToast("导出演员 Excel 失败: " + err.message);
  }
}

async function previewDramaActorPdf() {
  if (!currentDramaEpisode || !currentDramaEpisode.plan) {
    showToast("请先生成或打开一份分镜");
    return;
  }
  try {
    const res = await fetch("/api/drama/export-actor-pdf", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_name: currentDramaEpisode.project_name || "剧情项目",
        episode_label: currentDramaEpisode.episode_label || "EP01",
        plan: currentDramaEpisode.plan,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "生成 PDF 失败");
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const win = window.open(url, "_blank");
    if (!win) {
      showToast("浏览器拦截了新标签页，请允许弹窗后重试");
      return;
    }
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (err) {
    showToast("查看演员 PDF 失败: " + err.message);
  }
}

async function exportDramaActorToPdf() {
  if (!currentDramaEpisode || !currentDramaEpisode.plan) {
    showToast("请先生成或打开一份分镜");
    return;
  }
  try {
    const res = await fetch("/api/drama/export-actor-pdf", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_name: currentDramaEpisode.project_name || "剧情项目",
        episode_label: currentDramaEpisode.episode_label || "EP01",
        plan: currentDramaEpisode.plan,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "导出 PDF 失败");
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${currentDramaEpisode.project_name}_${currentDramaEpisode.episode_label}_${currentDramaEpisode.episode_title}_演员走戏本.pdf`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast("已导出演员走戏本 PDF");
  } catch (err) {
    showToast("导出演员 PDF 失败: " + err.message);
  }
}

let currentDramaStorylineMarkdown = "";
let currentDramaStorylineSimpleMarkdown = "";
let currentDramaStorylineData = null;
let currentDramaStorylineSimpleMode = false;

function toggleDramaStorylineMode() {
  currentDramaStorylineSimpleMode = !currentDramaStorylineSimpleMode;
  _renderDramaStorylineView();
}

function _renderDramaStorylineView() {
  const listEl = document.getElementById("dsStorylineList");
  const metaEl = document.getElementById("dsStorylineMeta");
  const modeBtn = document.getElementById("dsStorylineModeBtn");
  if (!listEl || !metaEl) return;

  if (modeBtn) {
    modeBtn.textContent = currentDramaStorylineSimpleMode ? "📋 完整剧情版" : "💬 精简对话版";
    modeBtn.className = currentDramaStorylineSimpleMode ? "primary-btn" : "ghost-btn";
  }

  const data = currentDramaStorylineData;
  if (!data) return;
  const eps = data.episodes || [];
  if (!eps.length) {
    metaEl.textContent = `项目「${data.project_name}」暂无定稿版本`;
    listEl.innerHTML =
      '<div style="font-size:13px; color:var(--ink-muted);">暂无 ★ 定稿版本。打开任意分集并点击「☆ 标为定稿」后，这里会自动按集数顺序串起全剧剧情。</div>';
    return;
  }

  const totalMins = Math.floor((data.total_estimated_sec || 0) / 60);
  const totalRemSec = Math.round((data.total_estimated_sec || 0) % 60);
  metaEl.textContent = currentDramaStorylineSimpleMode
    ? `精简对话版 · 已串联 ${eps.length} 集 ★ 定稿（已去除字幕/动作小字，仅保留角色台词）`
    : `已串联 ${eps.length} 集 ★ 定稿 ｜ 累计约 ${totalMins} 分 ${totalRemSec} 秒`;

  if (currentDramaStorylineSimpleMode) {
    listEl.innerHTML = eps
      .map((ep) => {
        const dlgs = ep.simple_dialogues || [];
        const rows = dlgs.length
          ? dlgs
              .map(
                (d) =>
                  `<div style="font-size:16px; line-height:1.85; padding:4px 0; border-bottom:1px dashed var(--border);">
                    <strong style="color:var(--accent, #0f766e);">${_dsEsc(d.speaker)}：</strong><span style="color:var(--ink);">${_dsEsc(d.text)}</span>
                  </div>`
              )
              .join("")
          : '<div style="font-size:14px; color:var(--ink-muted);">（本集暂无对白）</div>';

        return `<div style="padding:14px 18px; border:1px solid var(--border); border-radius:10px; background:var(--surface, transparent);">
          <div style="font-size:15px; font-weight:700; color:var(--ink); margin-bottom:8px;">第 ${ep.episode_number} 集 · 《${_dsEsc(ep.episode_title)}》</div>
          <div style="display:flex; flex-direction:column; gap:2px;">${rows}</div>
        </div>`;
      })
      .join("");
    return;
  }

  listEl.innerHTML = eps
    .map((ep, idx) => {
      const isLast = idx === eps.length - 1;
      const charLine = (ep.character_states || []).length
        ? `<div style="font-size:12px; color:var(--ink-muted); margin-top:4px;"><strong>人物状态：</strong>${_dsEsc(ep.character_states.join("；"))}</div>`
        : "";
      const propLine = (ep.key_props_state || []).length
        ? `<div style="font-size:12px; color:var(--ink-muted); margin-top:2px;"><strong>道具去向：</strong>${_dsEsc(ep.key_props_state.join("；"))}</div>`
        : "";
      const scriptHtml = ep.raw_script
        ? `<details style="margin-top:8px; border-top:1px dashed var(--border); padding-top:6px;">
            <summary style="cursor:pointer; font-size:12px; color:var(--accent, #0f766e); font-weight:600;">展开查看本集完整剧本（排版）</summary>
            <div style="margin-top:8px; padding:12px 14px; border:1px solid var(--border); border-radius:8px; background:var(--surface, transparent); line-height:1.75;">
              ${formatDramaScriptPreviewHtml(ep.raw_script)}
            </div>
          </details>`
        : "";
      const connector = !isLast
        ? `<div style="text-align:center; font-size:12px; color:var(--ink-muted); margin:-4px 0;">↓ 承接下一集</div>`
        : "";

      return `<div>
        <div style="padding:14px 16px; border:1px solid var(--border); border-left:4px solid var(--accent, #0f766e); border-radius:10px; background:var(--surface, transparent);">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:6px;">
            <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
              <span class="mono" style="font-size:12px; font-weight:700; padding:2px 8px; border-radius:6px; background:var(--accent, #0f766e); color:#fff;">★ ${_dsEsc(ep.episode_label)}</span>
              <span style="font-size:15px; font-weight:700; color:var(--ink);">《${_dsEsc(ep.episode_title)}》</span>
              <span style="font-size:12px; color:var(--ink-muted);">v${ep.version}${ep.version_tag ? " · " + _dsEsc(ep.version_tag) : ""} · ${ep.shot_count}镜 · 约 ${Math.round(ep.total_estimated_sec || 0)}s</span>
            </div>
            <div style="display:flex; gap:6px; flex-wrap:wrap;">
              <button class="primary-btn" style="font-size:12px; padding:3px 10px;" onclick="runDramaEpisodeRepair('${_dsEsc(ep.filename)}', '${_dsEsc(ep.episode_label)}', '${_dsEsc(ep.episode_title)}')">✨ AI 修复此集</button>
              <button class="ghost-btn" style="font-size:12px; padding:3px 10px;" onclick="openDramaEpisode('${_dsEsc(ep.filename)}'); window.scrollTo({top: 0, behavior: 'smooth'});">打开此集</button>
            </div>
          </div>
          ${ep.episode_summary ? `<div style="font-size:13.5px; color:var(--ink); line-height:1.65;"><strong>剧情摘要：</strong>${_dsEsc(ep.episode_summary)}</div>` : ""}
          ${ep.ending_hook ? `<div style="font-size:13px; color:var(--accent, #0f766e); margin-top:4px; line-height:1.6;"><strong>结尾钩子：</strong>${_dsEsc(ep.ending_hook)}</div>` : ""}
          ${charLine}
          ${propLine}
          ${scriptHtml}
        </div>
        ${connector}
      </div>`;
    })
    .join("");
}

async function loadDramaStoryline() {
  const listEl = document.getElementById("dsStorylineList");
  const metaEl = document.getElementById("dsStorylineMeta");
  if (!listEl || !metaEl) return;
  if (!activeDramaProjectId) {
    currentDramaStorylineMarkdown = "";
    currentDramaStorylineSimpleMarkdown = "";
    currentDramaStorylineData = null;
    metaEl.textContent = "自动提取本项目所有 ★ 定稿版本，按 EP01 → EP02 顺序串联故事线";
    listEl.innerHTML = '<div style="font-size:13px; color:var(--ink-muted);">请先新建或选择一个剧集项目。</div>';
    return;
  }
  try {
    const res = await fetch(`/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/storyline`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "加载失败");

    currentDramaStorylineData = data;
    currentDramaStorylineMarkdown = data.combined_markdown || "";
    currentDramaStorylineSimpleMarkdown = data.simple_markdown || "";
    _renderDramaStorylineView();
  } catch (err) {
    listEl.innerHTML = `<div style="font-size:13px; color:var(--danger);">加载全剧串联失败：${_dsEsc(err.message)}</div>`;
  }
}

async function exportDramaStorylineSimple() {
  const data = currentDramaStorylineData;
  const eps = (data && data.episodes) || [];
  if (!eps.length) {
    showToast("暂无定稿剧情可导出");
    return;
  }
  const includeHeader = await showConfirmDialog(
    "导出精简对话版时，是否包含「第 X 集 · 集数标题」？\n\n点击「包含集数标题」将保留分集标题；点击「仅导出纯台词」将只保留「角色：台词」。",
    { title: "导出精简对话版", okText: "包含集数标题", cancelText: "仅导出纯台词" }
  );
  const lines = [];
  if (includeHeader) {
    lines.push(`${data.project_name || "剧情项目"}（精简对话版）`, "");
  }
  eps.forEach((ep) => {
    if (includeHeader) {
      lines.push(`【第 ${ep.episode_number} 集 · ${ep.episode_title}】`);
    }
    const dlgs = ep.simple_dialogues || [];
    if (dlgs.length) {
      dlgs.forEach((d) => lines.push(`${d.speaker}：${d.text}`));
    } else if (includeHeader) {
      lines.push("（本集暂无对白）");
    }
    lines.push("");
  });

  const content = lines.join("\n").trim() + "\n";
  const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${data.project_name || "剧情项目"}_精简对话版${includeHeader ? "" : "_纯台词"}.txt`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  showToast(includeHeader ? "已导出精简对话版（含集数标题）" : "已导出精简对话版（纯台词）");
}

async function runDramaEpisodeRepair(filename, epLabel, epTitle) {
  if (!activeDramaProjectId || !filename) return;
  if (typeof ensureLlmConfigured === "function" && !(await ensureLlmConfigured())) return;
  const hasAudit = Boolean((currentDramaAuditMarkdown || "").trim());
  const hint = await showPromptDialog(
    `即将基于「全剧记忆归档」${hasAudit ? "与「AI 串联体检报告」" : ""}定向修复 ${epLabel}《${epTitle}》。\n\n可输入你的额外修改要求（留空则按全剧连贯性自动修复）：`,
    "",
    { title: "AI 定向修复分集", okText: "开始修复", placeholder: "例如：加强结尾冲突、修正人物称呼…" }
  );
  if (hint === null) return; // 用户点了取消

  // 先打开此集以继承机位/器材/前作勾选，再切回编辑 Tab 流式写入修复后的剧本
  await openDramaEpisode(filename);
  pendingDramaVersionTag = "AI修复";
  switchDramaSubTab("edit");
  window.scrollTo({ top: 0, behavior: "smooth" });

  const statusEl = document.getElementById("dsStatus");
  const scriptEl = document.getElementById("dsRawScript");
  const genBtn = document.getElementById("dsGenerateBtn");
  if (genBtn) genBtn.disabled = true;
  if (statusEl) statusEl.textContent = `正在根据全剧记忆归档定向修复 ${epLabel}《${epTitle}》剧本…`;
  if (scriptEl) scriptEl.value = "";

  try {
    const res = await fetch(
      `/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/episodes/${encodeURIComponent(filename)}/repair/stream`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          audit_report: currentDramaAuditMarkdown || "",
          user_instruction: hint.trim(),
        }),
      }
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buf = "";
    let eventName = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop() || "";
      for (const line of lines) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          const raw = line.slice(5).trim();
          if (!raw) continue;
          const obj = JSON.parse(raw);
          if (eventName === "chunk") {
            if (scriptEl) {
              scriptEl.value += obj.text || "";
              scriptEl.scrollTop = scriptEl.scrollHeight;
            }
          } else if (eventName === "error") {
            throw new Error(obj.detail || "修复失败");
          } else if (eventName === "done") {
            if (statusEl) {
              statusEl.textContent = `${epLabel} 剧本修复完成！核对无误后点击「一键生成导演分镜」保存为新版本，再点「标为定稿」即可自动更新全剧记忆归档。`;
            }
            showToast(`已完成 ${epLabel} 定向修复，可一键重新生成分镜`);
          }
        }
      }
    }
  } catch (err) {
    if (statusEl) statusEl.textContent = `修复失败：${err.message}`;
    showToast("修复剧本失败: " + err.message);
  } finally {
    if (genBtn) genBtn.disabled = false;
  }
}

let currentDramaAuditMarkdown = "";
let currentDramaAuditRepairItems = [];
let repairedDramaScriptsCache = {};

function renderDramaAuditRepairConfirmBox(items) {
  const box = document.getElementById("dsStorylineRepairConfirmBox");
  if (!box) return;
  currentDramaAuditRepairItems = items || [];
  repairedDramaScriptsCache = {};
  if (!currentDramaAuditRepairItems.length) {
    box.style.display = "block";
    box.innerHTML =
      '<div style="font-size:13px; color:var(--accent, #0f766e); font-weight:600;">✅ 体检通过：当前所有定稿分集串联逻辑合格，无需强制修复。</div>';
    return;
  }

  const cards = currentDramaAuditRepairItems
    .map(
      (it, idx) => `<div id="dsAuditRepairCard_${idx}" style="padding:12px 14px; border:1px solid var(--border); border-left:4px solid var(--danger, #dc2626); border-radius:10px; background:var(--surface-soft, rgba(220,38,38,0.03));">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:6px;">
          <label style="display:flex; align-items:center; gap:8px; cursor:pointer; font-size:14px; font-weight:700; color:var(--ink);">
            <input type="checkbox" class="ds-audit-repair-chk" data-idx="${idx}" checked />
            <span>⚠️ ${_dsEsc(it.episode_label)}《${_dsEsc(it.episode_title)}》</span>
          </label>
          <button class="primary-btn" id="dsAuditRepairBtn_${idx}" style="font-size:12px; padding:4px 10px;" onclick="confirmAndRepairSingleAuditItem(${idx})">✅ 编剧确认：AI 修复此集</button>
        </div>
        <div style="font-size:13px; color:var(--danger, #dc2626); line-height:1.6;"><strong>不合格点：</strong>${_dsEsc(it.issue || "存在串联衔接问题")}</div>
        <div style="font-size:13px; color:var(--ink); margin-top:3px; line-height:1.6;"><strong>建议修改：</strong>${_dsEsc(it.fix_suggestion || "按体检报告微调衔接")}</div>
        <div id="dsAuditRepairResult_${idx}" style="display:none; margin-top:10px; padding-top:8px; border-top:1px dashed var(--border);"></div>
      </div>`
    )
    .join("");

  box.style.display = "block";
  box.innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; gap:8px; flex-wrap:wrap;">
      <div style="font-size:13px; font-weight:700; color:var(--danger, #dc2626);">
        ⚠️ 发现 ${currentDramaAuditRepairItems.length} 集存在不合格项，请编剧审核确认后再由 AI 执行修复：
      </div>
      <button class="primary-btn" id="dsAuditBatchRepairBtn" style="font-size:12px; padding:5px 12px;" onclick="confirmAndRepairAllSelectedAuditItems()">✅ 编剧确认：依次修复全部勾选集数</button>
    </div>
    <div style="display:flex; flex-direction:column; gap:10px;">${cards}</div>
  `;
}

async function _executeAuditItemRepair(idx) {
  const it = currentDramaAuditRepairItems[idx];
  if (!it || !activeDramaProjectId) return false;
  const btn = document.getElementById(`dsAuditRepairBtn_${idx}`);
  const resBox = document.getElementById(`dsAuditRepairResult_${idx}`);
  if (btn) {
    btn.disabled = true;
    btn.textContent = "AI 修复中…";
  }
  if (resBox) {
    resBox.style.display = "block";
    resBox.innerHTML = '<div style="font-size:12px; color:var(--ink-muted);">正在结合全剧记忆归档与体检意见修复本集剧本…</div>';
  }

  const instruction = `不合格问题：${it.issue}\n必须按以下要求修改：${it.fix_suggestion}`;
  let fullScript = "";
  try {
    const res = await fetch(
      `/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/episodes/${encodeURIComponent(it.filename)}/repair/stream`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          audit_report: currentDramaAuditMarkdown || "",
          user_instruction: instruction,
        }),
      }
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buf = "";
    let eventName = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop() || "";
      for (const line of lines) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          const raw = line.slice(5).trim();
          if (!raw) continue;
          const obj = JSON.parse(raw);
          if (eventName === "chunk") {
            fullScript += obj.text || "";
          } else if (eventName === "error") {
            throw new Error(obj.detail || "修复失败");
          } else if (eventName === "done") {
            fullScript = obj.script || fullScript;
          }
        }
      }
    }
    repairedDramaScriptsCache[idx] = fullScript;
    if (resBox) {
      resBox.innerHTML = `
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:8px; flex-wrap:wrap;">
          <span style="font-size:12px; font-weight:700; color:var(--accent, #0f766e);">✅ ${_dsEsc(it.episode_label)} 修复稿已就绪</span>
          <button class="primary-btn" style="font-size:12px; padding:4px 12px;" onclick="adoptRepairedAuditScript(${idx})">带入分镜区生成新版本 →</button>
        </div>
        <details>
          <summary style="cursor:pointer; font-size:12px; color:var(--ink-muted);">展开查看修复后的排版剧本</summary>
          <div style="margin-top:8px; padding:12px 14px; border:1px solid var(--border); border-radius:8px; background:var(--surface, transparent); max-height:320px; overflow-y:auto;">
            ${formatDramaScriptPreviewHtml(fullScript)}
          </div>
        </details>
      `;
    }
    if (btn) btn.textContent = "重新修复此集";
    return true;
  } catch (err) {
    if (resBox) {
      resBox.innerHTML = `<div style="font-size:12px; color:var(--danger);">修复失败：${_dsEsc(err.message)}</div>`;
    }
    if (btn) btn.textContent = "✅ 编剧确认：AI 修复此集";
    return false;
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function confirmAndRepairSingleAuditItem(idx) {
  const it = currentDramaAuditRepairItems[idx];
  if (!it) return;
  const ok = await showConfirmDialog(
    `集数：${it.episode_label}《${it.episode_title}》\n不合格点：${it.issue}\n建议修改：${it.fix_suggestion}\n\n确认授权 AI 自动修复此集吗？（不会覆盖旧定稿）`,
    { title: "编剧确认修改", okText: "授权 AI 修复" }
  );
  if (!ok) return;
  const done = await _executeAuditItemRepair(idx);
  if (done) showToast(`${it.episode_label} 已修复完成，可点击「带入分镜区生成新版本」`);
}

async function confirmAndRepairAllSelectedAuditItems() {
  const checked = Array.from(document.querySelectorAll(".ds-audit-repair-chk:checked")).map((el) =>
    parseInt(el.dataset.idx, 10)
  );
  if (!checked.length) {
    showToast("请先勾选需要修复的集数");
    return;
  }
  const summary = checked
    .map((idx) => {
      const it = currentDramaAuditRepairItems[idx];
      return `- ${it.episode_label}《${it.episode_title}》：${it.issue}`;
    })
    .join("\n");
  const ok = await showConfirmDialog(
    `以下 ${checked.length} 集存在不合格项，确认授权 AI 依次自动修复吗？\n\n${summary}\n\n（所有修复稿均需你审核后带入分镜区，绝不覆盖旧定稿）`,
    { title: "编剧批量确认修改", okText: "授权批量修复" }
  );
  if (!ok) return;

  const batchBtn = document.getElementById("dsAuditBatchRepairBtn");
  if (batchBtn) {
    batchBtn.disabled = true;
    batchBtn.textContent = "正在依次修复…";
  }
  let okCount = 0;
  for (const idx of checked) {
    const done = await _executeAuditItemRepair(idx);
    if (done) okCount += 1;
  }
  if (batchBtn) {
    batchBtn.disabled = false;
    batchBtn.textContent = "✅ 编剧确认：依次修复全部勾选集数";
  }
  showToast(`批量修复完成：成功 ${okCount}/${checked.length} 集，请逐集点击「带入分镜区」生成新版本`);
}

async function adoptRepairedAuditScript(idx) {
  const it = currentDramaAuditRepairItems[idx];
  const script = repairedDramaScriptsCache[idx];
  if (!it || !script) return;
  await openDramaEpisode(it.filename);
  pendingDramaVersionTag = "AI修复";
  switchDramaSubTab("edit");
  const scriptEl = document.getElementById("dsRawScript");
  const statusEl = document.getElementById("dsStatus");
  if (scriptEl) scriptEl.value = script;
  if (statusEl) {
    statusEl.textContent = `已带入 ${it.episode_label} 修复稿！点击「一键生成导演分镜」保存为新版本，再点「标为定稿」即可更新全剧记忆归档。`;
  }
  window.scrollTo({ top: 0, behavior: "smooth" });
  showToast(`已将 ${it.episode_label} 修复稿带入编辑区`);
}

async function runDramaStorylineAudit() {
  if (!activeDramaProjectId) {
    showToast("请先选择一个剧集项目");
    return;
  }
  if (typeof ensureLlmConfigured === "function" && !(await ensureLlmConfigured())) return;
  const btn = document.getElementById("dsStorylineAuditBtn");
  const box = document.getElementById("dsStorylineAuditBox");
  const bodyEl = document.getElementById("dsStorylineAuditBody");
  if (!btn || !box || !bodyEl) return;

  btn.disabled = true;
  btn.textContent = "体检分析中…";
  box.style.display = "block";
  currentDramaAuditMarkdown = "";
  const confirmBox = document.getElementById("dsStorylineRepairConfirmBox");
  if (confirmBox) confirmBox.style.display = "none";
  bodyEl.innerHTML = '<pre class="mono" style="white-space:pre-wrap; font-size:12px; opacity:0.85;">总编剧正在通读全剧定稿记忆归档，排查人设、道具归属与剧情连贯性…</pre>';
  const preEl = bodyEl.querySelector("pre");

  try {
    const extEl = document.getElementById("dsStorylineExternalFeedback");
    const externalFeedback = extEl ? extEl.value.trim() : "";
    const res = await fetch(`/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/storyline/audit/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ external_feedback: externalFeedback }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buf = "";
    let eventName = "";
    let started = false;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop() || "";
      for (const line of lines) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          const raw = line.slice(5).trim();
          if (!raw) continue;
          const obj = JSON.parse(raw);
          if (eventName === "chunk") {
            if (!started) {
              preEl.textContent = "";
              started = true;
            }
            const chunkText = obj.text || "";
            currentDramaAuditMarkdown += chunkText;
            preEl.textContent += chunkText;
          } else if (eventName === "error") {
            throw new Error(obj.detail || "体检失败");
          } else if (eventName === "done") {
            currentDramaAuditMarkdown = obj.report || currentDramaAuditMarkdown;
            if (typeof renderMarkdownToHtml === "function") {
              bodyEl.innerHTML = renderMarkdownToHtml(currentDramaAuditMarkdown);
            } else {
              bodyEl.textContent = currentDramaAuditMarkdown;
            }
            renderDramaAuditRepairConfirmBox(obj.repair_items || []);
            showToast(`全剧串联体检完成（已分析 ${obj.episode_count || 0} 集定稿）`);
          }
        }
      }
    }
  } catch (err) {
    bodyEl.innerHTML = `<div style="color:var(--danger); font-size:13px;">串联体检失败：${_dsEsc(err.message)}</div>`;
    showToast("串联体检失败: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "🔍 AI 串联体检";
  }
}

function copyDramaStoryline() {
  const txt = currentDramaStorylineSimpleMode
    ? currentDramaStorylineSimpleMarkdown
    : currentDramaStorylineMarkdown;
  if (!txt) {
    showToast("暂无定稿剧情可复制");
    return;
  }
  copyText(
    txt,
    currentDramaStorylineSimpleMode ? "已复制精简纯对话版" : "已复制全剧定稿剧情串联"
  );
}

async function exportDramaToObsidian(docType = "director") {
  const isActor = docType === "actor";
  const md = isActor ? currentDramaActorMarkdown : currentDramaMarkdown;
  if (!currentDramaEpisode || !md) {
    showToast("请先生成或打开一份分镜");
    return;
  }
  const dir = await ensureObsidianConfigured();
  if (!dir) return;
  try {
    const res = await fetch("/api/drama/export-obsidian", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_name: currentDramaEpisode.project_name || "剧情项目",
        episode_label: currentDramaEpisode.episode_label || "EP01",
        episode_title: currentDramaEpisode.episode_title || "未命名分集",
        markdown: md,
        doc_type: isActor ? "actor" : "director",
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "导入失败");
    showToast(`已导入 Obsidian（${isActor ? "演员版" : "导演版"}）：${data.path}`);
  } catch (err) {
    showToast("导入 Obsidian 失败: " + err.message);
  }
}

// =============================================================================
// Step 6: 剧集圣经 / 出镜人物表 / 分集大纲 + AI 编剧助手（Copilot）
// =============================================================================

let dramaBibleCharacters = [];
let dramaBibleOutlines = [];
let dramaWriterPresets = [];
let activeDramaWriterPresetId = "chief_writer";
let dramaWriterMessages = [];
let dramaWriterStreaming = false;
let dramaWriterDraftCache = {};

function renderDramaBiblePanel(proj) {
  if (!proj) return;
  const genreEl = document.getElementById("dsBibleGenre");
  const worldEl = document.getElementById("dsBibleWorld");
  const conflictEl = document.getElementById("dsBibleConflict");
  if (genreEl) genreEl.value = proj.genre_and_tone || "";
  if (worldEl) worldEl.value = proj.world_and_environment || "";
  if (conflictEl) conflictEl.value = proj.core_conflict_and_rules || "";

  dramaBibleCharacters = Array.isArray(proj.characters)
    ? proj.characters.map((c) => ({ ...c }))
    : [];
  dramaBibleOutlines = Array.isArray(proj.episode_outlines)
    ? proj.episode_outlines.map((o) => ({
        ...o,
        characters: Array.isArray(o.characters) ? [...o.characters] : [],
      }))
    : [];

  renderDramaBibleCharacters();
  renderDramaBibleOutlines();
}

function renderDramaBibleCharacters() {
  const box = document.getElementById("dsBibleCharactersList");
  if (!box) return;
  if (!dramaBibleCharacters.length) {
    box.innerHTML =
      '<div style="font-size:12px; color:var(--ink-muted);">暂无结构化人物设定。可在右侧与 AI 编剧共创并一键回填，或点击「+ 新增人物」。</div>';
    return;
  }
  box.innerHTML = dramaBibleCharacters
    .map(
      (c, idx) => `
    <div style="border:1px solid var(--border); border-radius:8px; padding:12px; background:var(--surface-soft, transparent);">
      <div style="display:flex; gap:8px; align-items:center; margin-bottom:8px; flex-wrap:wrap;">
        <input class="text-input" style="flex:1; min-width:110px; font-weight:600;" placeholder="角色姓名" value="${_dsEsc(c.name)}" onchange="updateDramaCharField(${idx}, 'name', this.value)" />
        <input class="text-input" style="width:110px;" placeholder="定位（主角/反派）" value="${_dsEsc(c.role)}" onchange="updateDramaCharField(${idx}, 'role', this.value)" />
        <button class="ghost-btn" style="font-size:11px; padding:4px 8px; color:var(--danger, #dc2626);" onclick="removeDramaCharacterRow(${idx})">删除</button>
      </div>
      <div class="form-grid-2" style="gap:8px; margin-bottom:8px;">
        <input class="text-input" style="font-size:12px;" placeholder="性格与深层缺陷/秘密" value="${_dsEsc(c.personality)}" onchange="updateDramaCharField(${idx}, 'personality', this.value)" />
        <input class="text-input" style="font-size:12px;" placeholder="阵营立场与核心动机" value="${_dsEsc(c.stance)}" onchange="updateDramaCharField(${idx}, 'stance', this.value)" />
      </div>
      <div class="form-grid-2" style="gap:8px;">
        <input class="text-input" style="font-size:12px;" placeholder="与其他角色的关系" value="${_dsEsc(c.relationships)}" onchange="updateDramaCharField(${idx}, 'relationships', this.value)" />
        <input class="text-input" style="font-size:12px;" placeholder="说话风格 / 口癖（可选）" value="${_dsEsc(c.speaking_style)}" onchange="updateDramaCharField(${idx}, 'speaking_style', this.value)" />
      </div>
    </div>`
    )
    .join("");
}

function updateDramaCharField(idx, field, val) {
  if (!dramaBibleCharacters[idx]) return;
  dramaBibleCharacters[idx][field] = val;
}

function addDramaCharacterRow() {
  dramaBibleCharacters.push({
    name: "",
    role: dramaBibleCharacters.length === 0 ? "主角" : "关键配角",
    personality: "",
    stance: "",
    relationships: "",
    speaking_style: "",
  });
  renderDramaBibleCharacters();
}

function removeDramaCharacterRow(idx) {
  dramaBibleCharacters.splice(idx, 1);
  renderDramaBibleCharacters();
}

function renderDramaBibleOutlines() {
  const box = document.getElementById("dsBibleOutlinesList");
  if (!box) return;
  if (!dramaBibleOutlines.length) {
    box.innerHTML =
      '<div style="font-size:12px; color:var(--ink-muted);">暂无分集大纲。可在右侧让 AI 编剧反向追问并生成分集大纲，或点击「+ 新增一集」。</div>';
    return;
  }
  box.innerHTML = dramaBibleOutlines
    .map(
      (o, idx) => `
    <div style="border:1px solid var(--border); border-radius:8px; padding:12px; background:var(--surface-soft, transparent);">
      <div style="display:flex; gap:8px; align-items:center; margin-bottom:8px; flex-wrap:wrap;">
        <span style="font-size:12px; font-weight:700; color:var(--accent);">第</span>
        <input class="text-input" type="number" min="1" style="width:58px; padding:4px 6px; font-size:12px;" value="${o.episode_number || idx + 1}" onchange="updateDramaOutlineField(${idx}, 'episode_number', Number(this.value) || 1)" />
        <span style="font-size:12px; font-weight:700; color:var(--accent);">集</span>
        <input class="text-input" style="flex:1; min-width:140px; font-weight:600;" placeholder="本集标题" value="${_dsEsc(o.title)}" onchange="updateDramaOutlineField(${idx}, 'title', this.value)" />
        <div style="display:flex; align-items:center; gap:4px;">
          <span style="font-size:11.5px; color:var(--ink-muted);">时长(秒)</span>
          <input class="text-input" type="number" min="15" max="1800" style="width:72px; padding:4px 6px; font-size:12px;" value="${o.target_duration_sec || 120}" onchange="updateDramaOutlineField(${idx}, 'target_duration_sec', Number(this.value) || 120)" />
        </div>
        <button class="primary-btn" style="font-size:11.5px; padding:4px 10px; white-space:nowrap;" onclick="applyDramaOutlineToEditor(${idx})">⚡ 带入拆解分镜</button>
        <button class="ghost-btn" style="font-size:11px; padding:4px 8px; color:var(--danger, #dc2626);" onclick="removeDramaOutlineRow(${idx})">删除</button>
      </div>
      <div style="margin-bottom:6px;">
        <input class="text-input" style="font-size:12px;" placeholder="出场人物（用逗号分隔，如：主角A, 反派B）" value="${_dsEsc((o.characters || []).join("、"))}" onchange="updateDramaOutlineChars(${idx}, this.value)" />
      </div>
      <div style="margin-bottom:6px;">
        <textarea class="text-input" rows="2" style="font-size:12px;" placeholder="本集核心剧情梗概与冲突节点" onchange="updateDramaOutlineField(${idx}, 'summary', this.value)">${_dsEsc(o.summary)}</textarea>
      </div>
      <div>
        <input class="text-input" style="font-size:12px;" placeholder="本集结尾悬念/反转钩子" value="${_dsEsc(o.ending_hook)}" onchange="updateDramaOutlineField(${idx}, 'ending_hook', this.value)" />
      </div>
    </div>`
    )
    .join("");
}

function updateDramaOutlineField(idx, field, val) {
  if (!dramaBibleOutlines[idx]) return;
  dramaBibleOutlines[idx][field] = val;
}

function updateDramaOutlineChars(idx, rawStr) {
  if (!dramaBibleOutlines[idx]) return;
  dramaBibleOutlines[idx].characters = String(rawStr || "")
    .split(/[、,，\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function addDramaOutlineRow() {
  const nextEp =
    dramaBibleOutlines.length > 0
      ? Math.max(...dramaBibleOutlines.map((o) => Number(o.episode_number) || 0)) + 1
      : 1;
  dramaBibleOutlines.push({
    episode_number: nextEp,
    title: `第${nextEp}集`,
    target_duration_sec: 120,
    characters: [],
    summary: "",
    ending_hook: "",
  });
  renderDramaBibleOutlines();
}

function removeDramaOutlineRow(idx) {
  dramaBibleOutlines.splice(idx, 1);
  renderDramaBibleOutlines();
}

async function saveDramaBibleFromUI() {
  if (!activeDramaProjectId) {
    showToast("请先选择或新建一个剧情项目");
    return;
  }
  const cleanChars = dramaBibleCharacters.filter((c) => (c.name || "").trim());
  const cleanOutlines = dramaBibleOutlines
    .filter((o) => (o.title || "").trim() || (o.summary || "").trim())
    .map((o, i) => ({
      episode_number: Number(o.episode_number) || i + 1,
      title: (o.title || `第${i + 1}集`).trim(),
      target_duration_sec: Math.max(15, Number(o.target_duration_sec) || 120),
      characters: Array.isArray(o.characters) ? o.characters : [],
      summary: (o.summary || "").trim(),
      ending_hook: (o.ending_hook || "").trim(),
    }));

  const payload = {
    genre_and_tone: (document.getElementById("dsBibleGenre")?.value || "").trim(),
    world_and_environment: (document.getElementById("dsBibleWorld")?.value || "").trim(),
    core_conflict_and_rules: (document.getElementById("dsBibleConflict")?.value || "").trim(),
    characters: cleanChars,
    episode_outlines: cleanOutlines,
    merge_mode: "replace",
  };
  try {
    const res = await fetch(`/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/bible`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "保存失败");
    const idx = dramaProjects.findIndex((p) => p.project_id === activeDramaProjectId);
    if (idx >= 0) dramaProjects[idx] = { ...dramaProjects[idx], ...data };
    renderDramaBiblePanel(data);
    showToast("剧集圣经、人物表与分集大纲已保存！");
  } catch (err) {
    showToast("保存剧集设定失败: " + err.message);
  }
}

function applyDramaOutlineToEditor(idx) {
  const o = dramaBibleOutlines[idx];
  if (!o) return;
  const epNumEl = document.getElementById("dsEpNumber");
  const epTitleEl = document.getElementById("dsEpTitle");
  const epDurEl = document.getElementById("dsEpDuration");
  const rawEl = document.getElementById("dsRawScript");

  if (epNumEl) epNumEl.value = o.episode_number || idx + 1;
  if (epTitleEl) epTitleEl.value = o.title || `第${o.episode_number || idx + 1}集`;
  if (epDurEl) epDurEl.value = o.target_duration_sec || 120;

  const lines = [
    `《${o.title || "未命名分集"}》（目标时长：${o.target_duration_sec || 120}秒）`,
  ];
  if (o.characters && o.characters.length) {
    lines.push(`【出场人物】${o.characters.join("、")}`);
  }
  lines.push("");
  lines.push("【本集核心剧情与冲突】");
  lines.push(o.summary || "（请补充本集具体对话与动作细节）");
  if (o.ending_hook) {
    lines.push("");
    lines.push(`【结尾悬念钩子】${o.ending_hook}`);
  }
  if (rawEl) rawEl.value = lines.join("\n");

  switchDramaSubTab("edit");
  showToast(`已将第 ${o.episode_number || idx + 1} 集大纲（${o.target_duration_sec || 120}秒）带入剧本与生成页！`);
}

async function loadDramaWriterPresets() {
  try {
    const res = await fetch("/api/drama/assistant/presets");
    const data = await res.json();
    dramaWriterPresets = data.presets || [];
    if (dramaWriterPresets.length && !dramaWriterPresets.some((p) => p.id === activeDramaWriterPresetId)) {
      activeDramaWriterPresetId = dramaWriterPresets[0].id;
    }
    renderDramaWriterPresetDropdown();
  } catch (err) {
    console.warn("加载 AI 编剧预设失败:", err);
  }
}

function renderDramaWriterPresetDropdown() {
  const labelEl = document.getElementById("dsWriterPresetDropdownLabel");
  const menuEl = document.getElementById("dsWriterPresetDropdownMenu");
  if (!menuEl) return;
  const active = dramaWriterPresets.find((p) => p.id === activeDramaWriterPresetId) || dramaWriterPresets[0];
  if (labelEl && active) {
    labelEl.textContent = active.name;
  }
  menuEl.innerHTML = dramaWriterPresets
    .map((p) => {
      const isCur = p.id === (active ? active.id : "");
      return `<button type="button" class="ss-dropdown-item${isCur ? " active" : ""}" onclick="selectDramaWriterPreset('${_dsEsc(p.id)}')">
        <span class="ss-dropdown-item-title">${_dsEsc(p.name)}</span>
        ${p.description ? `<span class="ss-dropdown-item-desc">${_dsEsc(p.description)}</span>` : ""}
      </button>`;
    })
    .join("");
}

function toggleDramaWriterDropdown(e) {
  if (e) e.stopPropagation();
  const dd = document.getElementById("dsWriterPresetDropdown");
  if (!dd) return;
  const isOpen = dd.classList.contains("open");
  document.querySelectorAll(".ss-dropdown.open").forEach((el) => el.classList.remove("open"));
  if (!isOpen) dd.classList.add("open");
}

function selectDramaWriterPreset(presetId) {
  activeDramaWriterPresetId = presetId;
  renderDramaWriterPresetDropdown();
  const dd = document.getElementById("dsWriterPresetDropdown");
  if (dd) dd.classList.remove("open");
  const preset = dramaWriterPresets.find((p) => p.id === presetId);
  if (preset) {
    showToast(`已切换编剧角色：${preset.name}`);
  }
}

function openDramaWriterPresetsInSettings() {
  if (typeof openSettingsModal === "function") {
    openSettingsModal("prompts");
  }
  setTimeout(() => {
    if (typeof switchSettingsPromptSubTab === "function") {
      switchSettingsPromptSubTab("drama_writer");
    }
  }, 60);
}

async function loadDramaWriterPresetsForSettings() {
  await loadDramaWriterPresets();
  renderDramaWriterPresetSettingsList();
  if (dramaWriterPresets.length) {
    const curId = document.getElementById("dsWriterPresetEditId")?.value;
    const target = dramaWriterPresets.find((p) => p.id === curId) || dramaWriterPresets[0];
    selectDramaWriterPresetForEdit(target.id);
  }
}

function renderDramaWriterPresetSettingsList() {
  const listEl = document.getElementById("dsWriterPresetSettingsList");
  if (!listEl) return;
  const curId = document.getElementById("dsWriterPresetEditId")?.value || "";
  listEl.innerHTML = dramaWriterPresets
    .map((p) => {
      const isCur = p.id === curId;
      const badge = p.is_builtin ? (p.is_customized ? "已定制" : "内置") : "自定义";
      return `<button type="button" class="ghost-btn"
        style="width:100%; text-align:left; padding:8px 10px; font-size:12px; display:flex; justify-content:space-between; align-items:center; gap:6px; ${
          isCur ? "border-color:var(--accent); background:var(--surface-soft, rgba(180,140,80,0.08)); color:var(--ink); font-weight:600;" : ""
        }"
        onclick="selectDramaWriterPresetForEdit('${_dsEsc(p.id)}')">
        <span style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${_dsEsc(p.name)}</span>
        <span style="font-size:10.5px; color:var(--ink-muted); flex-shrink:0;">${badge}</span>
      </button>`;
    })
    .join("");
}

function selectDramaWriterPresetForEdit(presetId) {
  const p = dramaWriterPresets.find((x) => x.id === presetId);
  if (!p) return;
  const idEl = document.getElementById("dsWriterPresetEditId");
  const nameEl = document.getElementById("dsWriterPresetEditName");
  const descEl = document.getElementById("dsWriterPresetEditDesc");
  const promptEl = document.getElementById("dsWriterPresetEditPrompt");
  const delBtn = document.getElementById("dsWriterPresetDeleteBtn");
  if (idEl) idEl.value = p.id;
  if (nameEl) nameEl.value = p.name || "";
  if (descEl) descEl.value = p.description || "";
  if (promptEl) promptEl.value = p.system_prompt || "";
  if (delBtn) {
    delBtn.style.display = p.is_builtin && !p.is_customized ? "none" : "inline-flex";
    delBtn.textContent = p.is_builtin ? "恢复出厂默认" : "删除预设";
  }
  renderDramaWriterPresetSettingsList();
}

function createNewDramaWriterPresetDraft() {
  const idEl = document.getElementById("dsWriterPresetEditId");
  const nameEl = document.getElementById("dsWriterPresetEditName");
  const descEl = document.getElementById("dsWriterPresetEditDesc");
  const promptEl = document.getElementById("dsWriterPresetEditPrompt");
  const delBtn = document.getElementById("dsWriterPresetDeleteBtn");
  if (idEl) idEl.value = "";
  if (nameEl) nameEl.value = "";
  if (descEl) descEl.value = "";
  if (promptEl) promptEl.value = "";
  if (delBtn) delBtn.style.display = "none";
  renderDramaWriterPresetSettingsList();
  if (nameEl) nameEl.focus();
}

async function saveCurrentDramaWriterPreset() {
  const id = (document.getElementById("dsWriterPresetEditId")?.value || "").trim();
  const name = (document.getElementById("dsWriterPresetEditName")?.value || "").trim();
  const description = (document.getElementById("dsWriterPresetEditDesc")?.value || "").trim();
  const system_prompt = (document.getElementById("dsWriterPresetEditPrompt")?.value || "").trim();
  if (!name || system_prompt.length < 5) {
    showToast("请填写编剧角色名称与至少 5 字的系统提示词");
    return;
  }
  try {
    const res = await fetch("/api/drama/assistant/presets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, name, description, system_prompt }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "保存失败");
    dramaWriterPresets = data.presets || [];
    renderDramaWriterPresetDropdown();
    if (data.preset?.id) {
      selectDramaWriterPresetForEdit(data.preset.id);
    }
    showToast("AI 编剧角色提示词已保存！");
  } catch (err) {
    showToast("保存编剧预设失败: " + err.message);
  }
}

async function deleteCurrentDramaWriterPreset() {
  const id = (document.getElementById("dsWriterPresetEditId")?.value || "").trim();
  if (!id) return;
  try {
    const res = await fetch(`/api/drama/assistant/presets/${encodeURIComponent(id)}`, {
      method: "DELETE",
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "操作失败");
    dramaWriterPresets = data.presets || [];
    renderDramaWriterPresetDropdown();
    if (dramaWriterPresets.length) {
      const target = dramaWriterPresets.find((p) => p.id === id) || dramaWriterPresets[0];
      selectDramaWriterPresetForEdit(target.id);
    }
    showToast(data.message || "已更新");
  } catch (err) {
    showToast("操作失败: " + err.message);
  }
}

function startNewDramaWriterSession() {
  dramaWriterMessages = [];
  dramaWriterDraftCache = {};
  const box = document.getElementById("dsWriterMessages");
  if (box) {
    box.innerHTML = `<div class="ss-msg assistant">
      已开启新对话！你可以直接告诉我你的故事灵感，我会先<strong>反向追问你关键细节</strong>（主角动机、人物性格与立场、环境限制、每集时长与反转钩子），聊透后一键生成可回填的「剧集圣经 + 人物表 + 分集大纲」。
    </div>`;
  }
}

function handleDramaWriterKeydown(e) {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendDramaWriterMessage();
  }
}

function sendDramaWriterQuickPrompt(text) {
  const inp = document.getElementById("dsWriterInput");
  if (inp) inp.value = text;
  sendDramaWriterMessage();
}

function _extractDramaDraftFromText(text) {
  const matches = [...String(text || "").matchAll(/```json\s*([\s\S]*?)```/gi)];
  for (let i = matches.length - 1; i >= 0; i--) {
    try {
      const parsed = JSON.parse(matches[i][1].trim());
      if (
        parsed &&
        typeof parsed === "object" &&
        (parsed.type === "drama_bible_draft" ||
          parsed.characters ||
          parsed.episode_outlines ||
          parsed.genre_and_tone)
      ) {
        return parsed;
      }
    } catch (_) {
      // 忽略尚未闭合的流式 JSON
    }
  }
  return null;
}

function _renderDramaDraftCardHtml(draftId, draft) {
  const charCount = Array.isArray(draft.characters) ? draft.characters.length : 0;
  const epCount = Array.isArray(draft.episode_outlines) ? draft.episode_outlines.length : 0;
  const parts = [];
  if (draft.genre_and_tone) parts.push(`题材：${_dsEsc(draft.genre_and_tone)}`);
  if (charCount) parts.push(`人物：${charCount} 位`);
  if (epCount) parts.push(`分集大纲：${epCount} 集`);
  return `
    <div style="margin-top:10px; padding:10px 12px; border:1px solid var(--accent); border-radius:8px; background:var(--surface);">
      <div style="font-size:12px; font-weight:700; color:var(--accent); margin-bottom:4px;">📋 剧集大纲与人物拟回填方案</div>
      ${draft.summary ? `<div style="font-size:12px; color:var(--ink); margin-bottom:6px;">${_dsEsc(draft.summary)}</div>` : ""}
      <div style="font-size:11.5px; color:var(--ink-muted); margin-bottom:8px;">${parts.join(" ｜ ") || "包含剧集设定更新"}</div>
      <div style="display:flex; gap:8px; flex-wrap:wrap;">
        <button class="primary-btn" style="font-size:11.5px; padding:4px 10px;" onclick="applyDramaDraftToProject('${draftId}', 'replace')">覆盖填入项目</button>
        <button class="ghost-btn" style="font-size:11.5px; padding:4px 10px;" onclick="applyDramaDraftToProject('${draftId}', 'append')">增量追加</button>
      </div>
    </div>`;
}

async function applyDramaDraftToProject(draftId, mergeMode) {
  const draft = dramaWriterDraftCache[draftId];
  if (!draft) return;
  if (!activeDramaProjectId) {
    showToast("请先在顶部选择或新建一个剧情项目，再回填大纲");
    return;
  }
  const payload = {
    logline: draft.logline ?? null,
    genre_and_tone: draft.genre_and_tone ?? null,
    world_and_environment: draft.world_and_environment ?? null,
    core_conflict_and_rules: draft.core_conflict_and_rules ?? null,
    recurring_locations: draft.recurring_locations ?? null,
    characters: Array.isArray(draft.characters) ? draft.characters : null,
    episode_outlines: Array.isArray(draft.episode_outlines) ? draft.episode_outlines : null,
    merge_mode: mergeMode || "replace",
  };
  try {
    const res = await fetch(`/api/drama/projects/${encodeURIComponent(activeDramaProjectId)}/bible`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "回填失败");
    const idx = dramaProjects.findIndex((p) => p.project_id === activeDramaProjectId);
    if (idx >= 0) dramaProjects[idx] = { ...dramaProjects[idx], ...data };
    renderDramaBiblePanel(data);
    showToast(mergeMode === "append" ? "已增量追加到当前项目设定与分集大纲！" : "已覆盖填入当前项目设定与分集大纲！");
  } catch (err) {
    showToast("回填项目失败: " + err.message);
  }
}

async function sendDramaWriterMessage() {
  if (dramaWriterStreaming) return;
  if (typeof ensureLlmConfigured === "function" && !(await ensureLlmConfigured())) {
    return;
  }
  const inp = document.getElementById("dsWriterInput");
  const box = document.getElementById("dsWriterMessages");
  const sendBtn = document.getElementById("dsWriterSendBtn");
  const text = (inp?.value || "").trim();
  if (!text) return;

  dramaWriterMessages.push({ role: "user", content: text });
  if (inp) inp.value = "";

  const userEl = document.createElement("div");
  userEl.className = "ss-msg user";
  userEl.textContent = text;
  box.appendChild(userEl);

  const aiEl = document.createElement("div");
  aiEl.className = "ss-msg assistant";
  aiEl.innerHTML = '<span style="color:var(--ink-muted);">AI 编剧正在思考...</span>';
  box.appendChild(aiEl);
  box.scrollTop = box.scrollHeight;

  dramaWriterStreaming = true;
  if (sendBtn) sendBtn.disabled = true;

  let fullReply = "";
  try {
    const presetId = activeDramaWriterPresetId || "chief_writer";
    const includeCtx = document.getElementById("dsWriterIncludeCtx")?.checked !== false;
    const res = await fetch("/api/drama/assistant/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        messages: dramaWriterMessages,
        preset_id: presetId,
        project_id: activeDramaProjectId || "",
        include_project_context: includeCtx,
      }),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `HTTP ${res.status}`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop() || "";
      for (const part of parts) {
        const lines = part.split("\n");
        let evt = "message";
        let dataStr = "";
        for (const l of lines) {
          if (l.startsWith("event:")) evt = l.slice(6).trim();
          else if (l.startsWith("data:")) dataStr += l.slice(5).trim();
        }
        if (!dataStr) continue;
        try {
          const obj = JSON.parse(dataStr);
          if (evt === "delta" && obj.content) {
            fullReply += obj.content;
            // 隐藏原始 JSON 块，保持对话区清爽
            const cleanDisplay = fullReply.replace(/```json[\s\S]*?(```|$)/gi, "").trim();
            aiEl.innerHTML = _dsEsc(cleanDisplay || "正在整理结构化大纲方案...").replace(/\n/g, "<br>");
            box.scrollTop = box.scrollHeight;
          } else if (evt === "error") {
            throw new Error(obj.message || "对话出错");
          }
        } catch (parseErr) {
          if (evt === "error") throw parseErr;
        }
      }
    }

    dramaWriterMessages.push({ role: "assistant", content: fullReply });
    const draft = _extractDramaDraftFromText(fullReply);
    if (draft) {
      const draftId = `draft_${Date.now()}`;
      dramaWriterDraftCache[draftId] = draft;
      aiEl.insertAdjacentHTML("beforeend", _renderDramaDraftCardHtml(draftId, draft));
      box.scrollTop = box.scrollHeight;
    }
  } catch (err) {
    aiEl.innerHTML = `<span style="color:var(--danger, #dc2626);">请求失败：${_dsEsc(err.message)}</span>`;
  } finally {
    dramaWriterStreaming = false;
    if (sendBtn) sendBtn.disabled = false;
  }
}
