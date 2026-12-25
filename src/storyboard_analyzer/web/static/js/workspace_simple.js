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
    activeShotIdx: 0,
    shotTab: "one", // one | list | actor
    actorFilter: "",
    demoShotIdx: 0,
    demoPlaying: false,
    demoTimer: null,
    generating: false,
    abortCtrl: null,
    lastError: "",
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
    },
    videoNotes: [],
    worksQuery: "",
  };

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

  function draftStorageKey() {
    const uid = SW.user ? SW.user.id : "anon";
    return `fm_simple_draft_v1_${uid}`;
  }

  function progressStorageKey(projectId, epFile) {
    const uid = SW.user ? SW.user.id : "anon";
    return `fm_simple_prog_v1_${uid}_${projectId}_${epFile || "demo"}`;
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
    } catch (_) {}
  }

  function saveLocalDraft() {
    try {
      localStorage.setItem(draftStorageKey(), JSON.stringify(SW.scriptDraft));
    } catch (_) {}
  }

  function getShotDoneMap(projectId, epFile) {
    try {
      return JSON.parse(localStorage.getItem(progressStorageKey(projectId, epFile)) || "{}");
    } catch (_) {
      return {};
    }
  }

  function setShotDone(projectId, epFile, shotId, done) {
    const map = getShotDoneMap(projectId, epFile);
    if (done) map[String(shotId)] = true;
    else delete map[String(shotId)];
    try {
      localStorage.setItem(progressStorageKey(projectId, epFile), JSON.stringify(map));
    } catch (_) {}
  }

  function getQuotaSummary() {
    if (!SW.user) return { label: "未登录", remaining: null, isUnlimited: false, canGenerate: false };
    if (SW.user.role === "admin") {
      return { label: "管理员 · 无限额度", remaining: 999999, isUnlimited: true, canGenerate: true };
    }
    const ent = SW.user.entitlement || {};
    if (ent.is_vip) {
      const rem = Number(ent.vip_daily_remaining ?? 0);
      return { label: `VIP 今日剩余 ${rem} 次`, remaining: rem, isUnlimited: false, canGenerate: rem > 0 };
    }
    const rem = Number(ent.free_remaining ?? 0);
    return { label: `免费剩余 ${rem} 次`, remaining: rem, isUnlimited: false, canGenerate: rem > 0 };
  }

  // 解析旧链接片段（#step-1 / #step-6?subtab=...）与简约路由
  function resolveInitialRoute() {
    const hash = (window.location.hash || "").replace(/^#/, "");
    const params = new URLSearchParams(window.location.search);
    if (params.get("sample") === "cc") {
      openOfficialDemo();
      return true;
    }
    if (!hash) {
      SW.view = "home";
      return false;
    }
    if (hash.startsWith("step-1")) {
      SW.view = "video";
    } else if (hash.startsWith("step-6")) {
      if (hash.includes("subtab=writer")) SW.view = "idea";
      else if (hash.includes("view=actor") || hash.includes("subtab=result")) SW.view = "actor";
      else SW.view = "script";
    } else if (["home", "script", "idea", "actor", "video", "works", "shot"].includes(hash)) {
      SW.view = hash;
    } else {
      SW.view = "home";
    }
    return false;
  }

  function go(viewName) {
    SW.view = viewName;
    SW.lastError = "";
    try {
      history.replaceState({}, "", `/workspace/simple#${viewName}`);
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
          SW.user && !quota.isUnlimited && quota.remaining === 1
            ? `<div class="sw-notice">提示：你当前只剩 <strong>1 次</strong>额度，建议优先直接去「我有文案」生成拍摄清单；你也可以继续写剧本草稿。</div>`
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
          <textarea id="swIdeaPrompt" class="sw-textarea" style="min-height:110px;" placeholder="例如：深夜便利店打烊前，前任来买一杯热美式，两人谁也没提三年前的分手……" oninput="SWApp.ideaDraft.prompt=this.value">${esc(d.prompt)}</textarea>
        </div>
        <div class="row">
          ${
            SW.generating
              ? `<button class="sw-btn danger" onclick="SWApp.stopGeneration()">停止生成</button>`
              : `<button class="sw-btn main" onclick="SWApp.generateIdeaDraft()">生成可拍剧本草稿${SW.user && !quota.isUnlimited ? "（消耗 1 次）" : ""}</button>`
          }
        </div>
        ${
          d.result
            ? `<div class="stack" style="border-top:1px solid var(--line); padding-top:16px;">
                <div class="spread">
                  <label class="sw-label" style="margin:0;">生成的剧本草稿（可直接编辑）</label>
                  <div class="row">
                    <button class="sw-btn sm" onclick="SWApp.copyText(SWApp.ideaDraft.result)">复制草稿</button>
                    <button class="sw-btn main sm" onclick="SWApp.sendIdeaToScript()">用这段做分镜（不扣次带入）→</button>
                  </div>
                </div>
                <textarea class="sw-textarea" rows="8" oninput="SWApp.ideaDraft.result=this.value">${esc(d.result)}</textarea>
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
          <button class="sw-btn main" onclick="SWApp.go('script')">粘贴剧本生成分镜与台本</button>
        </div>
      </div>
    `;
  }

  function renderVideoView() {
    return `
      <div class="row" style="margin-bottom:14px;">
        <button class="sw-btn sm" onclick="SWApp.go('home')">← 返回工作台</button>
        <span class="muted">拆解参考视频与记录镜头笔记</span>
      </div>
      <div class="sw-card stack">
        <h2 style="margin:0; font-size:24px;">拆解参考视频</h2>
        <div class="sw-notice">
          ${
            SW.deployMode === "public"
              ? "公网说明：若使用在线拆解上传，视频文件会上传至部署服务器进行切镜与拼图处理；你也可以先在下方本地预览视频并记录自己的镜头观察笔记（纯浏览器本地预览，不上传服务器）。"
              : "当前为本地单机模式：视频在本机预处理。你可在此本地预览并记录镜头笔记，或切换专业版使用完整切镜拼图流程。"
          }
        </div>
        <div>
          <label class="sw-label" for="swLocalVideoFile">选择参考视频（本地浏览器即时预览）</label>
          <input id="swLocalVideoFile" type="file" accept="video/mp4,video/quicktime,video/webm,video/x-matroska" class="sw-input" onchange="SWApp.onLocalVideoSelected(this)" />
        </div>
        <video id="swVideoPreview" controls style="display:none; width:100%; max-height:360px; border-radius:12px; background:#141715;"></video>
        <div class="row">
          <input id="swVideoNoteInput" class="sw-input grow" placeholder="记一条镜头观察（例如：00:08 推近特写配合音效转场）" />
          <button class="sw-btn main sm" onclick="SWApp.addVideoNote()">记一条笔记</button>
        </div>
        ${
          SW.videoNotes.length
            ? `<div class="stack" style="gap:8px;">
                ${SW.videoNotes
                  .map(
                    (n, i) => `
                  <div class="spread" style="padding:10px 12px; border:1px solid var(--line); border-radius:10px; background:var(--soft);">
                    <span>${esc(n)}</span>
                    <button class="sw-btn sm" onclick="SWApp.removeVideoNote(${i})">删除</button>
                  </div>`
                  )
                  .join("")}
                <div class="row">
                  <button class="sw-btn sm" onclick="SWApp.copyText(SWApp.videoNotes.join('\\n'))">复制全部笔记</button>
                  <button class="sw-btn main sm" onclick="SWApp.sendNotesToScript()">把笔记带入文案创作 →</button>
                </div>
              </div>`
            : `<p class="muted">暂无观察笔记。记下的思路可一键带入文案创作。</p>`
        }
      </div>
    `;
  }

  function renderWorksView() {
    const q = (SW.worksQuery || "").trim().toLowerCase();
    const filtered = SW.projects.filter(
      (p) => !q || (p.name || "").toLowerCase().includes(q) || (p.logline || "").toLowerCase().includes(q)
    );
    return `
      <div class="spread" style="margin-bottom:16px;">
        <h2 style="margin:0; font-size:26px;">我的作品</h2>
        <button class="sw-btn main sm" onclick="SWApp.go('script')">+ 新建拍摄清单</button>
      </div>
      <div class="row" style="margin-bottom:16px;">
        <input class="sw-input grow" value="${esc(SW.worksQuery)}" placeholder="搜索作品标题或简介..." oninput="SWApp.onWorksSearch(this.value)" />
        ${q ? `<button class="sw-btn sm" onclick="SWApp.onWorksSearch('')">重置筛选</button>` : ""}
      </div>
      ${
        filtered.length
          ? `<div class="sw-grid">${filtered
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
              .join("")}</div>`
          : `<div class="sw-card" style="text-align:center; padding:36px 20px;">
              <h3>${q ? "没有找到匹配的作品" : "还没有个人作品"}</h3>
              <p class="muted">${q ? "换个关键词或重置筛选试试" : "粘贴一句文案，60 秒内生成你的第一份逐镜拍摄清单"}</p>
              <div class="row" style="justify-content:center; margin-top:14px;">
                ${q ? `<button class="sw-btn" onclick="SWApp.onWorksSearch('')">重置筛选</button>` : `<button class="sw-btn" onclick="SWApp.openOfficialDemo()">看《CC 的店》示例</button>`}
                <button class="sw-btn main" onclick="SWApp.go('script')">立即创作</button>
              </div>
            </div>`
      }
    `;
  }

  function renderShotWorkspace() {
    const ep = SW.activeEpisode;
    const shots = (ep && ep.plan && Array.isArray(ep.plan.shots)) ? ep.plan.shots : [];
    if (!shots.length) {
      return `<div class="sw-card"><p class="muted">当前作品暂无分镜数据。</p><button class="sw-btn main" onclick="SWApp.go('home')">返回工作台</button></div>`;
    }
    const isDemo = Boolean(ep.isDemo);
    const pid = ep.project_id || "demo";
    const epFile = ep.episode_file || "demo";
    const doneMap = getShotDoneMap(pid, epFile);
    const doneCount = shots.filter((s) => doneMap[String(s.shot_id)]).length;

    const idx = Math.max(0, Math.min(shots.length - 1, SW.activeShotIdx));
    const cur = shots[idx];
    const isCurDone = Boolean(doneMap[String(cur.shot_id)]);

    const speakers = [...new Set(shots.map((s) => (s.speaker || "").trim()).filter((x) => x && x !== "无台词"))];

    let bodyHtml = "";
    if (SW.shotTab === "one") {
      bodyHtml = `
        <div class="sw-shot-stage stack">
          <div class="sw-shot-visual">
            <div class="spread">
              <span style="font-size:12.5px; padding:3px 10px; border-radius:999px; background:rgba(0,0,0,0.45);">第 ${idx + 1} / ${shots.length} 镜 · ${esc(cur.shot_size || "MS")}</span>
              <span class="num" style="font-size:13px;">预计 ${cur.estimated_duration_sec || 3} 秒</span>
            </div>
            <div>
              <div style="font-size:13px; color:#ffb499; font-weight:650; margin-bottom:4px;">📷 机位与拍法</div>
              <div style="font-size:17px; font-weight:750;">${esc(cur.camera_angle_and_movement || "平拍固定")}</div>
            </div>
          </div>

          <div class="sw-shot-thumbs">
            ${shots
              .map((s, i) => {
                const d = doneMap[String(s.shot_id)];
                return `<button class="sw-shot-thumb ${i === idx ? "on" : ""} ${d ? "done" : ""}" onclick="SWApp.jumpShot(${i})">${d ? "✓ " : ""}第${s.shot_id}镜</button>`;
              })
              .join("")}
          </div>

          <div class="stack" style="gap:12px;">
            <div style="padding:14px; border-radius:12px; background:var(--soft);">
              <div class="micro" style="font-weight:700; color:var(--deep); margin-bottom:4px;">🎬 画面与动作</div>
              <div style="font-size:15.5px;">${esc(cur.visual_and_acting || "尚未提供")}</div>
            </div>
            <div style="padding:14px; border-radius:12px; border:1px solid var(--line);">
              <div class="micro" style="font-weight:700; color:var(--deep); margin-bottom:4px;">🗣️ 台词（${esc(cur.speaker || "无指定角色")}）</div>
              <div style="font-size:16px; font-weight:650;">${esc(cur.dialogue || "（无台词/静默）")}</div>
              ${cur.acting_cue ? `<div class="muted" style="margin-top:6px;">表演提示：${esc(cur.acting_cue)}</div>` : ""}
            </div>
            <div class="muted">🔊 声音与节奏：${esc(cur.audio_and_rhythm || "自然环境声")}</div>
          </div>

          <div class="spread" style="padding-top:8px; border-top:1px solid var(--line);">
            <div class="row">
              ${idx > 0 ? `<button class="sw-btn sm" onclick="SWApp.jumpShot(${idx - 1})">← 上一镜</button>` : ""}
              ${idx < shots.length - 1 ? `<button class="sw-btn sm" onclick="SWApp.jumpShot(${idx + 1})">下一镜 →</button>` : ""}
            </div>
            <div class="row">
              ${
                isCurDone
                  ? `<button class="sw-btn sm" onclick="SWApp.toggleShotDone(${cur.shot_id}, false)">取消拍完（重拍）</button>`
                  : `<button class="sw-btn main" onclick="SWApp.toggleShotDone(${cur.shot_id}, true)">✓ 这一镜拍完了</button>`
              }
            </div>
          </div>
        </div>
      `;
    } else if (SW.shotTab === "list") {
      bodyHtml = `
        <div class="sw-card stack">
          ${shots
            .map((s, i) => {
              const d = doneMap[String(s.shot_id)];
              return `
                <div class="spread" style="padding:12px 0; border-bottom:1px solid var(--line); align-items:flex-start;">
                  <div class="grow">
                    <div class="row" style="gap:8px; margin-bottom:4px;">
                      <strong>第 ${s.shot_id} 镜</strong>
                      <span class="micro">${esc(s.shot_size || "MS")} · ${s.estimated_duration_sec || 3}s · ${esc(s.camera_angle_and_movement || "")}</span>
                      ${d ? `<span class="sw-pill">已拍完</span>` : ""}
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
          <div class="spread">
            <div class="choices">
              <button class="sw-choice ${!SW.actorFilter ? "on" : ""}" onclick="SWApp.setActorFilter('')">全部角色</button>
              ${speakers
                .map(
                  (sp) =>
                    `<button class="sw-choice ${SW.actorFilter === sp ? "on" : ""}" onclick="SWApp.setActorFilter('${esc(sp)}')">${esc(sp)}</button>`
                )
                .join("")}
            </div>
            <div class="row">
              <button class="sw-btn sm" onclick="SWApp.copyActorText()">复制当前台本</button>
              ${!isDemo ? `<button class="sw-btn main sm" onclick="SWApp.exportActorPdf()">导出演员 PDF</button>` : ""}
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
      <div class="spread" style="margin-bottom:14px;">
        <div class="row">
          <button class="sw-btn sm" onclick="SWApp.go('home')">← 工作台</button>
          <strong>${esc(ep.title || ep.plan.episode_title || "拍摄清单")}</strong>
          ${isDemo ? `<span class="sw-pill warn">官方示例</span>` : ""}
        </div>
        <span class="sw-pill">${doneCount} / ${shots.length} 镜已拍完</span>
      </div>

      <div class="spread" style="margin-bottom:14px;">
        <div class="choices">
          <button class="sw-choice ${SW.shotTab === "one" ? "on" : ""}" onclick="SWApp.setShotTab('one')">逐镜拍摄</button>
          <button class="sw-choice ${SW.shotTab === "list" ? "on" : ""}" onclick="SWApp.setShotTab('list')">完整清单</button>
          <button class="sw-choice ${SW.shotTab === "actor" ? "on" : ""}" onclick="SWApp.setShotTab('actor')">演员台本</button>
        </div>
        <div class="row">
          <button class="sw-btn sm" onclick="SWApp.copyFullPlanText()">复制清单文字</button>
          ${!isDemo ? `<button class="sw-btn sm" onclick="SWApp.exportDirectorXlsx()">导出 Excel</button>` : ""}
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

  async function openProjectLatest(projectId, tab = "one") {
    try {
      const res = await fetch(`/api/drama/projects/${encodeURIComponent(projectId)}/episodes`);
      if (!res.ok) throw new Error("无法加载分集列表");
      const eps = await res.json();
      if (!eps.length) {
        toast("该项目暂无分镜，已为你打开文案生成页");
        SW.scriptDraft.projectId = projectId;
        go("script");
        return;
      }
      const latest = eps[0];
      const detailRes = await fetch(
        `/api/drama/projects/${encodeURIComponent(projectId)}/episodes/${encodeURIComponent(latest.filename)}`
      );
      if (!detailRes.ok) throw new Error("无法读取分镜详情");
      const detail = await detailRes.json();
      SW.activeEpisode = {
        isDemo: false,
        project_id: projectId,
        episode_file: latest.filename,
        title: detail.episode_title || latest.episode_title || "未命名分镜",
        plan: detail.plan || {},
      };
      SW.activeShotIdx = 0;
      SW.shotTab = tab;
      SW.actorFilter = "";
      go("shot");
    } catch (err) {
      toast(err.message || "打开作品失败");
    }
  }

  async function submitScriptGeneration() {
    if (SW.generating) return;
    if (SW.deployMode === "public" && !SW.user) {
      if (window.FMAuth && typeof window.FMAuth.openAuth === "function") {
        window.FMAuth.openAuth("login", window.location.pathname + window.location.hash);
      }
      return;
    }
    const text = (SW.scriptDraft.text || "").trim();
    if (text.length < 10) {
      toast(`文案还差 ${10 - text.length} 字`);
      return;
    }
    SW.generating = true;
    SW.lastError = "";
    SW.abortCtrl = new AbortController();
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

      // 2. 流式调用真实导演分镜生成接口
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
          extra_notes: SW.scriptDraft.notes || `请给出适合${SW.scriptDraft.people}用${SW.scriptDraft.device}直接开拍的机位与动作说明`,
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

      // 成功后清空草稿项目绑定，方便下次新建独立作品
      SW.scriptDraft.projectId = "";
      saveLocalDraft();
      await loadUserAndProjects();

      SW.activeEpisode = {
        isDemo: false,
        project_id: pid,
        episode_file: donePayload.episode_file || "",
        title: donePayload.plan.episode_title || autoTitle,
        plan: donePayload.plan,
      };
      SW.activeShotIdx = 0;
      SW.shotTab = "one";
      SW.generating = false;
      toast("拍摄清单已生成！");
      go("shot");
    } catch (err) {
      SW.generating = false;
      if (err.name === "AbortError") {
        SW.lastError = "已停止本次生成，你的文案已完整保留。";
      } else {
        SW.lastError = err.message || "生成失败，请稍后重试。";
      }
      await loadUserAndProjects();
      renderAll();
    }
  }

  async function generateIdeaDraft() {
    if (SW.generating) return;
    const prompt = (SW.ideaDraft.prompt || "").trim();
    if (!prompt) {
      toast("请先输入一句故事灵感");
      return;
    }
    SW.generating = true;
    SW.lastError = "";
    SW.abortCtrl = new AbortController();
    renderAll();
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
      let reply = "";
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
          if (evt === "error") throw new Error(obj.message || obj.detail || "生成失败");
          if (evt === "delta" && obj.content) reply += obj.content;
        }
      }
      SW.ideaDraft.result = reply.replace(/```json[\s\S]*?(```|$)/gi, "").trim();
      SW.generating = false;
      await loadUserAndProjects();
      renderAll();
    } catch (err) {
      SW.generating = false;
      SW.lastError = err.name === "AbortError" ? "已停止生成" : err.message || "生成失败";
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
      SW.scriptDraft.text = "雨夜打烊，我刚翻过门牌，门缝里就滑进来一把旧钥匙。我蹲下捡起钥匙，抬头透过玻璃门看见三年前离开的人正站在雨里看着我。";
      saveLocalDraft();
      renderAll();
    },
    clearScriptDraft() {
      SW.scriptDraft.text = "";
      SW.scriptDraft.projectId = "";
      saveLocalDraft();
      renderAll();
    },
    submitScriptGeneration,
    stopGeneration() {
      if (SW.abortCtrl) SW.abortCtrl.abort();
    },
    setIdeaGenre(g) {
      SW.ideaDraft.genre = g;
      renderAll();
    },
    generateIdeaDraft,
    sendIdeaToScript() {
      SW.scriptDraft.text = SW.ideaDraft.result;
      SW.scriptDraft.projectId = "";
      saveLocalDraft();
      toast("已带入剧本草稿，确认参数后点击生成即可");
      go("script");
    },
    onLocalVideoSelected(input) {
      const file = input.files && input.files[0];
      const video = document.getElementById("swVideoPreview");
      if (!file || !video) return;
      video.src = URL.createObjectURL(file);
      video.style.display = "block";
    },
    addVideoNote() {
      const inp = document.getElementById("swVideoNoteInput");
      const v = (inp && inp.value || "").trim();
      if (!v) return;
      SW.videoNotes.push(v);
      inp.value = "";
      renderAll();
    },
    removeVideoNote(i) {
      SW.videoNotes.splice(i, 1);
      renderAll();
    },
    sendNotesToScript() {
      SW.scriptDraft.text = SW.videoNotes.join("\n");
      saveLocalDraft();
      go("script");
    },
    onWorksSearch(val) {
      SW.worksQuery = val;
      renderAll();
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
    setShotTab(t) {
      SW.shotTab = t;
      renderAll();
    },
    jumpShot(i) {
      SW.activeShotIdx = i;
      renderAll();
    },
    openShotFromList(i) {
      SW.activeShotIdx = i;
      SW.shotTab = "one";
      renderAll();
    },
    toggleShotDone(shotId, done) {
      const ep = SW.activeEpisode;
      if (!ep) return;
      setShotDone(ep.project_id || "demo", ep.episode_file || "demo", shotId, done);
      if (done && ep.plan && Array.isArray(ep.plan.shots)) {
        const doneMap = getShotDoneMap(ep.project_id || "demo", ep.episode_file || "demo");
        const nextIdx = ep.plan.shots.findIndex((s) => !doneMap[String(s.shot_id)]);
        if (nextIdx >= 0) SW.activeShotIdx = nextIdx;
        else toast("🎉 太棒了，全部镜头已拍完！");
      }
      renderAll();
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
        (s) => `第${s.shot_id}镜（${s.estimated_duration_sec || 3}s / ${s.shot_size || "MS"}）\n机位：${s.camera_angle_and_movement || ""}\n动作：${s.visual_and_acting || ""}\n台词：${s.dialogue || ""}`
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
      exportFile(
        "/api/drama/export-xlsx",
        { project_name: SW.activeEpisode.title, episode_label: "EP01", plan: SW.activeEpisode.plan },
        `${SW.activeEpisode.title}_分镜清单.xlsx`
      );
    },
    exportActorPdf() {
      if (!SW.activeEpisode || SW.activeEpisode.isDemo) return;
      exportFile(
        "/api/drama/export-actor-pdf",
        { project_name: SW.activeEpisode.title, episode_label: "EP01", plan: SW.activeEpisode.plan },
        `${SW.activeEpisode.title}_演员台本.pdf`
      );
    },
  };

  async function boot() {
    await loadUserAndProjects();
    const openedDemo = resolveInitialRoute();
    if (!openedDemo) renderAll();
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
