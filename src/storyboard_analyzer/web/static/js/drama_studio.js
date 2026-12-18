/* Step 6: Drama Studio — Project-based Drama Storyboard & Sequel Workspace */

let dramaProjects = [];
let activeDramaProjectId = "";
let activeDramaEpisodes = [];
let currentDramaEpisode = null;
let currentDramaMarkdown = "";
let dramaEditProjectId = "";
let dramaAbortController = null;

function _dsEsc(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function initDramaStudioView() {
  await loadDramaProjects();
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

  await loadDramaEpisodes();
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

async function loadDramaEpisodes() {
  if (!activeDramaProjectId) return;
  const q = (document.getElementById("dsEpisodeSearch")?.value || "").trim();
  const starredOnly = !!document.getElementById("dsStarredOnly")?.checked;
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (starredOnly) params.set("starred_only", "true");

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
  if (!activeDramaEpisodes.length) {
    listEl.innerHTML =
      '<div style="font-size:12px; color:var(--ink-muted);">暂无匹配的分集记录。在左侧粘贴剧本生成第 1 集吧！</div>';
    return;
  }
  listEl.innerHTML = activeDramaEpisodes
    .map((ep) => {
      const isCurrent = currentDramaEpisode && currentDramaEpisode.filename === ep.filename;
      const starMark = ep.starred ? "★ " : "";
      return `<div onclick="openDramaEpisode('${_dsEsc(ep.filename)}')" style="cursor:pointer; padding:10px 12px; border:1px solid ${isCurrent ? "var(--accent)" : "var(--border)"}; border-radius:10px; background:${isCurrent ? "var(--surface-soft, rgba(128,128,128,0.08))" : "transparent"};">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
          <span style="font-size:13px; font-weight:600; color:var(--ink);">${starMark}${_dsEsc(ep.episode_label)} · v${ep.version}</span>
          <span style="font-size:11px; color:var(--ink-muted);">${ep.shot_count}镜 · ${Math.round(ep.total_estimated_sec || 0)}s</span>
        </div>
        <div style="font-size:12px; color:var(--ink); margin-top:4px; font-weight:500;">${_dsEsc(ep.episode_title)}</div>
        ${ep.episode_summary ? `<div style="font-size:11px; color:var(--ink-muted); margin-top:4px; line-height:1.4;">${_dsEsc(ep.episode_summary)}</div>` : ""}
        <div style="font-size:11px; color:var(--ink-muted); margin-top:4px;">${_dsEsc(ep.created_at)}</div>
      </div>`;
    })
    .join("");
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
  box.style.display = "block";
  document.getElementById("dsResultTitle").textContent =
    `${data.episode_label} · v${data.version}《${data.episode_title}》`;
  const starBtn = document.getElementById("dsStarBtn");
  starBtn.textContent = data.starred ? "★ 已定稿" : "☆ 标为定稿";
  const bodyEl = document.getElementById("dsResultBody");
  if (typeof renderMarkdownToHtml === "function") {
    bodyEl.innerHTML = renderMarkdownToHtml(data.markdown || "");
  } else {
    bodyEl.textContent = data.markdown || "";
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
    showToast(data.starred ? "已标为 ★ 定稿版本" : "已取消定稿标记");
    await loadDramaEpisodes();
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
  document.getElementById("dsSequelPrevHook").textContent = hookParts.join(" ｜ ");
  document.getElementById("dsSequelDurationInput").value = currentDramaEpisode.target_duration_sec || 160;
  document.getElementById("dsSequelIdeaInput").value = "";
  document.getElementById("dsSequelDraftArea").value = "";
  document.getElementById("dsSequelDraftBox").style.display = "none";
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
  const btn = document.getElementById("dsWriteSequelBtn");
  const statusEl = document.getElementById("dsSequelStatus");
  const draftBox = document.getElementById("dsSequelDraftBox");
  const draftArea = document.getElementById("dsSequelDraftArea");
  const nextNum = (currentDramaEpisode.episode_number || 1) + 1;

  btn.disabled = true;
  btn.textContent = "执笔写作中…";
  statusEl.textContent = "编剧大师正在按实拍格式流式撰写续集完整剧本…";
  draftBox.style.display = "block";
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
            statusEl.textContent = "续集剧本初稿已完成！可直接修改，满意后点「采纳并去生成分镜 →」";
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

  const btn = document.getElementById("dsGenerateBtn");
  const stopBtn = document.getElementById("dsStopBtn");
  const statusEl = document.getElementById("dsStatus");
  const resultBox = document.getElementById("dsResultBox");
  const resultBody = document.getElementById("dsResultBody");

  btn.disabled = true;
  stopBtn.style.display = "inline-flex";
  statusEl.textContent = "正在调用大模型拆解导演分镜…";
  resultBox.style.display = "block";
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
            showDramaResult(obj);
            statusEl.textContent = `生成完成，已自动保存为 ${obj.episode_label} v${obj.version}（${obj.shot_count} 镜）`;
            await loadDramaProjects(activeDramaProjectId);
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

async function exportDramaToObsidian() {
  if (!currentDramaEpisode || !currentDramaMarkdown) {
    showToast("请先生成或打开一份分镜");
    return;
  }
  try {
    const res = await fetch("/api/drama/export-obsidian", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_name: currentDramaEpisode.project_name || "剧情项目",
        episode_label: currentDramaEpisode.episode_label || "EP01",
        episode_title: currentDramaEpisode.episode_title || "未命名分集",
        markdown: currentDramaMarkdown,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "导入失败");
    showToast(`已导入 Obsidian：${data.path}`);
  } catch (err) {
    showToast("导入 Obsidian 失败: " + err.message);
  }
}
