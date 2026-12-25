/* FrameMind Co-Create Space — Private Ideas, Team Topics, Voluntary Group QR & Feature-Gated Phase 2 */

(function () {
  const esc = FMAuth.esc;
  const doodle =
    '<svg viewBox="0 0 235 130" fill="none" stroke="#294939" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"><path d="M34 21h96q13 0 13 13v36q0 13-13 13H71l-22 20 3-20H34q-13 0-13-13V34q0-13 13-13" fill="#fffdfa"/><path d="M42 42h65m-65 14h41"/><path d="M112 54h78q12 0 12 12v28q0 12-12 12h-9l2 16-20-16h-51q-12 0-12-12V66q0-12 12-12" fill="#ff9b6c"/><path d="M125 80h1m23 0h1m23 0h1" stroke-width="7"/><path d="M178 11v19m-9-10h18m15 24 12-11m-9 22 18-2M9 92l-5 5m17 8-4 10"/></svg>';

  const STATUS_COLOR = { 收集中: "", 已采纳: "b", 开发中: "y", 已上线: "g", 暂缓: "v" };
  let overview = null;
  let publicIdeas = [];
  let activeTab = "topics"; // topics | mine | pub_hot | pub_mine | pub_progress

  function modal() {
    return document.getElementById("ccModal");
  }

  function pop(title, html, big = false) {
    const d = modal();
    d.className = big ? "big" : "";
    d.innerHTML = `<div class="dtop spread"><h2>${title}</h2><button class="x" aria-label="关闭" onclick="document.getElementById('ccModal').close()">×</button></div><div class="dbody">${html}<p class="error" id="ccErr"></p></div>`;
    if (!d.open) d.showModal();
  }

  async function init() {
    const st = await FMAuth.refresh();
    FMAuth.renderHeader("ccHeader", "cocreate");
    if (!st.authenticated) {
      document.getElementById("ccRoot").innerHTML =
        `<div class="panel center" style="padding:48px 24px"><h2>登录后进入创作者共创空间</h2><p class="small mt">向团队私密反馈拍摄难题、跟踪采纳进度，或自愿查看共创群二维码。</p><div class="top"><button class="btn pri" onclick="FMAuth.openAuth('register','/cocreate')">注册 / 登录</button></div></div>`;
      return;
    }
    await loadOverview();
    if (window.location.hash === "#group") {
      openGroupQR();
    } else {
      const m = (window.location.hash || "").match(/^#idea-(\d+)$/);
      if (m) openIdea(Number(m[1]));
    }
  }

  async function loadOverview() {
    const res = await fetch("/api/cocreate/overview", { credentials: "same-origin" });
    if (!res.ok) {
      document.getElementById("ccRoot").innerHTML = `<div class="panel"><p class="error">加载失败，请刷新重试。</p></div>`;
      return;
    }
    overview = await res.json();
    if (overview.phase2_enabled && activeTab.startsWith("pub_")) {
      await loadPublicIdeas(activeTab.replace("pub_", ""));
    }
    render();
  }

  async function loadPublicIdeas(tab) {
    const res = await fetch(`/api/cocreate/public/ideas?tab=${encodeURIComponent(tab)}`, { credentials: "same-origin" });
    if (res.ok) {
      const data = await res.json();
      publicIdeas = data.items || [];
    }
  }

  function statusChip(s) {
    return `<span class="chip ${STATUS_COLOR[s] || ""}">${esc(s)}</span>`;
  }

  function render() {
    const st = FMAuth.getState();
    const u = st.user;
    const weekly = overview.weekly_topic;
    const g = overview.group;
    const p2 = overview.phase2_enabled;

    let tabsHtml = `<button class="${activeTab === "topics" ? "on" : ""}" onclick="CC.setTab('topics')">团队议题</button>` +
      `<button class="${activeTab === "mine" ? "on" : ""}" onclick="CC.setTab('mine')">我的建议 · ${overview.my_ideas.length}</button>`;
    if (p2) {
      tabsHtml += `<button class="${activeTab === "pub_hot" ? "on" : ""}" onclick="CC.setTab('pub_hot')">热门想法</button>` +
        `<button class="${activeTab === "pub_mine" ? "on" : ""}" onclick="CC.setTab('pub_mine')">我参与的</button>` +
        `<button class="${activeTab === "pub_progress" ? "on" : ""}" onclick="CC.setTab('pub_progress')">进度看板</button>`;
    }

    let listHtml = "";
    if (activeTab === "topics") {
      listHtml =
        overview.topics
          .map(
            (t) =>
              `<div class="post"><div class="grow"><div class="row wrap">${statusChip(t.status)}<span class="chip">${esc(t.category)}</span></div><h3 class="mt">${esc(t.title)}</h3><p>${esc(t.summary)}</p><button class="link" onclick="CC.openWriteIdea(${t.id}, '${esc(t.title)}', '${esc(t.category)}')">我也遇到过，私密补充 →</button></div></div>`
          )
          .join("") || `<div class="notice">暂无团队议题，你仍可以直接点击右上角「提出想法」。</div>`;
    } else if (activeTab === "mine") {
      listHtml =
        overview.my_ideas
          .map(
            (p) =>
              `<div class="post"><span class="ico">🔒</span><div class="grow cut"><div class="row wrap">${statusChip(p.status)}<span class="chip">${esc(p.category)}</span><span class="chip v">仅本人和团队可见</span><span class="mini muted">${esc(p.code)}</span></div><h3 class="mt"><button class="left" onclick="CC.openIdea(${p.id})">${esc(p.title)}</button></h3><p>${esc(p.body)}</p><div class="row meta"><button class="small link" onclick="CC.openIdea(${p.id})">查看详情 / 补充 (${p.comments.length})</button></div>${p.team_reply ? `<div class="reply"><b>团队回复　</b>${esc(p.team_reply)}</div>` : ""}</div></div>`
          )
          .join("") || `<div class="notice">还没有私密建议。点击「提出想法」，留下你的第一条反馈。</div>`;
    } else if (p2) {
      listHtml =
        publicIdeas
          .map(
            (p) =>
              `<div class="post"><button class="vote ${p.voted_by_me ? "on" : ""}" onclick="CC.vote(${p.id})">▲<span>${p.votes_count}</span><span class="mini">${p.voted_by_me ? "已支持" : "支持"}</span></button><div class="grow cut"><div class="row wrap">${statusChip(p.status)}<span class="chip">${esc(p.category)}</span></div><h3 class="mt"><button class="left" onclick="CC.openIdea(${p.id})">${esc(p.title)}</button></h3><p>${esc(p.body)}</p><div class="row meta"><span class="mini muted">${esc(p.author_nickname)}</span><button class="small link" onclick="CC.openIdea(${p.id})">讨论 (${p.comments.length})</button></div>${p.team_reply ? `<div class="reply"><b>团队回复　</b>${esc(p.team_reply)}</div>` : ""}</div></div>`
          )
          .join("") || `<div class="notice">暂无公开讨论记录。</div>`;
    }

    const weeklyHtml = weekly
      ? `<div class="panel forest"><div class="eyebrow">✦ 本周头脑风暴</div><h2 class="mt">${esc(weekly.title)}</h2><p class="small mt">${esc(weekly.summary)}</p><button style="color:#ffb99e" class="mt small" onclick="CC.openWriteIdea(${weekly.id}, '${esc(weekly.title)}', '${esc(weekly.category)}')">分享我的拍摄经历 →</button><div class="deco">${doodle}</div></div>`
      : "";

    document.getElementById("ccRoot").innerHTML =
      `<div class="spread title wrap"><div><h2>共创空间</h2><p>开发者每周抛出一个拍摄难题。你的建议默认仅自己与团队可见。</p></div><button class="btn pri" onclick="CC.openWriteIdea()">+ 提出想法</button></div>` +
      `<div class="columns"><div class="stack">${weeklyHtml}<div class="panel"><div class="pillnav">${tabsHtml}</div>${listHtml}</div></div>` +
      `<aside class="stack side">` +
      `<div class="panel"><div class="boxart">${doodle}</div><h3>${esc(g.name)}</h3><p class="small mt">想和其他创作者聊拍法、试新功能？可以扫码进群，也可以留在站内提建议。</p><div class="mt"><button class="btn sec fill" onclick="CC.openGroupQR()">查看群二维码</button></div><p class="mini muted mt">${u.group_status === 2 ? "你已自行标记加入（可随时撤回）。" : "加入完全自愿 · 不影响免费使用"}</p></div>` +
      `<div class="panel"><h3>我们会怎么处理？</h3><p class="small mt">每周整理建议，提炼通用问题。你可以在「我的建议」里跟踪进展，团队回复也会同步到站内消息。</p><div class="mt"><a class="btn sec fill sm" href="/account">查看我的消息</a></div></div>` +
      `</aside></div>`;
  }

  async function setTab(t) {
    activeTab = t;
    if (t.startsWith("pub_")) {
      await loadPublicIdeas(t.replace("pub_", ""));
    }
    render();
  }

  function openWriteIdea(topicId = null, presetTitle = "", presetCat = "现场拍摄") {
    const cats = ["现场拍摄", "台词排练", "剧本创作", "视频拆解", "分镜导出", "其他"];
    pop(
      "把一个难题交给我们",
      `<p class="small">用一次真实经历描述问题，暂时不用想功能名称。</p>` +
        `<label class="field" for="ideaTitle">一句话概括（最多 48 字）</label><input id="ideaTitle" type="text" maxlength="48" value="${esc(presetTitle)}" placeholder="例如，演员临时改词，两份表怎么同步？" />` +
        `<label class="field" for="ideaCat">创作环节</label><select id="ideaCat">${cats.map((c) => `<option ${c === presetCat ? "selected" : ""}>${c}</option>`).join("")}</select>` +
        `<label class="field" for="ideaBody">发生了什么？希望怎么改？（最多 600 字）</label><textarea id="ideaBody" maxlength="600" placeholder="上一次拍摄时，我花了……"></textarea>` +
        `<div class="notice memo mt">仅你和获授权团队成员可见，不会自动转发到共创群。</div>` +
        `<div class="top"><button class="btn pri fill" id="ideaSubmitBtn" onclick="CC.submitIdea(${topicId || "null"})">提交私密建议</button></div>`
    );
  }

  async function submitIdea(topicId) {
    const btn = document.getElementById("ideaSubmitBtn");
    const errEl = document.getElementById("ccErr");
    errEl.textContent = "";
    const title = (document.getElementById("ideaTitle").value || "").trim();
    const body = (document.getElementById("ideaBody").value || "").trim();
    const category = document.getElementById("ideaCat").value;
    if (!title || !body) {
      errEl.textContent = "请补充标题和具体使用场景。";
      return;
    }
    btn.disabled = true;
    try {
      const res = await fetch("/api/cocreate/ideas", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ title, body, category, topic_id: topicId, is_public: false }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        errEl.textContent = data.detail || "提交失败";
        return;
      }
      modal().close();
      activeTab = "mine";
      await loadOverview();
      FMAuth.snack(`已私密提交（编号 ${data.idea.code}）`);
    } finally {
      btn.disabled = false;
    }
  }

  async function openIdea(ideaId) {
    const res = await fetch(`/api/cocreate/ideas/${ideaId}`, { credentials: "same-origin" });
    if (!res.ok) {
      FMAuth.snack("无法读取该建议详情");
      return;
    }
    const { idea } = await res.json();
    const commentsHtml = idea.comments.length
      ? idea.comments.map((c) => `<div class="line cut"><b class="small">${esc(c.author_nickname)}</b> <span class="mini muted">${esc(c.created_at)}</span><p class="small mt">${esc(c.body)}</p></div>`).join("")
      : `<p class="notice">暂无补充说明，可以在下方继续补充场景。</p>`;
    pop(
      esc(idea.title),
      `<div class="row wrap mb">${statusChip(idea.status)}<span class="chip">${esc(idea.category)}</span><span class="mini muted">${esc(idea.code)}</span></div>` +
        `<p class="small cut">${esc(idea.body)}</p>` +
        (idea.team_reply ? `<div class="reply"><b>团队回复　</b>${esc(idea.team_reply)}</div>` : "") +
        `<div class="top">${commentsHtml}</div>` +
        `<textarea id="commentInput" class="mt" maxlength="300" placeholder="补充更多现场细节（最多 300 字）…"></textarea>` +
        `<div class="top"><button class="btn pri fill" onclick="CC.addComment(${idea.id})">发送补充说明</button></div>`,
      true
    );
  }

  async function addComment(ideaId) {
    const errEl = document.getElementById("ccErr");
    errEl.textContent = "";
    const body = (document.getElementById("commentInput").value || "").trim();
    if (!body) {
      errEl.textContent = "请先填写补充内容。";
      return;
    }
    const res = await fetch(`/api/cocreate/ideas/${ideaId}/comments`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ body }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      errEl.textContent = data.detail || "发送失败";
      return;
    }
    await loadOverview();
    openIdea(ideaId);
  }

  async function vote(ideaId) {
    const res = await fetch(`/api/cocreate/ideas/${ideaId}/vote`, { method: "POST", credentials: "same-origin" });
    if (res.ok) {
      await loadPublicIdeas(activeTab.replace("pub_", ""));
      render();
    }
  }

  async function openGroupQR() {
    const res = await fetch("/api/cocreate/group/status", { credentials: "same-origin" });
    if (!res.ok) return;
    const g = await res.json();
    if (g.available) {
      const qrUrl = `/api/cocreate/group/qr?v=${g.version}&t=${Date.now()}`;
      pop(
        esc(g.name),
        `<p class="small">只讨论创作方法和产品需求。请勿在群内发送账号密码、恢复码、客户资料或未授权剧本。</p>` +
          `<div class="center mt"><img class="qr" src="${qrUrl}" alt="共创群二维码" /><p class="mini muted">展示有效期至 ${esc(g.expires_at)} · 手机可长按保存图片后在群应用内识别</p></div>` +
          `<label class="check"><input type="checkbox" ${g.my_group_status === 2 ? "checked" : ""} onchange="CC.selfReportGroup(this.checked, this)" /><span>我已加入群聊（自愿标记，可随时取消）</span></label>` +
          `<button class="link mt" id="qrInvalidBtn" onclick="CC.reportInvalidQR(${g.version})">二维码失效？反馈给管理员</button>` +
          `<p class="mini muted mt">打开群码不会把账号资料发送到群里，系统不自动判断外部入群状态。</p>`
      );
    } else {
      pop(
        esc(g.name),
        `<div class="notice warn mt">${esc(g.status_label)}。欢迎先在站内共创空间提交建议，功能照常开放。</div>` +
          `<div class="top"><button class="btn pri fill" onclick="document.getElementById('ccModal').close();CC.openWriteIdea()">先在站内提建议</button></div>`
      );
    }
  }

  async function selfReportGroup(joined, checkboxEl) {
    const res = await fetch("/api/cocreate/group/self-report", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ joined }),
    });
    if (!res.ok) {
      if (checkboxEl) checkboxEl.checked = !joined;
      FMAuth.snack("保存失败，请重试");
      return;
    }
    await FMAuth.refresh();
    render();
    FMAuth.snack(joined ? "已自愿标记加入" : "已撤回入群标记");
  }

  async function reportInvalidQR(version) {
    const btn = document.getElementById("qrInvalidBtn");
    const res = await fetch("/api/cocreate/group/report-invalid", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ group_version: version }),
    });
    if (!res.ok) {
      FMAuth.snack("反馈失败，请重试");
      return;
    }
    if (btn) {
      btn.textContent = "已反馈给管理员";
      btn.disabled = true;
    }
  }

  window.CC = { setTab, openWriteIdea, submitIdea, openIdea, addComment, vote, openGroupQR, selfReportGroup, reportInvalidQR };
  document.addEventListener("DOMContentLoaded", init);
})();
