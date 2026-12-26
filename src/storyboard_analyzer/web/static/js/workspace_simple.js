/* FrameMind 简约创作工作台（对接真实会话、项目、流式生成与导出接口） */
(function () {
  "use strict";

  const SW = {
    user: null,
    deployMode: "local",
    view: "home", // home | script | idea | actor | video | works | shot
    projects: [],
    activeProject: null,
    activeEpisode: null,
    activeEpisodeList: [],
    activeShotIdx: 0,
    shotTab: "one", // one | list | actor
    actorFilter: "",
    editingShotId: null,
    afterGenTab: "one",
    demoShotIdx: 0,
    demoPlaying: false,
    demoTimer: null,
    generating: false,
    genStatus: "idle", // idle | running | success | error | aborted | incomplete
    abortCtrl: null,
    lastError: "",
    pendingClientTaskId: "",
    // 草稿与重试复用状态（防止失败重试产生孤立空项目）
    scriptDraft: {
      text: "",
      duration: 30,
      people: "单人自拍",
      device: "手机竖屏",
      title: "",
      notes: "",
      projectId: "",
    },
    ideaDraft: {
      prompt: "",
      genre: "剧情短片",
      result: "",
      incomplete: false,
    },
    // 本地视频观察笔记状态（按视频指纹隔离）
    videoKey: "default",
    videoName: "",
    videoObjectUrl: "",
    videoNotes: [],
    worksQuery: "",
    worksComposing: false,
    // 当前分集的内存进度缓存（服务端 + localStorage 双写）
    progressCache: {},
  };

  // 专业景别缩写 -> 普通创作者易懂的中文名称
  const SHOT_SIZE_CN = {
    ECU: "大特写（只拍眼神/手部细节）",
    CU: "特写（拍头部与表情）",
    MCU: "近景（胸部以上）",
    MS: "中景（腰部以上）",
    MLS: "中全景（膝盖以上）",
    LS: "全景（拍到全身与环境）",
    WS: "远景（交代大环境）",
    EWS: "大远景（宽阔环境）",
    OTS: "过肩镜头（从对面肩膀后拍）",
    POV: "第一人称主观视角",
    INSERT: "细节插入镜头",
  };

  function formatShotSizeCn(raw) {
    const code = String(raw || "MS").trim().toUpperCase();
    return SHOT_SIZE_CN[code] || String(raw || "中景（腰部以上）");
  }

  function formatTimecode(sec) {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function parseEpisodeLabel(ep) {
    if (ep && ep.episode_label) return ep.episode_label;
    const fname = String((ep && (ep.episode_file || ep.filename)) || "");
    const m = fname.match(/ep(\d+)/i);
    if (m) return `EP${String(Number(m[1])).padStart(2, "0")}`;
    return "EP01";
  }

  function parseEpisodeVersion(ep) {
    if (ep && ep.version) return `v${ep.version}`;
    const fname = String((ep && (ep.episode_file || ep.filename)) || "");
    const m = fname.match(/_v(\d+)/i);
    if (m) return `v${m[1]}`;
    return "v1";
  }

  function formatEpisodeOptionLabel(item) {
    const epLbl = item.episode_label || parseEpisodeLabel(item);
    const title = item.episode_title || item.filename || "未命名分集";
    const ver = parseEpisodeVersion(item);
    const tag = item.version_tag ? ` · ${item.version_tag}` : "";
    const star = item.starred ? " · 定稿" : "";
    return `${epLbl} · ${title} · ${ver}${tag}${star}`;
  }

  // 官方公开示例《CC 的店》（仅作示例展示，不伪造个人历史、不扣次）
  const OFFICIAL_DEMO = {
    title: "《CC 的店》示例 · 离婚三年，前婆婆来送钥匙",
    shots: [
      {
        shot_id: 1,
        shot_size: "ECU",
        estimated_duration_sec: 4,
        camera_angle_and_movement: "手机俯拍45度固定，离桌面约30cm",
        visual_and_acting: "一串旧钥匙啪地拍在账本旁的桌面上，手干脆收回",
        speaker: "CC",
        acting_cue: "不抬头看对方，拍完停顿2秒制造压迫感",
        dialogue: "（无台词/静默）",
        audio_and_rhythm: "清脆钥匙拍桌干声，作为前3秒钩子",
      },
      {
        shot_id: 2,
        shot_size: "MCU",
        estimated_duration_sec: 5,
        camera_angle_and_movement: "手机平拍齐眼高度，三脚架固定",
        visual_and_acting: "CC 慢慢抬眼看向对面，嘴角带着极淡的克制笑意",
        speaker: "CC",
        acting_cue: "语速放慢，克制冷静",
        dialogue: "妈，这把钥匙三年前你就该收回去的。",
        audio_and_rhythm: "安静环境音，台词后留1秒停顿",
      },
      {
        shot_id: 3,
        shot_size: "MCU",
        estimated_duration_sec: 5,
        camera_angle_and_movement: "同高度反打，切到对面角色",
        visual_and_acting: "前婆婆眼神闪躲了一下，随即强撑理直气壮坐直身体",
        speaker: "前婆婆",
        acting_cue: "先心虚后嘴硬，语速偏快",
        dialogue: "那时候不是怕你一个人守着店不方便嘛……",
        audio_and_rhythm: "略微急促的语气形成节奏对比",
      },
      {
        shot_id: 4,
        shot_size: "CU",
        estimated_duration_sec: 4,
        camera_angle_and_movement: "近景特写，推近到人物眼神",
        visual_and_acting: "CC 用指尖把钥匙轻轻推回桌子中央，眼神平静坚定",
        speaker: "CC",
        acting_cue: "轻推钥匙，尾音利落收住",
        dialogue: "现在更方便了，门锁我上周换新的了。",
        audio_and_rhythm: "钥匙摩擦桌面轻响，留2秒静默钩子结束",
      },
    ],
  };

  function esc(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(msg) {
    const el = document.getElementById("swToast");
    if (!el) return;
    el.textContent = msg;
    el.style.display = "block";
    clearTimeout(SW._toastTimer);
    SW._toastTimer = setTimeout(() => {
      el.style.display = "none";
    }, 2800);
  }

  function currentUidKey() {
    return SW.user ? String(SW.user.id) : "anon";
  }

  function draftStorageKey() {
    return `fm_simple_draft_v2_${currentUidKey()}`;
  }

  function ideaDraftStorageKey() {
    return `fm_simple_idea_v2_${currentUidKey()}`;
  }

  function lastShotStorageKey() {
    return `fm_simple_last_shot_v1_${currentUidKey()}`;
  }

  function videoNotesStorageKey(videoKey) {
    return `fm_simple_vnotes_v1_${currentUidKey()}_${videoKey || "default"}`;
  }

  function progressStorageKey(projectId, epFile) {
    const safePid = String(projectId || "").trim();
    const safeEp = String(epFile || "").trim();
    if (!safePid || !safeEp) return "";
    return `fm_simple_prog_v2_${currentUidKey()}_${safePid}_${safeEp}`;
  }

  function legacyProgressStorageKey(projectId, epFile) {
    return `fm_simple_prog_v1_${currentUidKey()}_${projectId}_${epFile || "demo"}`;
  }

  function loadLocalDraft() {
    try {
      const raw = localStorage.getItem(draftStorageKey());
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") {
          SW.scriptDraft = { ...SW.scriptDraft, ...parsed };
        }
      }
      const rawIdea = localStorage.getItem(ideaDraftStorageKey());
      if (rawIdea) {
        const parsedIdea = JSON.parse(rawIdea);
        if (parsedIdea && typeof parsedIdea === "object") {
          SW.ideaDraft = { ...SW.ideaDraft, ...parsedIdea };
        }
      }
    } catch (_) {}
  }

  function saveLocalDraft() {
    try {
      localStorage.setItem(draftStorageKey(), JSON.stringify(SW.scriptDraft));
    } catch (_) {
      toast("草稿本地暂存失败，请检查浏览器存储空间");
    }
  }

  function saveIdeaDraft() {
    try {
      localStorage.setItem(ideaDraftStorageKey(), JSON.stringify(SW.ideaDraft));
    } catch (_) {
      toast("灵感草稿本地暂存失败，请检查浏览器存储空间");
    }
  }

  function loadVideoNotes(videoKey) {
    try {
      const raw = localStorage.getItem(videoNotesStorageKey(videoKey));
      const arr = raw ? JSON.parse(raw) : [];
      SW.videoNotes = Array.isArray(arr) ? arr : [];
    } catch (_) {
      SW.videoNotes = [];
    }
  }

  function saveVideoNotes() {
    try {
      localStorage.setItem(videoNotesStorageKey(SW.videoKey), JSON.stringify(SW.videoNotes));
    } catch (_) {
      toast("视频观察笔记保存失败");
    }
  }

  function getProgressState(projectId, epFile) {
    const key = progressStorageKey(projectId, epFile);
    if (!key) return { done_shots: {}, retake_shots: {}, current_shot_idx: 0, view_mode: "one" };
    if (SW.progressCache[key]) return SW.progressCache[key];
    try {
      const raw = localStorage.getItem(key);
      if (raw) {
        const p = JSON.parse(raw);
        if (p && typeof p === "object") {
          const st = {
            done_shots: p.done_shots || {},
            retake_shots: p.retake_shots || {},
            current_shot_idx: Number(p.current_shot_idx || 0),
            view_mode: p.view_mode || "one",
          };
          SW.progressCache[key] = st;
          return st;
        }
      }
      // 兼容旧版 v1 本地进度格式
      const legacy = localStorage.getItem(legacyProgressStorageKey(projectId, epFile));
      if (legacy) {
        const lm = JSON.parse(legacy);
        if (lm && typeof lm === "object") {
          const st = { done_shots: lm, retake_shots: {}, current_shot_idx: 0, view_mode: "one" };
          SW.progressCache[key] = st;
          return st;
        }
      }
    } catch (_) {}
    return { done_shots: {}, retake_shots: {}, current_shot_idx: 0, view_mode: "one" };
  }

  function saveProgressState(projectId, epFile, state, syncServer = true) {
    const key = progressStorageKey(projectId, epFile);
    if (!key) return;
    // 强制 done 与 retake 互斥
    const cleanRetake = {};
    Object.keys(state.retake_shots || {}).forEach((k) => {
      if (state.retake_shots[k]) cleanRetake[String(k)] = true;
    });
    const cleanDone = {};
    Object.keys(state.done_shots || {}).forEach((k) => {
      if (state.done_shots[k] && !cleanRetake[String(k)]) cleanDone[String(k)] = true;
    });
    const clean = {
      done_shots: cleanDone,
      retake_shots: cleanRetake,
      current_shot_idx: Math.max(0, Number(state.current_shot_idx || 0)),
      view_mode: state.view_mode || "one",
      pendingSync: Boolean(state.pendingSync),
    };
    SW.progressCache[key] = clean;
    try {
      localStorage.setItem(key, JSON.stringify(clean));
      if (projectId !== "official_demo") {
        localStorage.setItem(
          lastShotStorageKey(),
          JSON.stringify({ project_id: projectId, episode_file: epFile, tab: clean.view_mode })
        );
      }
    } catch (_) {}

    if (syncServer && projectId && epFile && projectId !== "official_demo" && epFile !== "cc_demo") {
      clean.pendingSync = true;
      try {
        localStorage.setItem(key, JSON.stringify(clean));
      } catch (_) {}
      fetch(`/api/drama/projects/${encodeURIComponent(projectId)}/episodes/${encodeURIComponent(epFile)}/progress`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          done_shots: cleanDone,
          retake_shots: cleanRetake,
          current_shot_idx: clean.current_shot_idx,
          view_mode: clean.view_mode,
        }),
      })
        .then((res) => {
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          clean.pendingSync = false;
          SW.progressCache[key] = clean;
          try {
            localStorage.setItem(key, JSON.stringify(clean));
          } catch (_) {}
        })
        .catch(() => {
          toast("已保存在本机，联网后将自动重试同步");
        });
    }
  }

  function getQuotaSummary() {
    if (!SW.user) return { label: "未登录", remaining: null, isUnlimited: false, isVip: false, canGenerate: false };
    const ent = SW.user.entitlement || {};
    if (SW.user.role === "admin" || ent.is_unlimited) {
      return { label: "管理员 · 无限额度", remaining: 999999, isUnlimited: true, isVip: false, canGenerate: true };
    }
    if (ent.is_paid_vip) {
      const until = ent.vip_until ? `（至 ${ent.vip_until}）` : "";
      return { label: `付费 VIP${until}`, remaining: 999999, isUnlimited: true, isVip: true, canGenerate: true };
    }
    if (ent.is_gift_vip) {
      const until = ent.vip_until ? `（至 ${ent.vip_until}）` : "";
      return { label: `体验 VIP${until}`, remaining: 999999, isUnlimited: true, isVip: true, canGenerate: true };
    }
    const rem = Number(ent.free_remaining ?? 0);
    return { label: `免费剩余 ${rem} 次`, remaining: rem, isUnlimited: false, isVip: false, canGenerate: rem > 0 };
  }

  // 解析旧链接片段（#step-1 / #step-6?subtab=...）与简约路由（含 #shot?project=...&ep=... 刷新恢复）
  async function resolveInitialRoute() {
    const rawHash = (window.location.hash || "").replace(/^#/, "");
    const [hashBase, hashQuery] = rawHash.split("?");
    const hashParams = new URLSearchParams(hashQuery || "");
    const params = new URLSearchParams(window.location.search);
    if (params.get("sample") === "cc") {
      openOfficialDemo();
      return true;
    }
    if (!hashBase) {
      SW.view = "home";
      return false;
    }
    if (hashBase.startsWith("step-1")) {
      SW.view = "video";
    } else if (hashBase.startsWith("step-6")) {
      if (rawHash.includes("subtab=writer")) SW.view = "idea";
      else if (rawHash.includes("view=actor") || rawHash.includes("subtab=result")) SW.view = "actor";
      else SW.view = "script";
    } else if (hashBase === "shot") {
      const pid = hashParams.get("project") || "";
      const epFile = hashParams.get("ep") || "";
      const tab = hashParams.get("tab") || "one";
      if (pid === "official_demo") {
        openOfficialDemo(tab);
        return true;
      }
      if (pid) {
        const ok = await openProjectEpisode(pid, epFile, tab, false);
        if (ok) return true;
      }
      // 刷新 #shot 但无参数时，优先从服务端或本地恢复最近拍摄的作品
      const restored = await tryRestoreLastShot();
      if (restored) return true;
      SW.view = "works";
    } else if (["home", "script", "idea", "actor", "video", "works"].includes(hashBase)) {
      SW.view = hashBase;
    } else {
      SW.view = "home";
    }
    return false;
  }

  async function tryRestoreLastShot() {
    try {
      if (SW.user) {
        const res = await fetch("/api/drama/progress/latest");
        if (res.ok) {
          const data = await res.json();
          if (data.progress && data.progress.project_id) {
            return await openProjectEpisode(
              data.progress.project_id,
              data.progress.episode_file,
              data.progress.view_mode || "one",
              false
            );
          }
        }
      }
    } catch (_) {}
    try {
      const raw = localStorage.getItem(lastShotStorageKey());
      if (raw) {
        const last = JSON.parse(raw);
        if (last && last.project_id) {
          return await openProjectEpisode(last.project_id, last.episode_file || "", last.tab || "one", false);
        }
      }
    } catch (_) {}
    return false;
  }

  function updateShotHashUrl() {
    if (SW.view !== "shot" || !SW.activeEpisode) return;
    const pid = SW.activeEpisode.project_id || "";
    const ep = SW.activeEpisode.episode_file || "";
    const tab = SW.shotTab || "one";
    try {
      history.replaceState(
        {},
        "",
        `/workspace/simple#shot?project=${encodeURIComponent(pid)}&ep=${encodeURIComponent(ep)}&tab=${encodeURIComponent(tab)}`
      );
    } catch (_) {}
  }

  function go(viewName) {
    SW.view = viewName;
    SW.lastError = "";
    SW.editingShotId = null;
    try {
      if (viewName === "shot" && SW.activeEpisode) {
        updateShotHashUrl();
      } else {
        history.replaceState({}, "", `/workspace/simple#${viewName}`);
      }
    } catch (_) {}
    renderAll();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function switchToProWorkspace() {
    if (!SW.user || !(SW.user.workspace_policy && SW.user.workspace_policy.can_use_pro)) {
      toast("当前账号暂未开放专业工作台");
      return;
    }
    saveLocalDraft();
    try {
      await fetch("/api/auth/workspace-mode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: "pro" }),
      });
    } catch (_) {}
    window.location.href = "/workspace/pro";
  }

  async function loadUserAndProjects() {
    try {
      const [meRes, accessRes] = await Promise.all([
        fetch("/api/auth/me"),
        fetch("/api/access/status"),
      ]);
      if (accessRes.ok) {
        const ad = await accessRes.json();
        SW.deployMode = ad.deploy_mode || "local";
      }
      if (meRes.ok) {
        const md = await meRes.json();
        SW.user = md.user || null;
      }
    } catch (_) {}

    // 公网未登录时弹出统一登录框，保留原目标且绝不自动发起付费生成
    if (SW.deployMode === "public" && !SW.user) {
      renderTopBar();
      renderDock();
      const target = window.location.pathname + window.location.search + window.location.hash;
      if (window.FMAuth && typeof window.FMAuth.openAuth === "function") {
        window.FMAuth.openAuth("login", target);
      }
    }

    loadLocalDraft();
    await fetchProjects();
  }

  async function fetchProjects() {
    if (SW.deployMode === "public" && !SW.user) {
      SW.projects = [];
      return;
    }
    try {
      const res = await fetch("/api/drama/projects");
      if (res.ok) {
        const list = await res.json();
        SW.projects = Array.isArray(list) ? list : [];
      }
    } catch (_) {
      SW.projects = [];
    }
  }

  function renderTopBar() {
    const bar = document.getElementById("swTopBar");
    if (!bar) return;
    const quota = getQuotaSummary();
    const canPro = Boolean(SW.user && SW.user.workspace_policy && SW.user.workspace_policy.can_use_pro);
    const isAdmin = Boolean(SW.user && SW.user.role === "admin");

    bar.innerHTML = `
      <a class="sw-brand" href="/" title="返回首页">
        <svg viewBox="0 0 38 38" aria-hidden="true">
          <path d="M5 13V7Q5 4 8 4H15M24 4H30Q33 4 33 7V13M5 25V31Q5 34 8 34H15M24 34H30Q33 34 33 31V25" fill="none" stroke="#ef582e" stroke-width="3.5" stroke-linecap="round"/>
          <path d="M14 11.5Q14 9.7 16 10.8L28 18Q29.6 19 28 20L16 27.2Q14 28.3 14 26.5Z" fill="#ef582e"/>
        </svg>
        <span>FrameMind</span>
      </a>
      <nav class="sw-nav" aria-label="主导航">
        <button class="sw-nav-item ${["home", "script", "idea", "actor", "video", "shot"].includes(SW.view) ? "on" : ""}" onclick="SWApp.go('home')">开始创作</button>
        <button class="sw-nav-item ${SW.view === "works" ? "on" : ""}" onclick="SWApp.go('works')">我的作品</button>
        <a class="sw-nav-item" href="/cocreate">共创空间</a>
        <a class="sw-nav-item" href="/account">个人中心</a>
      </nav>
      <div class="row" style="gap:8px; flex-wrap:nowrap;">
        ${SW.user ? `<span class="sw-pill ${quota.remaining === 0 ? "warn" : ""}">${esc(quota.label)}</span>` : ""}
        ${canPro ? `<button class="sw-btn sm" onclick="SWApp.switchToPro()">专业模式</button>` : ""}
        ${isAdmin ? `<a class="sw-btn sm" href="/ops">运营后台</a>` : ""}
        ${
          SW.user
            ? `<a class="sw-avatar" href="/account" title="${esc(SW.user.nickname || SW.user.username)}">${esc((SW.user.nickname || SW.user.username || "创").slice(0, 1))}</a>`
            : `<button class="sw-btn main sm" onclick="SWApp.openLogin()">登录 / 注册</button>`
        }
      </div>
    `;
  }

  function renderDock() {
    const dock = document.getElementById("swDock");
    if (!dock) return;
    dock.innerHTML = `
      <button class="${["home", "script", "idea", "actor", "video", "shot"].includes(SW.view) ? "on" : ""}" onclick="SWApp.go('home')"><span>✨</span><span>创作</span></button>
      <button class="${SW.view === "works" ? "on" : ""}" onclick="SWApp.go('works')"><span>📁</span><span>作品</span></button>
      <a href="/cocreate"><span>💬</span><span>共创</span></a>
      <a href="/account"><span>👤</span><span>我的</span></a>
    `;
  }

  function renderHome() {
    const demoShot = OFFICIAL_DEMO.shots[SW.demoShotIdx] || OFFICIAL_DEMO.shots[0];
    const recentHtml = SW.projects.length
      ? `<div class="sw-grid">${SW.projects
          .slice(0, 6)
          .map(
            (p) => `
          <div class="sw-card" style="padding:18px; display:flex; flex-direction:column; gap:8px;">
            <div class="spread">
              <strong style="font-size:16px;">${esc(p.name)}</strong>
              <span class="micro">${p.episode_count || 0} 集</span>
            </div>
            <p class="muted" style="margin:0; font-size:13px;">${esc(p.logline || p.recurring_locations || "点击继续查看或拍摄分镜")}</p>
            <div class="row" style="margin-top:auto; padding-top:8px;">
              <button class="sw-btn main sm" onclick="SWApp.openProjectLatest('${esc(p.project_id)}')">继续拍摄</button>
              <button class="sw-btn sm" onclick="SWApp.openProjectActor('${esc(p.project_id)}')">演员台本</button>
            </div>
          </div>`
          )
          .join("")}</div>`
      : `<div class="sw-card" style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:14px;">
          <div>
            <strong>还没有个人作品？先看看官方示例《CC 的店》</strong>
            <div class="muted">查看示例不消耗任何额度，你也可以直接粘贴一句话生成自己的第一份清单。</div>
          </div>
          <div class="row">
            <button class="sw-btn sm" onclick="SWApp.openOfficialDemo()">打开《CC 的店》示例</button>
            <button class="sw-btn main sm" onclick="SWApp.go('script')">写我的第一份清单</button>
          </div>
        </div>`;

    return `
      <section class="sw-hero">
        <div>
          <div class="micro" style="color:var(--deep); font-weight:650;">✦ 创作者简约工作台</div>
          <h1>把一句话变成<span class="accent">能照着拍</span>的分镜清单</h1>
          <div class="sw-tiles">
            <button class="sw-tile" onclick="SWApp.go('script')">
              <span class="sw-tile-badge">最快出片</span>
              <div class="sw-tile-icon">📝</div>
              <h3>我有文案</h3>
              <p>粘贴台词或故事，直接拆出机位、动作与秒数</p>
            </button>
            <button class="sw-tile" onclick="SWApp.go('idea')">
              <div class="sw-tile-icon">💡</div>
              <h3>我有一个想法</h3>
              <p>给一句灵感，AI 编剧先帮你写出可拍草稿</p>
            </button>
            <button class="sw-tile" onclick="SWApp.go('actor')">
              <div class="sw-tile-icon">🎭</div>
              <h3>制作演员台本</h3>
              <p>按角色提取纯台词与表演提示，零扣次导出 PDF</p>
            </button>
            <button class="sw-tile" onclick="SWApp.go('video')">
              <div class="sw-tile-icon">🎬</div>
              <h3>拆解参考视频</h3>
              <p>上传参考片，记录镜头观察笔记与拍摄灵感</p>
            </button>
          </div>
        </div>

        <div class="sw-demo-card">
          <div class="sw-demo-screen">
            <div class="spread">
              <span style="font-size:12px; padding:3px 10px; border-radius:999px; background:rgba(0,0,0,0.45);">官方示例 · 第 ${demoShot.shot_id} / ${OFFICIAL_DEMO.shots.length} 镜</span>
              <span class="num" style="font-size:12px; opacity:0.85;">${demoShot.estimated_duration_sec}s · ${esc(demoShot.shot_size)}</span>
            </div>
            <div>
              <div style="font-size:13px; color:#ffb499; font-weight:650; margin-bottom:4px;">机位：${esc(demoShot.camera_angle_and_movement)}</div>
              <div style="font-size:16px; font-weight:700; margin-bottom:6px;">${esc(demoShot.visual_and_acting)}</div>
              <div style="font-size:13px; opacity:0.88;">台词：${esc(demoShot.dialogue)}</div>
            </div>
          </div>
          <div class="sw-demo-strip">
            ${OFFICIAL_DEMO.shots
              .map(
                (s, i) => `
              <button class="sw-demo-shot ${i === SW.demoShotIdx ? "on" : ""}" onclick="SWApp.selectDemoShot(${i})">
                <div style="font-weight:700;">第 ${s.shot_id} 镜</div>
                <div style="opacity:0.75; font-size:11px;">${s.estimated_duration_sec}s · ${esc(s.shot_size)}</div>
              </button>`
              )
              .join("")}
          </div>
          <div class="spread" style="margin-top:12px;">
            <span style="font-size:12.5px; opacity:0.8;">${esc(OFFICIAL_DEMO.title)}</span>
            <button class="sw-btn main sm" onclick="SWApp.openOfficialDemo()">体验逐镜拍摄</button>
          </div>
        </div>
      </section>

      <section style="border-top:1px solid var(--line); padding-top:24px;">
        <div class="spread" style="margin-bottom:14px;">
          <h2 style="margin:0; font-size:21px;">最近创作</h2>
          ${SW.projects.length ? `<button class="sw-btn sm" onclick="SWApp.go('works')">查看全部作品</button>` : ""}
        </div>
        ${recentHtml}
      </section>
    `;
  }

  function renderScriptEditor() {
    const d = SW.scriptDraft;
    const trimmedLen = (d.text || "").trim().length;
    const missing = Math.max(0, 10 - trimmedLen);
    const quota = getQuotaSummary();
    const costTip =
      SW.user && !quota.isUnlimited
        ? quota.remaining === 0
          ? `<div class="sw-notice err">当前剩余额度为 0 次，无法发起新生成；你的文案已自动保留，可随时查看历史作品或打开官方示例。</div>`
          : `<div class="sw-notice">本次生成消耗 <strong>1 次</strong>额度（当前剩余 <strong>${quota.remaining} 次</strong>）。失败或中断会自动退回。</div>`
        : "";

    return `
      <div class="row" style="margin-bottom:14px;">
        <button class="sw-btn sm" onclick="SWApp.go('home')">← 返回工作台</button>
        <span class="muted">我有文案 → 一键拆解逐镜拍摄清单</span>
      </div>

      <div class="sw-card stack">
        <div class="spread">
          <div>
            <h2 style="margin:0; font-size:24px;">粘贴你的文案或故事</h2>
            <p class="muted" style="margin:4px 0 0;">无需提前建项目或填集号，写完直接出第一镜机位、动作与台词。</p>
          </div>
          <div class="row">
            <button class="sw-btn sm" onclick="SWApp.fillSampleScript()">填入示例文案</button>
            <button class="sw-btn sm" onclick="SWApp.clearScriptDraft()">清空</button>
          </div>
        </div>

        ${costTip}
        ${SW.lastError ? `<div class="sw-notice err">${esc(SW.lastError)}</div>` : ""}

        <div>
          <div class="spread" style="margin-bottom:6px;">
            <label class="sw-label" for="swScriptText" style="margin:0;">文案内容 *</label>
            <span class="micro" id="swScriptCharHint">${
              missing > 0 ? `还差 ${missing} 字即可开始生成（至少 10 字）` : `已输入 ${trimmedLen} 字 · 草稿已自动暂存`
            }</span>
          </div>
          <textarea id="swScriptText" class="sw-textarea" rows="7" placeholder="例如：雨夜打烊，我刚翻过门牌，门缝里就滑进来一把旧钥匙……" oninput="SWApp.onScriptInput(this.value)">${esc(d.text)}</textarea>
        </div>

        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:14px;">
          <div>
            <label class="sw-label">目标时长（秒）</label>
            <div class="choices" style="margin-bottom:8px;">
              ${[15, 30, 60]
                .map(
                  (sec) =>
                    `<button type="button" class="sw-choice ${Number(d.duration) === sec ? "on" : ""}" onclick="SWApp.setScriptOpt('duration', ${sec})">${sec} 秒</button>`
                )
                .join("")}
            </div>
            <input class="sw-input" type="number" min="15" max="1800" value="${d.duration}" onchange="SWApp.setScriptOpt('duration', Math.max(15, Math.min(1800, Number(this.value) || 30)))" placeholder="自定义 15~1800 秒" />
          </div>

          <div>
            <label class="sw-label">拍摄人数</label>
            <div class="choices">
              ${["单人自拍", "双人对戏", "三人以上"]
                .map(
                  (v) =>
                    `<button type="button" class="sw-choice ${d.people === v ? "on" : ""}" onclick="SWApp.setScriptOpt('people', '${v}')">${v}</button>`
                )
                .join("")}
            </div>
          </div>

          <div>
            <label class="sw-label">拍摄设备与画幅</label>
            <div class="choices">
              ${["手机竖屏", "手机横屏", "相机横屏"]
                .map(
                  (v) =>
                    `<button type="button" class="sw-choice ${d.device === v ? "on" : ""}" onclick="SWApp.setScriptOpt('device', '${v}')">${v}</button>`
                )
                .join("")}
            </div>
          </div>
        </div>

        <details style="border:1px solid var(--line); border-radius:11px; padding:10px 14px; background:var(--soft);">
          <summary style="cursor:pointer; font-size:13.5px; font-weight:650;">可选：自定义作品标题与额外拍摄要求</summary>
          <div class="stack" style="margin-top:12px;">
            <div>
              <label class="sw-label" for="swScriptTitle">作品标题（留空自动取文案前段）</label>
              <input id="swScriptTitle" class="sw-input" value="${esc(d.title)}" oninput="SWApp.setScriptOpt('title', this.value, true)" placeholder="如：雨夜旧钥匙" />
            </div>
            <div>
              <label class="sw-label" for="swScriptNotes">额外拍摄要求</label>
              <input id="swScriptNotes" class="sw-input" value="${esc(d.notes)}" oninput="SWApp.setScriptOpt('notes', this.value, true)" placeholder="如：尽量固定机位、多给手部与道具特写" />
            </div>
          </div>
        </details>

        <div class="sw-submit-bar spread">
          <span class="muted" id="swGenProgress">${
            SW.generating ? "正在为你拆解逐镜机位、动作与台词，请稍候..." : "提交后将直接进入逐镜拍摄视图"
          }</span>
          <div class="row">
            ${
              SW.generating
                ? `<button class="sw-btn danger" onclick="SWApp.stopGeneration()">停止生成</button>`
                : `<button class="sw-btn main" id="swGenSubmitBtn" onclick="SWApp.submitScriptGeneration()" ${
                    missing > 0 ? "disabled" : ""
                  }>生成拍摄清单${SW.user && !quota.isUnlimited ? "（消耗 1 次）" : ""}</button>`
            }
          </div>
        </div>
      </div>
    `;
  }

  function renderIdeaView() {
    const d = SW.ideaDraft;
    const quota = getQuotaSummary();
    return `
      <div class="row" style="margin-bottom:14px;">
        <button class="sw-btn sm" onclick="SWApp.go('home')">← 返回工作台</button>
        <span class="muted">我有一个想法 → AI 编剧先写可拍草稿</span>
      </div>
      <div class="sw-card stack">
        <div>
          <h2 style="margin:0; font-size:24px;">丢给我一句灵感</h2>
          <p class="muted" style="margin:4px 0 0;">生成后可自由修改，确认满意再一键带入「我有文案」拆解分镜。</p>
        </div>
        ${
          SW.user && !quota.isUnlimited && quota.remaining === 0
            ? `<div class="sw-notice err">当前剩余额度为 0 次，无法发起新生成；你的灵感与草稿已自动保存，可继续编辑或查看历史作品。</div>`
            : SW.user && !quota.isUnlimited && quota.remaining === 1
            ? `<div class="sw-notice">提示：你当前只剩 <strong>1 次</strong>额度，写剧本和生成分镜会分别消耗 1 次。如果你已有文案，建议直接去「我有文案」生成分镜。</div>`
            : ""
        }
        ${SW.lastError ? `<div class="sw-notice err">${esc(SW.lastError)}</div>` : ""}
        <div>
          <label class="sw-label">题材类型</label>
          <div class="choices">
            ${["剧情短片", "口播分享", "生活记录"]
              .map(
                (g) =>
                  `<button type="button" class="sw-choice ${d.genre === g ? "on" : ""}" onclick="SWApp.setIdeaGenre('${g}')">${g}</button>`
              )
              .join("")}
          </div>
        </div>
        <div>
          <label class="sw-label" for="swIdeaPrompt">一句话灵感 *</label>
          <textarea id="swIdeaPrompt" class="sw-textarea" style="min-height:110px;" placeholder="例如：深夜便利店打烊前，前任来买一杯热美式，两人谁也没提三年前的分手……" oninput="SWApp.onIdeaPromptInput(this.value)">${esc(d.prompt)}</textarea>
        </div>
        <div class="row">
          ${
            SW.generating
              ? `<button class="sw-btn danger" onclick="SWApp.stopGeneration()">停止生成</button>`
              : `<button class="sw-btn main" onclick="SWApp.generateIdeaDraft()" ${
                  SW.user && !quota.canGenerate ? "disabled" : ""
                }>生成可拍剧本草稿${SW.user && !quota.isUnlimited ? "（消耗 1 次）" : ""}</button>`
          }
        </div>
        ${
          d.result
            ? `<div class="stack" style="border-top:1px solid var(--line); padding-top:16px;">
                ${
                  d.incomplete
                    ? `<div class="sw-notice err">⚠️ 上次生成未正常完成（连接中断或已停止），以下为已保留的部分草稿，请核对补充或重新生成。</div>`
                    : ""
                }
                <div class="spread">
                  <label class="sw-label" style="margin:0;">生成的剧本草稿（可直接编辑，自动暂存）</label>
                  <div class="row">
                    <button class="sw-btn sm" onclick="SWApp.copyText(SWApp.getIdeaResult())">复制草稿</button>
                    <button class="sw-btn main sm" onclick="SWApp.sendIdeaToScript()">用这段做分镜（不扣次带入）→</button>
                  </div>
                </div>
                <textarea class="sw-textarea" rows="8" oninput="SWApp.onIdeaResultInput(this.value)">${esc(d.result)}</textarea>
              </div>`
            : ""
        }
      </div>
    `;
  }

  function renderActorEntryView() {
    return `
      <div class="row" style="margin-bottom:14px;">
        <button class="sw-btn sm" onclick="SWApp.go('home')">← 返回工作台</button>
        <span class="muted">制作演员台本（直接复用已有分镜，读取与导出 0 扣次）</span>
      </div>
      <div class="sw-card stack">
        <h2 style="margin:0; font-size:24px;">选择作品生成角色台本</h2>
        <p class="muted" style="margin:0;">演员台本自动屏蔽摄影术语，只保留镜号、原台词与表演动作提示。</p>
        ${
          SW.projects.length
            ? `<div class="sw-grid">${SW.projects
                .map(
                  (p) => `
                <div class="sw-card" style="padding:16px;">
                  <strong>${esc(p.name)}</strong>
                  <p class="muted" style="margin:6px 0 12px;">${p.episode_count || 0} 集可用</p>
                  <button class="sw-btn main sm" onclick="SWApp.openProjectActor('${esc(p.project_id)}')">打开演员台本</button>
                </div>`
                )
                .join("")}</div>`
            : `<div class="sw-notice">你还没有已生成的分镜作品。可以先看《CC 的店》台本示例，或去「我有文案」生成你的第一份分镜。</div>`
        }
        <div class="row">
          <button class="sw-btn" onclick="SWApp.openOfficialDemo('actor')">查看《CC 的店》演员台本示例</button>
          <button class="sw-btn main" onclick="SWApp.goScriptForActor()">粘贴剧本生成分镜与台本</button>
        </div>
      </div>
    `;
  }

  function renderVideoNotesHtml() {
    if (!SW.videoNotes.length) {
      return `<p class="muted">暂无观察笔记。记下的思路可一键带入文案创作，点击时间码可跳转视频位置。</p>`;
    }
    return `
      <div class="stack" style="gap:8px;">
        ${SW.videoNotes
          .map(
            (n, i) => `
          <div class="spread" style="padding:10px 12px; border:1px solid var(--line); border-radius:10px; background:var(--soft); gap:8px;">
            <div class="grow" style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
              ${
                n.timeSec !== null && n.timeSec !== undefined
                  ? `<button type="button" class="sw-btn sm" onclick="SWApp.seekVideoTo(${Number(n.timeSec)})" title="点击跳转到该时间点">⏱ ${esc(formatTimecode(n.timeSec))}</button>`
                  : ""
              }
              <span>${esc(typeof n === "string" ? n : n.text)}</span>
            </div>
            <div class="row" style="gap:6px;">
              <button type="button" class="sw-btn sm" onclick="SWApp.editVideoNote(${i})">编辑</button>
              <button type="button" class="sw-btn sm" onclick="SWApp.removeVideoNote(${i})">删除</button>
            </div>
          </div>`
          )
          .join("")}
        <div class="row">
          <button type="button" class="sw-btn sm" onclick="SWApp.copyVideoNotes()">复制全部笔记</button>
          <button type="button" class="sw-btn main sm" onclick="SWApp.sendNotesToScript()">把笔记带入文案创作 →</button>
        </div>
      </div>
    `;
  }

  function renderVideoView() {
    return `
      <div class="row" style="margin-bottom:14px;">
        <button class="sw-btn sm" onclick="SWApp.go('home')">← 返回工作台</button>
        <span class="muted">参考视频本地预览与镜头观察笔记</span>
      </div>
      <div class="sw-card stack">
        <h2 style="margin:0; font-size:24px;">参考视频本地预览与观察笔记</h2>
        <div class="sw-notice">
          ${
            SW.deployMode === "public"
              ? "说明：当前简约版支持纯浏览器本地预览视频与记录带时间码的镜头观察笔记（视频不上传服务器，按视频文件自动隔离保存笔记）。"
              : "说明：当前简约版支持本地即时预览与时间码笔记；如需完整自动切镜与 3x3 拼图拆解，可切换至专业工作台使用。"
          }
        </div>
        <div>
          <label class="sw-label" for="swLocalVideoFile">选择参考视频（本地浏览器即时预览）</label>
          <input id="swLocalVideoFile" type="file" accept="video/mp4,video/quicktime,video/webm,video/x-matroska" class="sw-input" onchange="SWApp.onLocalVideoSelected(this)" />
          ${SW.videoName ? `<div class="micro" style="margin-top:6px;">当前视频：${esc(SW.videoName)}</div>` : ""}
        </div>
        <video id="swVideoPreview" controls style="${SW.videoObjectUrl ? "display:block;" : "display:none;"} width:100%; max-height:360px; border-radius:12px; background:#141715;" ${SW.videoObjectUrl ? `src="${esc(SW.videoObjectUrl)}"` : ""}></video>
        <div class="row">
          <input id="swVideoNoteInput" class="sw-input grow" placeholder="记一条镜头观察（自动附带当前播放时间码，如：推近特写配合音效转场）" onkeydown="if(event.key==='Enter'){event.preventDefault();SWApp.addVideoNote();}" />
          <button type="button" class="sw-btn main sm" onclick="SWApp.addVideoNote()">记一条笔记</button>
        </div>
        <div id="swVideoNotesArea">${renderVideoNotesHtml()}</div>
      </div>
    `;
  }

  function renderWorksGridHtml() {
    const q = (SW.worksQuery || "").trim().toLowerCase();
    const filtered = SW.projects.filter(
      (p) => !q || (p.name || "").toLowerCase().includes(q) || (p.logline || "").toLowerCase().includes(q)
    );
    if (filtered.length) {
      return `<div class="sw-grid">${filtered
        .map(
          (p) => `
        <div class="sw-card" style="padding:18px; display:flex; flex-direction:column; gap:10px;">
          <div class="spread">
            <strong style="font-size:16.5px;">${esc(p.name)}</strong>
            <span class="micro">${p.episode_count || 0} 集</span>
          </div>
          <p class="muted" style="margin:0;">${esc(p.logline || p.recurring_locations || "暂无简介")}</p>
          <div class="row" style="margin-top:auto;">
            <button class="sw-btn main sm" onclick="SWApp.openProjectLatest('${esc(p.project_id)}')">继续拍摄</button>
            <button class="sw-btn sm" onclick="SWApp.openProjectActor('${esc(p.project_id)}')">演员台本</button>
            <button class="sw-btn danger sm" onclick="SWApp.deleteProject('${esc(p.project_id)}', '${esc(p.name)}')">删除</button>
          </div>
        </div>`
        )
        .join("")}</div>`;
    }
    return `<div class="sw-card" style="text-align:center; padding:36px 20px;">
        <h3>${q ? "没有找到匹配的作品" : "还没有个人作品"}</h3>
        <p class="muted">${q ? "换个关键词或重置筛选试试" : "粘贴一句文案，60 秒内生成你的第一份逐镜拍摄清单"}</p>
        <div class="row" style="justify-content:center; margin-top:14px;">
          ${q ? `<button class="sw-btn" onclick="SWApp.resetWorksSearch()">重置筛选</button>` : `<button class="sw-btn" onclick="SWApp.openOfficialDemo()">看《CC 的店》示例</button>`}
          <button class="sw-btn main" onclick="SWApp.go('script')">立即创作</button>
        </div>
      </div>`;
  }

  function renderWorksView() {
    const q = (SW.worksQuery || "").trim();
    return `
      <div class="spread" style="margin-bottom:16px;">
        <h2 style="margin:0; font-size:26px;">我的作品</h2>
        <button class="sw-btn main sm" onclick="SWApp.go('script')">+ 新建拍摄清单</button>
      </div>
      <div class="row" style="margin-bottom:16px;">
        <input id="swWorksSearchInput" class="sw-input grow" value="${esc(SW.worksQuery)}" placeholder="搜索作品标题或简介..." oncompositionstart="SWApp.onWorksCompStart()" oncompositionend="SWApp.onWorksCompEnd(this.value)" oninput="SWApp.onWorksSearch(this.value)" />
        <button id="swWorksResetBtn" class="sw-btn sm" style="${q ? "" : "display:none;"}" onclick="SWApp.resetWorksSearch()">重置筛选</button>
      </div>
      <div id="swWorksResultArea">${renderWorksGridHtml()}</div>
    `;
  }

  function renderShotWorkspace() {
    const ep = SW.activeEpisode;
    const shots = (ep && ep.plan && Array.isArray(ep.plan.shots)) ? ep.plan.shots : [];
    if (!shots.length) {
      return `<div class="sw-card"><p class="muted">当前作品暂无分镜数据。</p><button class="sw-btn main" onclick="SWApp.go('works')">前往我的作品</button></div>`;
    }
    const isDemo = Boolean(ep.isDemo);
    const pid = ep.project_id || "";
    const epFile = ep.episode_file || "";
    const prog = getProgressState(pid, epFile);
    const doneMap = prog.done_shots || {};
    const retakeMap = prog.retake_shots || {};
    const doneCount = shots.filter((s) => doneMap[String(s.shot_id)]).length;
    const retakeCount = shots.filter((s) => retakeMap[String(s.shot_id)]).length;
    const allDone = doneCount === shots.length && shots.length > 0 && retakeCount === 0;
    const totalSec = shots.reduce((acc, s) => acc + (Number(s.estimated_duration_sec) || 0), 0);

    const idx = Math.max(0, Math.min(shots.length - 1, SW.activeShotIdx));
    const cur = shots[idx];
    const isCurDone = Boolean(doneMap[String(cur.shot_id)]);
    const isCurRetake = Boolean(retakeMap[String(cur.shot_id)]);
    const isEditing = SW.editingShotId !== null && Number(SW.editingShotId) === Number(cur.shot_id);

    const speakers = [...new Set(shots.map((s) => (s.speaker || "").trim()).filter((x) => x && x !== "无台词"))];

    const epSelectorHtml =
      !isDemo && SW.activeEpisodeList.length > 1
        ? `<select class="sw-input" style="width:auto; min-width:150px; padding:6px 10px; font-size:13px;" onchange="SWApp.switchEpisode(this.value)" title="切换分集或历史版本">
            ${SW.activeEpisodeList
              .map((item) => {
                const fn = item.filename || "";
                const lbl = formatEpisodeOptionLabel(item);
                return `<option value="${esc(fn)}" ${fn === epFile ? "selected" : ""}>${esc(lbl)}</option>`;
              })
              .join("")}
          </select>`
        : "";

    let bodyHtml = "";
    if (SW.shotTab === "one") {
      const doneBannerHtml = allDone
        ? `<div class="sw-card" style="background:linear-gradient(135deg, #f0fdf4, #ecfeff); border-color:#86efac;">
            <div class="spread" style="flex-wrap:wrap; gap:10px;">
              <div>
                <h3 style="margin:0 0 4px; color:#166534;">🎉 全部 ${shots.length} 个镜头已拍完！</h3>
                <div class="muted">预计成片总时长约 ${Math.round(totalSec)} 秒${retakeCount ? ` · 其中 ${retakeCount} 镜标记了需重拍` : " · 无待重拍镜头"}</div>
              </div>
              <div class="row">
                ${!isDemo ? `<button class="sw-btn sm" onclick="SWApp.exportActorPdf(false)">导出演员台本</button>` : ""}
                ${!isDemo ? `<button class="sw-btn main sm" onclick="SWApp.exportDirectorXlsx()">导出完整分镜 Excel</button>` : ""}
              </div>
            </div>
          </div>`
        : "";

      const editFormHtml = isEditing
        ? `<div class="sw-card stack" style="border-color:var(--accent, #ef582e); background:var(--soft);">
            <div class="spread">
              <strong>编辑第 ${cur.shot_id} 镜（不消耗额度，实时同步分镜与演员台本）</strong>
              <button class="sw-btn sm" onclick="SWApp.cancelEditShot()">取消</button>
            </div>
            <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:10px;">
              <div>
                <label class="sw-label">预计秒数</label>
                <input id="swEditDur" class="sw-input" type="number" min="1" max="300" step="0.5" value="${Number(cur.estimated_duration_sec || 3)}" />
              </div>
              <div>
                <label class="sw-label">角色名</label>
                <input id="swEditSpeaker" class="sw-input" value="${esc(cur.speaker || "")}" placeholder="如：店主 / 小明" />
              </div>
              <div>
                <label class="sw-label">景别</label>
                <input id="swEditSize" class="sw-input" value="${esc(cur.shot_size || "MS")}" placeholder="如：CU / MS / WS" />
              </div>
            </div>
            <div>
              <label class="sw-label">手机摆放位置与机位拍法</label>
              <input id="swEditCam" class="sw-input" value="${esc(cur.camera_angle_and_movement || "")}" />
            </div>
            <div>
              <label class="sw-label">人物站位与画面动作</label>
              <textarea id="swEditVisual" class="sw-textarea" rows="2">${esc(cur.visual_and_acting || "")}</textarea>
            </div>
            <div>
              <label class="sw-label">当前镜头台词</label>
              <textarea id="swEditDialogue" class="sw-textarea" rows="2">${esc(cur.dialogue || "")}</textarea>
            </div>
            <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:10px;">
              <div>
                <label class="sw-label">人物表演与注意事项</label>
                <input id="swEditCue" class="sw-input" value="${esc(cur.acting_cue || "")}" />
              </div>
              <div>
                <label class="sw-label">保留什么声音</label>
                <input id="swEditAudio" class="sw-input" value="${esc(cur.audio_and_rhythm || "")}" />
              </div>
            </div>
            <div class="row" style="justify-content:flex-end;">
              <button class="sw-btn sm" onclick="SWApp.cancelEditShot()">取消</button>
              <button class="sw-btn main sm" onclick="SWApp.saveShotEdit(${cur.shot_id})">保存本镜修改</button>
            </div>
          </div>`
        : "";

      bodyHtml = `
        ${doneBannerHtml}
        <div class="sw-shot-stage stack">
          <div class="sw-shot-visual">
            <div class="spread" style="gap:8px; flex-wrap:wrap;">
              <span style="font-size:12.5px; padding:3px 10px; border-radius:999px; background:rgba(0,0,0,0.45);">第 ${idx + 1} / ${shots.length} 镜 · ${esc(formatShotSizeCn(cur.shot_size))}</span>
              <span class="num" style="font-size:13px;">预计 ${cur.estimated_duration_sec || 3} 秒${isCurRetake ? " · ⚠️ 待重拍" : ""}</span>
            </div>
            <div>
              <div style="font-size:13px; color:#ffb499; font-weight:650; margin-bottom:4px;">📱 手机摆放位置 / 距离与高度</div>
              <div style="font-size:17px; font-weight:750; line-height:1.45;">${esc(cur.camera_angle_and_movement || "手机平拍齐眼高度，三脚架固定，距人物约 1.2 米")}</div>
            </div>
          </div>

          <div class="sw-shot-thumbs">
            ${shots
              .map((s, i) => {
                const d = doneMap[String(s.shot_id)];
                const r = retakeMap[String(s.shot_id)];
                return `<button class="sw-shot-thumb ${i === idx ? "on" : ""} ${d ? "done" : ""}" onclick="SWApp.jumpShot(${i})">${d ? "✓ " : r ? "↻ " : ""}第${s.shot_id}镜</button>`;
              })
              .join("")}
          </div>

          ${editFormHtml}

          <div class="stack" style="gap:12px;">
            <div style="padding:14px; border-radius:12px; background:var(--soft);">
              <div class="micro" style="font-weight:700; color:var(--deep); margin-bottom:4px;">🧍 人物站位与画面动作</div>
              <div style="font-size:16px; line-height:1.6;">${esc(cur.visual_and_acting || "尚未提供")}</div>
            </div>
            <div style="padding:14px; border-radius:12px; border:1px solid var(--line);">
              <div class="micro" style="font-weight:700; color:var(--deep); margin-bottom:4px;">🗣️ 当前镜头台词（${esc(cur.speaker || "无指定角色")}）</div>
              <div style="font-size:17px; font-weight:650; line-height:1.6;">${esc(cur.dialogue || "（无台词/静默）")}</div>
              <div class="muted" style="margin-top:8px;">🎭 表演与注意事项：${esc(cur.acting_cue || "自然面对镜头，说台词前后各留 1 秒停顿方便剪辑")}</div>
            </div>
            <div class="muted" style="padding:10px 14px; border-radius:10px; background:var(--soft);">🔊 应该保留的声音：${esc(cur.audio_and_rhythm || "清晰人声与自然环境音")}</div>
          </div>

          <div class="sw-shot-actions spread" style="padding-top:10px; border-top:1px solid var(--line); gap:8px; flex-wrap:wrap;">
            <div class="row" style="gap:8px;">
              ${idx > 0 ? `<button class="sw-btn sm" onclick="SWApp.jumpShot(${idx - 1})">← 上一镜</button>` : ""}
              ${idx < shots.length - 1 ? `<button class="sw-btn sm" onclick="SWApp.jumpShot(${idx + 1})">下一镜 →</button>` : ""}
              ${!isDemo && !isEditing ? `<button class="sw-btn sm" onclick="SWApp.startEditShot(${cur.shot_id})">✏️ 修改本镜</button>` : ""}
            </div>
            <div class="row" style="gap:8px;">
              <button class="sw-btn sm ${isCurRetake ? "danger" : ""}" onclick="SWApp.toggleShotRetake(${cur.shot_id})">${isCurRetake ? "取消重拍标记" : "↻ 标记重拍"}</button>
              ${
                isCurDone
                  ? `<button class="sw-btn sm" onclick="SWApp.toggleShotDone(${cur.shot_id}, false)">撤销拍完</button>`
                  : `<button class="sw-btn main" onclick="SWApp.toggleShotDone(${cur.shot_id}, true)">✓ 这一镜拍完了</button>`
              }
            </div>
          </div>
        </div>
      `;
    } else if (SW.shotTab === "list") {
      bodyHtml = `
        <div class="sw-card stack">
          <div class="spread" style="padding-bottom:8px; border-bottom:1px solid var(--line);">
            <strong>完整导演分镜（共 ${shots.length} 镜 · 约 ${Math.round(totalSec)} 秒）</strong>
            <span class="micro">已拍 ${doneCount} 镜${retakeCount ? ` · 待重拍 ${retakeCount} 镜` : ""}</span>
          </div>
          ${shots
            .map((s, i) => {
              const d = doneMap[String(s.shot_id)];
              const r = retakeMap[String(s.shot_id)];
              return `
                <div class="spread" style="padding:12px 0; border-bottom:1px solid var(--line); align-items:flex-start; gap:10px;">
                  <div class="grow">
                    <div class="row" style="gap:8px; margin-bottom:4px; flex-wrap:wrap;">
                      <strong>第 ${s.shot_id} 镜</strong>
                      <span class="micro">${esc(formatShotSizeCn(s.shot_size))} · ${s.estimated_duration_sec || 3}s · ${esc(s.camera_angle_and_movement || "")}</span>
                      ${d ? `<span class="sw-pill">已拍完</span>` : ""}
                      ${r ? `<span class="sw-pill warn">待重拍</span>` : ""}
                    </div>
                    <div style="font-size:14px;">${esc(s.visual_and_acting || "")}</div>
                    <div class="muted" style="margin-top:4px;">台词：${esc(s.dialogue || "（无台词）")}</div>
                  </div>
                  <button class="sw-btn sm" onclick="SWApp.openShotFromList(${i})">去拍这镜</button>
                </div>`;
            })
            .join("")}
        </div>
      `;
    } else {
      const filteredShots = shots.filter(
        (s) => !SW.actorFilter || (s.speaker || "").trim() === SW.actorFilter
      );
      bodyHtml = `
        <div class="sw-card stack">
          <div class="spread" style="gap:10px; flex-wrap:wrap;">
            <div class="choices">
              <button class="sw-choice ${!SW.actorFilter ? "on" : ""}" onclick="SWApp.setActorFilter('')">全部角色</button>
              ${speakers
                .map(
                  (sp) =>
                    `<button class="sw-choice ${SW.actorFilter === sp ? "on" : ""}" onclick="SWApp.setActorFilter('${esc(sp)}')">${esc(sp)}</button>`
                )
                .join("")}
            </div>
            <div class="row" style="gap:8px; flex-wrap:wrap;">
              <button class="sw-btn sm" onclick="SWApp.copyActorText()">复制当前台本</button>
              ${
                !isDemo && SW.actorFilter
                  ? `<button class="sw-btn main sm" onclick="SWApp.exportActorPdf(true)">导出「${esc(SW.actorFilter)}」台本 PDF</button>`
                  : ""
              }
              ${
                !isDemo
                  ? `<button class="sw-btn ${SW.actorFilter ? "" : "main"} sm" onclick="SWApp.exportActorPdf(false)">导出全部演员台本 PDF</button>`
                  : ""
              }
            </div>
          </div>
          ${filteredShots
            .map(
              (s) => `
              <div style="padding:12px 0; border-bottom:1px solid var(--line);">
                <div class="spread">
                  <strong>第 ${s.shot_id} 镜 · ${esc(s.speaker || "动作/旁白")}</strong>
                  <button class="sw-btn sm" onclick="SWApp.openShotFromList(${shots.indexOf(s)})">回看镜头</button>
                </div>
                <div style="font-size:15.5px; font-weight:650; margin:6px 0;">${esc(s.dialogue || "（无台词/静默）")}</div>
                <div class="muted">表演提示：${esc(s.acting_cue || s.visual_and_acting || "")}</div>
              </div>`
            )
            .join("")}
        </div>
      `;
    }

    return `
      <div class="spread" style="margin-bottom:14px; gap:10px; flex-wrap:wrap;">
        <div class="row" style="gap:8px; flex-wrap:wrap;">
          <button class="sw-btn sm" onclick="SWApp.go('works')">← 我的作品</button>
          <strong>${esc(ep.title || ep.plan.episode_title || "拍摄清单")}</strong>
          <span class="micro">${esc(parseEpisodeLabel(ep))}</span>
          ${isDemo ? `<span class="sw-pill warn">官方示例</span>` : ""}
          ${epSelectorHtml}
        </div>
        <span class="sw-pill">${doneCount} / ${shots.length} 镜已拍完</span>
      </div>

      <div class="spread" style="margin-bottom:14px; gap:10px; flex-wrap:wrap;">
        <div class="choices">
          <button class="sw-choice ${SW.shotTab === "one" ? "on" : ""}" onclick="SWApp.setShotTab('one')">逐镜拍摄</button>
          <button class="sw-choice ${SW.shotTab === "list" ? "on" : ""}" onclick="SWApp.setShotTab('list')">完整清单</button>
          <button class="sw-choice ${SW.shotTab === "actor" ? "on" : ""}" onclick="SWApp.setShotTab('actor')">演员台本</button>
        </div>
        <div class="row" style="gap:8px; flex-wrap:wrap;">
          <button class="sw-btn sm" onclick="SWApp.copyFullPlanText()">复制清单文字</button>
          ${!isDemo ? `<button class="sw-btn sm" onclick="SWApp.exportDirectorXlsx()">导出完整导演分镜 Excel</button>` : ""}
        </div>
      </div>

      ${bodyHtml}
    `;
  }

  function renderAll() {
    renderTopBar();
    renderDock();
    const root = document.getElementById("swRoot");
    if (!root) return;
    if (SW.view === "script") root.innerHTML = renderScriptEditor();
    else if (SW.view === "idea") root.innerHTML = renderIdeaView();
    else if (SW.view === "actor") root.innerHTML = renderActorEntryView();
    else if (SW.view === "video") root.innerHTML = renderVideoView();
    else if (SW.view === "works") root.innerHTML = renderWorksView();
    else if (SW.view === "shot") root.innerHTML = renderShotWorkspace();
    else root.innerHTML = renderHome();
  }

  function openOfficialDemo(tab = "one") {
    SW.activeEpisode = {
      isDemo: true,
      project_id: "official_demo",
      episode_file: "cc_demo",
      title: OFFICIAL_DEMO.title,
      plan: {
        episode_title: OFFICIAL_DEMO.title,
        shots: OFFICIAL_DEMO.shots,
      },
    };
    SW.activeShotIdx = 0;
    SW.shotTab = tab;
    SW.actorFilter = "";
    go("shot");
  }

  async function openProjectEpisode(projectId, preferredEpFile = "", tab = "one", showErrorToast = true) {
    try {
      const [epRes, progRes] = await Promise.all([
        fetch(`/api/drama/projects/${encodeURIComponent(projectId)}/episodes`),
        fetch(`/api/drama/projects/${encodeURIComponent(projectId)}/progress`).catch(() => null),
      ]);
      if (!epRes.ok) throw new Error("无法加载分集列表");
      const eps = await epRes.json();
      SW.activeEpisodeList = Array.isArray(eps) ? eps : [];
      if (!eps.length) {
        if (showErrorToast) toast("该项目暂无分镜，已为你打开文案生成页");
        SW.scriptDraft.projectId = projectId;
        go("script");
        return false;
      }

      let serverProg = null;
      if (progRes && progRes.ok) {
        const pd = await progRes.json().catch(() => ({}));
        serverProg = pd.progress || null;
      }

      // 优先打开指定分集 -> 其次上次拍摄的分集 -> 其次最新更新的分集
      let target = null;
      if (preferredEpFile) {
        target = eps.find((e) => e.filename === preferredEpFile) || null;
      }
      if (!target && serverProg && serverProg.episode_file) {
        target = eps.find((e) => e.filename === serverProg.episode_file) || null;
      }
      if (!target) {
        const sorted = [...eps].sort((a, b) =>
          String(b.updated_at || b.created_at || "").localeCompare(String(a.updated_at || a.created_at || ""))
        );
        target = sorted[0];
      }

      const detailRes = await fetch(
        `/api/drama/projects/${encodeURIComponent(projectId)}/episodes/${encodeURIComponent(target.filename)}`
      );
      if (!detailRes.ok) throw new Error("无法读取分镜详情");
      const detail = await detailRes.json();

      // 读取该分集的服务端进度并合并同步到本地缓存
      let epProg = null;
      try {
        const spRes = await fetch(
          `/api/drama/projects/${encodeURIComponent(projectId)}/progress?episode_file=${encodeURIComponent(target.filename)}`
        );
        if (spRes.ok) {
          const spd = await spRes.json();
          epProg = spd.progress || null;
        }
      } catch (_) {}

      const localProg = getProgressState(projectId, target.filename);
      // 弱网防旧进度复活：若本机有未同步修改，以本机为准并补传；否则以服务端最新状态覆盖本机，禁止并集合并
      const mergedProg = localProg.pendingSync
        ? { ...localProg, view_mode: tab || localProg.view_mode || "one" }
        : epProg
        ? {
            done_shots: epProg.done_shots || {},
            retake_shots: epProg.retake_shots || {},
            current_shot_idx: Number(epProg.current_shot_idx ?? 0),
            view_mode: tab || epProg.view_mode || "one",
            pendingSync: false,
          }
        : { ...localProg, view_mode: tab || localProg.view_mode || "one" };

      saveProgressState(projectId, target.filename, mergedProg, Boolean(localProg.pendingSync));

      const projMeta = SW.projects.find((p) => p.project_id === projectId);
      SW.activeEpisode = {
        isDemo: false,
        project_id: projectId,
        project_name: (projMeta && projMeta.name) || detail.project_name || detail.episode_title || "未命名作品",
        episode_file: target.filename,
        episode_label: detail.episode_label || target.episode_label || parseEpisodeLabel(target),
        version_label: detail.version_tag || target.version_tag || "",
        title: detail.episode_title || target.episode_title || "未命名分镜",
        plan: detail.plan || {},
      };
      const shotsLen = (SW.activeEpisode.plan && Array.isArray(SW.activeEpisode.plan.shots))
        ? SW.activeEpisode.plan.shots.length
        : 0;
      SW.activeShotIdx = Math.max(0, Math.min(Math.max(0, shotsLen - 1), mergedProg.current_shot_idx || 0));
      SW.shotTab = tab || mergedProg.view_mode || "one";
      SW.actorFilter = "";
      SW.editingShotId = null;
      go("shot");
      return true;
    } catch (err) {
      if (showErrorToast) toast(err.message || "打开作品失败");
      return false;
    }
  }

  async function openProjectLatest(projectId, tab = "one") {
    return openProjectEpisode(projectId, "", tab, true);
  }

  async function submitScriptGeneration() {
    if (SW.generating) return;
    if (SW.deployMode === "public" && !SW.user) {
      if (window.FMAuth && typeof window.FMAuth.openAuth === "function") {
        window.FMAuth.openAuth("login", window.location.pathname + window.location.hash);
      }
      return;
    }
    const quota = getQuotaSummary();
    if (SW.user && !quota.canGenerate) {
      SW.lastError = "当前剩余额度为 0 次，无法发起新生成；你的文案已保留，可查看历史作品或官方示例。";
      renderAll();
      return;
    }
    const text = (SW.scriptDraft.text || "").trim();
    if (text.length < 10) {
      toast(`文案还差 ${10 - text.length} 字`);
      return;
    }
    SW.generating = true;
    SW.genStatus = "running";
    SW.lastError = "";
    SW.abortCtrl = new AbortController();
    if (!SW.pendingClientTaskId) {
      SW.pendingClientTaskId = `sw_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    }
    renderAll();

    try {
      // 1. 复用或自动创建独立项目（避免失败重试产生孤立空项目）
      let pid = SW.scriptDraft.projectId;
      const autoTitle = (SW.scriptDraft.title || text.replace(/\s+/g, " ").slice(0, 14)).trim() || "未命名作品";
      if (!pid) {
        const projRes = await fetch("/api/drama/projects", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: SW.abortCtrl.signal,
          body: JSON.stringify({
            name: autoTitle,
            logline: text.slice(0, 80),
            default_camera_setup: `${SW.scriptDraft.people} / ${SW.scriptDraft.device}`,
            default_gear: SW.scriptDraft.device,
          }),
        });
        if (!projRes.ok) {
          const e = await projRes.json().catch(() => ({}));
          throw new Error(e.detail || `创建作品失败（HTTP ${projRes.status}）`);
        }
        const proj = await projRes.json();
        pid = proj.project_id;
        SW.scriptDraft.projectId = pid;
        saveLocalDraft();
      }

      // 2. 流式调用真实导演分镜生成接口（携带稳定 client_task_id 防止重复扣费）
      const genRes = await fetch("/api/drama/generate/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: SW.abortCtrl.signal,
        body: JSON.stringify({
          project_id: pid,
          episode_number: 1,
          episode_title: autoTitle,
          target_duration_sec: Number(SW.scriptDraft.duration) || 30,
          raw_script: text,
          camera_setup: `${SW.scriptDraft.people}，${SW.scriptDraft.device}`,
          gear: SW.scriptDraft.device,
          extra_notes: SW.scriptDraft.notes || `请给出适合${SW.scriptDraft.people}用${SW.scriptDraft.device}直接开拍的通俗机位、距离、高度、站位与动作说明`,
          client_task_id: SW.pendingClientTaskId,
        }),
      });
      if (!genRes.ok) {
        const e = await genRes.json().catch(() => ({}));
        throw new Error(e.detail || `生成失败（HTTP ${genRes.status}）`);
      }

      const reader = genRes.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buf = "";
      let donePayload = null;
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop() || "";
        for (const part of parts) {
          let evt = "message";
          let dataStr = "";
          for (const line of part.split("\n")) {
            if (line.startsWith("event:")) evt = line.slice(6).trim();
            else if (line.startsWith("data:")) dataStr += line.slice(5).trim();
          }
          if (!dataStr) continue;
          const obj = JSON.parse(dataStr);
          if (evt === "error") throw new Error(obj.detail || obj.message || "模型生成失败");
          if (evt === "done") donePayload = obj;
        }
      }
      if (!donePayload || !donePayload.plan) {
        throw new Error("连接提前结束，未收到完整分镜结果；请刷新或前往「我的作品」核对是否已生成。");
      }

      const epFilename = donePayload.episode_file || donePayload.filename || "";
      SW.pendingClientTaskId = "";
      SW.scriptDraft.projectId = "";
      saveLocalDraft();
      await loadUserAndProjects();

      const targetTab = SW.afterGenTab || "one";
      SW.afterGenTab = "one";
      SW.activeEpisode = {
        isDemo: false,
        project_id: pid,
        project_name: autoTitle,
        episode_file: epFilename,
        episode_label: donePayload.episode_label || parseEpisodeLabel({ filename: epFilename }),
        version_label: donePayload.version_tag || "",
        title: donePayload.plan.episode_title || autoTitle,
        plan: donePayload.plan,
      };
      SW.activeEpisodeList = epFilename ? [{ filename: epFilename, episode_title: SW.activeEpisode.title, episode_label: SW.activeEpisode.episode_label }] : [];
      SW.activeShotIdx = 0;
      SW.shotTab = targetTab;
      SW.generating = false;
      SW.genStatus = "success";
      saveProgressState(pid, epFilename, { done_shots: {}, retake_shots: {}, current_shot_idx: 0, view_mode: targetTab }, true);
      toast("拍摄清单已生成！");
      go("shot");
    } catch (err) {
      SW.generating = false;
      if (err.name === "AbortError") {
        SW.genStatus = "aborted";
        SW.lastError = "已停止本次生成，你的文案已完整保留。";
      } else {
        SW.genStatus = "error";
        SW.lastError = err.message || "生成失败，请稍后重试。";
      }
      await loadUserAndProjects();
      renderAll();
    }
  }

  async function generateIdeaDraft() {
    if (SW.generating) return;
    const quota = getQuotaSummary();
    if (SW.user && !quota.canGenerate) {
      SW.lastError = "当前剩余额度为 0 次，无法发起新生成；你的灵感已自动保存。";
      renderAll();
      return;
    }
    const prompt = (SW.ideaDraft.prompt || "").trim();
    if (!prompt) {
      toast("请先输入一句故事灵感");
      return;
    }
    SW.generating = true;
    SW.genStatus = "running";
    SW.lastError = "";
    SW.ideaDraft.incomplete = false;
    SW.abortCtrl = new AbortController();
    renderAll();
    let reply = "";
    let receivedDone = false;
    try {
      const res = await fetch("/api/drama/assistant/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: SW.abortCtrl.signal,
        body: JSON.stringify({
          preset_id: "chief_writer",
          include_project_context: false,
          messages: [
            {
              role: "user",
              content: `请直接帮我把这句灵感写成一段 30~60 秒可直接拍摄的【${SW.ideaDraft.genre}】简短剧本（包含场景、人物动作和口语台词，不要输出 JSON 代码块）：\n${prompt}`,
            },
          ],
        }),
      });
      if (!res.ok) {
        const e = await res.json().catch(() => ({}));
        throw new Error(e.detail || `生成失败（HTTP ${res.status}）`);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buf = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop() || "";
        for (const part of parts) {
          let evt = "message";
          let dataStr = "";
          for (const line of part.split("\n")) {
            if (line.startsWith("event:")) evt = line.slice(6).trim();
            else if (line.startsWith("data:")) dataStr += line.slice(5).trim();
          }
          if (!dataStr) continue;
          const obj = JSON.parse(dataStr);
          if (evt === "error" || evt === "incomplete") throw new Error(obj.message || obj.detail || "生成未完成，本次未扣次");
          if (evt === "delta" && obj.content) reply += obj.content;
          if (evt === "done") receivedDone = true;
        }
      }
      const cleaned = reply.replace(/```json[\s\S]*?(```|$)/gi, "").trim();
      if (!receivedDone) {
        if (cleaned) {
          SW.ideaDraft.result = cleaned;
          SW.ideaDraft.incomplete = true;
          saveIdeaDraft();
        }
        SW.genStatus = "incomplete";
        throw new Error("数据流意外结束，未收到完成信号。已保留部分内容并标记为未完成，请核对或重试。");
      }
      SW.ideaDraft.result = cleaned;
      SW.ideaDraft.incomplete = false;
      saveIdeaDraft();
      SW.generating = false;
      SW.genStatus = "success";
      await loadUserAndProjects();
      renderAll();
    } catch (err) {
      SW.generating = false;
      const cleaned = reply.replace(/```json[\s\S]*?(```|$)/gi, "").trim();
      if (cleaned && !receivedDone) {
        SW.ideaDraft.result = cleaned;
        SW.ideaDraft.incomplete = true;
        saveIdeaDraft();
      }
      SW.lastError = err.name === "AbortError" ? "已停止生成（如有部分内容已标记为未完成并保留）" : err.message || "生成失败";
      await loadUserAndProjects();
      renderAll();
    }
  }

  async function exportFile(url, bodyObj, fallbackFilename) {
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(bodyObj),
      });
      if (!res.ok) throw new Error("导出失败");
      const blob = await res.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = fallbackFilename;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1500);
      toast("导出已开始");
    } catch (err) {
      toast(err.message || "导出失败");
    }
  }

  window.SWApp = {
    ideaDraft: SW.ideaDraft,
    videoNotes: SW.videoNotes,
    go,
    switchToPro: switchToProWorkspace,
    openLogin() {
      const target = window.location.pathname + window.location.search + window.location.hash;
      if (window.FMAuth && typeof window.FMAuth.openAuth === "function") {
        window.FMAuth.openAuth("login", target);
      } else {
        window.location.href = `/?next=${encodeURIComponent(target)}`;
      }
    },
    selectDemoShot(i) {
      SW.demoShotIdx = i;
      renderAll();
    },
    openOfficialDemo,
    openProjectLatest: (pid) => openProjectLatest(pid, "one"),
    openProjectActor: (pid) => openProjectLatest(pid, "actor"),
    onScriptInput(val) {
      SW.scriptDraft.text = val;
      saveLocalDraft();
      const len = val.trim().length;
      const hint = document.getElementById("swScriptCharHint");
      const btn = document.getElementById("swGenSubmitBtn");
      if (hint) hint.textContent = len < 10 ? `还差 ${10 - len} 字即可开始生成（至少 10 字）` : `已输入 ${len} 字 · 草稿已自动暂存`;
      if (btn) btn.disabled = len < 10;
    },
    setScriptOpt(k, v, silent = false) {
      SW.scriptDraft[k] = v;
      saveLocalDraft();
      if (!silent) renderAll();
    },
    fillSampleScript() {
      if ((SW.scriptDraft.text || "").trim() && !window.confirm("填入示例文案将覆盖当前草稿，是否继续？")) return;
      SW.scriptDraft.text = "雨夜打烊，我刚翻过门牌，门缝里就滑进来一把旧钥匙。我蹲下捡起钥匙，抬头透过玻璃门看见三年前离开的人正站在雨里看着我。";
      saveLocalDraft();
      renderAll();
    },
    clearScriptDraft() {
      if ((SW.scriptDraft.text || "").trim() && !window.confirm("确定清空当前文案草稿吗？")) return;
      SW.scriptDraft.text = "";
      SW.scriptDraft.projectId = "";
      SW.pendingClientTaskId = "";
      saveLocalDraft();
      renderAll();
    },
    submitScriptGeneration,
    stopGeneration() {
      if (SW.abortCtrl) SW.abortCtrl.abort();
    },
    setIdeaGenre(g) {
      SW.ideaDraft.genre = g;
      saveIdeaDraft();
      renderAll();
    },
    onIdeaPromptInput(val) {
      SW.ideaDraft.prompt = val;
      saveIdeaDraft();
    },
    onIdeaResultInput(val) {
      SW.ideaDraft.result = val;
      SW.ideaDraft.incomplete = false;
      saveIdeaDraft();
    },
    getIdeaResult() {
      return SW.ideaDraft.result || "";
    },
    generateIdeaDraft,
    sendIdeaToScript() {
      if ((SW.scriptDraft.text || "").trim() && !window.confirm("带入剧本草稿将替换「我有文案」中已有内容，是否继续？")) return;
      SW.scriptDraft.text = SW.ideaDraft.result;
      SW.scriptDraft.projectId = "";
      SW.pendingClientTaskId = "";
      saveLocalDraft();
      toast("已带入剧本草稿，确认参数后点击生成即可");
      go("script");
    },
    goScriptForActor() {
      SW.afterGenTab = "actor";
      go("script");
    },
    onLocalVideoSelected(input) {
      const file = input.files && input.files[0];
      const video = document.getElementById("swVideoPreview");
      if (!file || !video) return;
      if (SW.videoObjectUrl) {
        try {
          URL.revokeObjectURL(SW.videoObjectUrl);
        } catch (_) {}
      }
      SW.videoObjectUrl = URL.createObjectURL(file);
      SW.videoName = file.name || "本地视频";
      SW.videoKey = `${file.name}_${file.size}_${file.lastModified}`;
      loadVideoNotes(SW.videoKey);
      video.src = SW.videoObjectUrl;
      video.style.display = "block";
      const notesBox = document.getElementById("swVideoNotesArea");
      if (notesBox) notesBox.innerHTML = renderVideoNotesHtml();
    },
    addVideoNote() {
      const inp = document.getElementById("swVideoNoteInput");
      const v = (inp && inp.value || "").trim();
      if (!v) return;
      const video = document.getElementById("swVideoPreview");
      const curSec = video && !isNaN(video.currentTime) && video.src ? Math.floor(video.currentTime) : null;
      SW.videoNotes.push({ timeSec: curSec, text: v });
      saveVideoNotes();
      inp.value = "";
      const notesBox = document.getElementById("swVideoNotesArea");
      if (notesBox) notesBox.innerHTML = renderVideoNotesHtml();
    },
    editVideoNote(i) {
      const item = SW.videoNotes[i];
      if (!item) return;
      const curText = typeof item === "string" ? item : item.text;
      const next = window.prompt("编辑镜头观察笔记：", curText);
      if (next === null) return;
      const trimmed = next.trim();
      if (!trimmed) return;
      if (typeof item === "string") SW.videoNotes[i] = { timeSec: null, text: trimmed };
      else SW.videoNotes[i].text = trimmed;
      saveVideoNotes();
      const notesBox = document.getElementById("swVideoNotesArea");
      if (notesBox) notesBox.innerHTML = renderVideoNotesHtml();
    },
    removeVideoNote(i) {
      SW.videoNotes.splice(i, 1);
      saveVideoNotes();
      const notesBox = document.getElementById("swVideoNotesArea");
      if (notesBox) notesBox.innerHTML = renderVideoNotesHtml();
    },
    seekVideoTo(sec) {
      const video = document.getElementById("swVideoPreview");
      if (!video || !video.src) return;
      video.currentTime = Math.max(0, Number(sec) || 0);
      video.play().catch(() => {});
    },
    copyVideoNotes() {
      const txt = SW.videoNotes
        .map((n) => (typeof n === "string" ? n : `${n.timeSec !== null && n.timeSec !== undefined ? `[${formatTimecode(n.timeSec)}] ` : ""}${n.text}`))
        .join("\n");
      this.copyText(txt);
    },
    sendNotesToScript() {
      const txt = SW.videoNotes
        .map((n) => (typeof n === "string" ? n : `${n.timeSec !== null && n.timeSec !== undefined ? `[${formatTimecode(n.timeSec)}] ` : ""}${n.text}`))
        .join("\n");
      SW.scriptDraft.text = txt;
      saveLocalDraft();
      go("script");
    },
    onWorksCompStart() {
      SW.worksComposing = true;
    },
    onWorksCompEnd(val) {
      SW.worksComposing = false;
      this.onWorksSearch(val);
    },
    onWorksSearch(val) {
      SW.worksQuery = val;
      if (SW.worksComposing) return;
      const box = document.getElementById("swWorksResultArea");
      if (box) box.innerHTML = renderWorksGridHtml();
      const resetBtn = document.getElementById("swWorksResetBtn");
      if (resetBtn) resetBtn.style.display = (val || "").trim() ? "" : "none";
    },
    resetWorksSearch() {
      SW.worksQuery = "";
      const inp = document.getElementById("swWorksSearchInput");
      if (inp) {
        inp.value = "";
        inp.focus();
      }
      this.onWorksSearch("");
    },
    async deleteProject(pid, name) {
      if (!window.confirm(`确定删除作品「${name}」及其所有分集吗？此操作不可撤销。`)) return;
      try {
        const res = await fetch(`/api/drama/projects/${encodeURIComponent(pid)}`, { method: "DELETE" });
        if (!res.ok) throw new Error("删除失败");
        toast("作品已删除");
        await fetchProjects();
        renderAll();
      } catch (err) {
        toast(err.message || "删除失败");
      }
    },
    switchEpisode(epFile) {
      if (!SW.activeEpisode || !epFile) return;
      openProjectEpisode(SW.activeEpisode.project_id, epFile, SW.shotTab, true);
    },
    setShotTab(t) {
      SW.shotTab = t;
      SW.editingShotId = null;
      const ep = SW.activeEpisode;
      if (ep && ep.project_id && ep.episode_file) {
        const cur = getProgressState(ep.project_id, ep.episode_file);
        saveProgressState(ep.project_id, ep.episode_file, { ...cur, view_mode: t, current_shot_idx: SW.activeShotIdx }, true);
      }
      updateShotHashUrl();
      renderAll();
    },
    jumpShot(i) {
      SW.activeShotIdx = i;
      SW.editingShotId = null;
      const ep = SW.activeEpisode;
      if (ep && ep.project_id && ep.episode_file) {
        const cur = getProgressState(ep.project_id, ep.episode_file);
        saveProgressState(ep.project_id, ep.episode_file, { ...cur, current_shot_idx: i, view_mode: SW.shotTab }, true);
      }
      renderAll();
    },
    openShotFromList(i) {
      SW.activeShotIdx = i;
      SW.shotTab = "one";
      SW.editingShotId = null;
      const ep = SW.activeEpisode;
      if (ep && ep.project_id && ep.episode_file) {
        const cur = getProgressState(ep.project_id, ep.episode_file);
        saveProgressState(ep.project_id, ep.episode_file, { ...cur, current_shot_idx: i, view_mode: "one" }, true);
      }
      updateShotHashUrl();
      renderAll();
    },
    toggleShotDone(shotId, done) {
      const ep = SW.activeEpisode;
      if (!ep || !ep.project_id || !ep.episode_file) return;
      const cur = getProgressState(ep.project_id, ep.episode_file);
      const nextDone = { ...(cur.done_shots || {}) };
      const nextRetake = { ...(cur.retake_shots || {}) };
      if (done) {
        nextDone[String(shotId)] = true;
        delete nextRetake[String(shotId)];
      } else {
        delete nextDone[String(shotId)];
      }
      let nextIdx = SW.activeShotIdx;
      if (done && ep.plan && Array.isArray(ep.plan.shots)) {
        const unDoneIdx = ep.plan.shots.findIndex((s) => !nextDone[String(s.shot_id)]);
        if (unDoneIdx >= 0) nextIdx = unDoneIdx;
        else toast("🎉 太棒了，全部镜头已拍完！");
      }
      SW.activeShotIdx = nextIdx;
      saveProgressState(
        ep.project_id,
        ep.episode_file,
        { done_shots: nextDone, retake_shots: nextRetake, current_shot_idx: nextIdx, view_mode: SW.shotTab },
        true
      );
      renderAll();
    },
    toggleShotRetake(shotId) {
      const ep = SW.activeEpisode;
      if (!ep || !ep.project_id || !ep.episode_file) return;
      const cur = getProgressState(ep.project_id, ep.episode_file);
      const nextDone = { ...(cur.done_shots || {}) };
      const nextRetake = { ...(cur.retake_shots || {}) };
      const key = String(shotId);
      if (nextRetake[key]) {
        delete nextRetake[key];
      } else {
        nextRetake[key] = true;
        delete nextDone[key];
      }
      saveProgressState(
        ep.project_id,
        ep.episode_file,
        { done_shots: nextDone, retake_shots: nextRetake, current_shot_idx: SW.activeShotIdx, view_mode: SW.shotTab },
        true
      );
      renderAll();
    },
    startEditShot(shotId) {
      SW.editingShotId = shotId;
      renderAll();
    },
    cancelEditShot() {
      SW.editingShotId = null;
      renderAll();
    },
    async saveShotEdit(shotId, saveAsNew = false) {
      const ep = SW.activeEpisode;
      if (!ep || ep.isDemo) return;
      const payload = {
        estimated_duration_sec: Math.max(0.5, Number(document.getElementById("swEditDur").value) || 3),
        speaker: (document.getElementById("swEditSpeaker").value || "").trim(),
        shot_size: (document.getElementById("swEditSize").value || "MS").trim(),
        camera_angle_and_movement: (document.getElementById("swEditCam").value || "").trim(),
        visual_and_acting: (document.getElementById("swEditVisual").value || "").trim(),
        dialogue: (document.getElementById("swEditDialogue").value || "").trim(),
        acting_cue: (document.getElementById("swEditCue").value || "").trim(),
        audio_and_rhythm: (document.getElementById("swEditAudio").value || "").trim(),
        save_as_new: Boolean(saveAsNew),
      };
      try {
        const res = await fetch(
          `/api/drama/projects/${encodeURIComponent(ep.project_id)}/episodes/${encodeURIComponent(ep.episode_file)}/shots/${encodeURIComponent(shotId)}`,
          {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          }
        );
        if (res.status === 409 && !saveAsNew) {
          if (window.confirm("当前版本已定稿，为保护定稿不可直接覆盖。是否另存为新的未定稿版本？（原定稿将完整保留）")) {
            return await this.saveShotEdit(shotId, true);
          }
          return;
        }
        if (!res.ok) {
          const e = await res.json().catch(() => ({}));
          throw new Error(e.detail || "保存失败");
        }
        const data = await res.json();
        if (data.plan) ep.plan = data.plan;
        if (data.saved_as_new && data.filename) {
          ep.episode_file = data.filename;
          ep.version_label = parseEpisodeVersion({ filename: data.filename });
          await openProjectEpisode(ep.project_id, data.filename, SW.shotTab, false);
          toast("已另存为新版本，原定稿完整保留");
          return;
        }
        SW.editingShotId = null;
        toast("本镜修改已保存并同步");
        renderAll();
      } catch (err) {
        toast(err.message || "保存本镜修改失败");
      }
    },
    setActorFilter(name) {
      SW.actorFilter = name;
      renderAll();
    },
    async copyText(txt) {
      try {
        await navigator.clipboard.writeText(txt || "");
        toast("已复制到剪贴板");
      } catch (_) {
        toast("自动复制受限，请手动选中复制");
      }
    },
    copyFullPlanText() {
      const shots = (SW.activeEpisode && SW.activeEpisode.plan && SW.activeEpisode.plan.shots) || [];
      const lines = shots.map(
        (s) => `第${s.shot_id}镜（${s.estimated_duration_sec || 3}s / ${formatShotSizeCn(s.shot_size)}）\n机位：${s.camera_angle_and_movement || ""}\n动作：${s.visual_and_acting || ""}\n台词：${s.dialogue || ""}`
      );
      this.copyText(lines.join("\n\n"));
    },
    copyActorText() {
      const shots = (SW.activeEpisode && SW.activeEpisode.plan && SW.activeEpisode.plan.shots) || [];
      const filtered = shots.filter((s) => !SW.actorFilter || (s.speaker || "").trim() === SW.actorFilter);
      const lines = filtered.map(
        (s) => `第${s.shot_id}镜【${s.speaker || "动作"}】\n台词：${s.dialogue || ""}\n提示：${s.acting_cue || s.visual_and_acting || ""}`
      );
      this.copyText(lines.join("\n\n"));
    },
    exportDirectorXlsx() {
      if (!SW.activeEpisode || SW.activeEpisode.isDemo) return;
      const ep = SW.activeEpisode;
      const epLbl = parseEpisodeLabel(ep);
      const verLbl = parseEpisodeVersion(ep);
      const projName = ep.project_name || ep.title || "未命名作品";
      exportFile(
        "/api/drama/export-xlsx",
        { project_name: projName, episode_label: epLbl, plan: ep.plan, version_label: verLbl },
        `${projName}_${epLbl}_${verLbl}_完整导演分镜.xlsx`
      );
    },
    exportActorPdf(onlySelectedActor = true) {
      if (!SW.activeEpisode || SW.activeEpisode.isDemo) return;
      const ep = SW.activeEpisode;
      const epLbl = parseEpisodeLabel(ep);
      const verLbl = parseEpisodeVersion(ep);
      const projName = ep.project_name || ep.title || "未命名作品";
      const actorName = onlySelectedActor ? (SW.actorFilter || "") : "";
      const roleSuffix = actorName ? `_${actorName}` : "_全部演员";
      exportFile(
        "/api/drama/export-actor-pdf",
        {
          project_name: projName,
          episode_label: epLbl,
          plan: ep.plan,
          actor_name: actorName,
          version_label: verLbl,
        },
        `${projName}_${epLbl}_${verLbl}${roleSuffix}_台本.pdf`
      );
    },
  };

  async function boot() {
    await loadUserAndProjects();
    const handled = await resolveInitialRoute();
    if (!handled) renderAll();
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
