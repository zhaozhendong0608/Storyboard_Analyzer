/* FrameMind Operations Admin Console — Real Server-Side Admin Role Enforced */

(function () {
  const esc = FMAuth.esc;
  const STATUSES = ["收集中", "已采纳", "开发中", "已上线", "暂缓"];
  const CATS = ["现场拍摄", "台词排练", "剧本创作", "视频拆解", "分镜导出", "其他"];
  let overview = null;
  let activeTab = "users"; // users | triage | topics | group | audit | config
  let userFilter = "all";
  let userSearch = "";
  let userPage = 0;
  const USER_PAGE_SIZE = 20;

  function modal() {
    return document.getElementById("opsModal");
  }

  function pop(title, html, big = false) {
    const d = modal();
    d.className = big ? "big" : "";
    d.innerHTML = `<div class="dtop spread"><h2>${title}</h2><button class="x" aria-label="关闭" onclick="document.getElementById('opsModal').close()">×</button></div><div class="dbody">${html}<p class="error" id="opsErr"></p></div>`;
    if (!d.open) d.showModal();
  }

  async function init() {
    const st = await FMAuth.refresh();
    FMAuth.renderHeader("opsHeader", "ops");
    if (!st.authenticated) {
      document.getElementById("opsRoot").innerHTML =
        `<div class="panel center" style="padding:48px 24px"><h2>请先登录管理员账号</h2><p class="small mt">运营后台仅对获授权的管理员开放。</p><div class="top"><button class="btn pri" onclick="FMAuth.openAuth('login','/ops')">管理员登录</button></div></div>`;
      return;
    }
    if (st.user.role !== "admin") {
      document.getElementById("opsRoot").innerHTML =
        `<div class="panel center" style="padding:48px 24px"><h2>无权访问运营后台</h2><p class="small mt">当前账号（${esc(st.user.username)}）为普通用户，不具备管理权限。</p><div class="top"><a class="btn sec" href="/">返回首页</a></div></div>`;
      return;
    }
    await loadOverview();
    await renderTab();
  }

  async function loadOverview() {
    const res = await fetch("/api/ops/overview", { credentials: "same-origin" });
    if (!res.ok) return;
    overview = await res.json();
  }

  function shellHtml(bodyHtml) {
    const m = overview.metrics;
    const stats = [
      ["注册账户", m.total_users, `停用 ${m.disabled_users} 人`],
      ["已体验创作", m.activated_users, "至少成功生成 1 次"],
      ["明确 VIP 意向", m.free_vip_intent_users, "免费用户主动登记且未撤回"],
      ["有效 VIP", m.gift_vip_users + m.paid_vip_users, `赠送体验 ${m.gift_vip_users} · 付费 ${m.paid_vip_users}`],
    ];
    const tabs = [
      ["users", "用户管理"],
      ["vip_plan", "VIP 计划管理"],
      ["triage", `需求处理 (${m.pending_ideas})`],
      ["topics", "团队议题"],
      ["group", "群码管理"],
      ["audit", "操作记录"],
      ["config", "商业化配置"],
    ];
    return (
      `<div class="spread title wrap"><div><h2>创作者运营后台</h2><p>所有指标均基于服务端真实持久化记录实时计算。</p></div><a class="btn sec sm" href="/admin">旧版体验码管理 ↗</a></div>` +
      `<div class="metric">${stats.map(([l, v, s]) => `<div class="panel"><label>${l}</label><strong>${v}</strong><p>${s}</p></div>`).join("")}</div>` +
      `<div class="pillnav">${tabs.map(([k, l]) => `<button class="${activeTab === k ? "on" : ""}" onclick="OPS.setTab('${k}')">${l}</button>`).join("")}</div>` +
      bodyHtml
    );
  }

  async function setTab(t) {
    activeTab = t;
    await loadOverview();
    await renderTab();
  }

  async function renderTab() {
    const root = document.getElementById("opsRoot");
    if (activeTab === "users") {
      const offset = userPage * USER_PAGE_SIZE;
      const res = await fetch(`/api/ops/users?q=${encodeURIComponent(userSearch)}&filt=${encodeURIComponent(userFilter)}&limit=${USER_PAGE_SIZE}&offset=${offset}`, { credentials: "same-origin" });
      const data = await res.json();
      const total = data.total || 0;
      const maxPage = Math.max(0, Math.ceil(total / USER_PAGE_SIZE) - 1);
      const opts = [
        ["all", "全部用户"],
        ["vip_intent", "明确 VIP 意向"],
        ["intent_and_invite", "有意向且允许邀请"],
        ["allow_invite", "允许站内邀请"],
        ["has_cocreate", "有共创记录"],
        ["self_reported_group", "本人自报入群"],
        ["not_activated", "注册未创作"],
        ["gift_vip", "赠送体验 VIP"],
        ["paid_vip", "有效付费 VIP"],
        ["disabled", "已停用"],
      ];
      const rows = (data.items || [])
        .map((u) => {
          const ent = u.entitlement;
          const badge = u.status !== "active" ? '<span class="chip r">已停用</span>' : ent.is_unlimited ? '<span class="chip b">管理员</span>' : ent.is_paid_vip ? '<span class="chip y">付费 VIP</span>' : ent.is_gift_vip ? '<span class="chip y">体验 VIP</span>' : '<span class="chip g">免费</span>';
          const creditCol = ent.is_unlimited ? "无限" : `已用 ${ent.free_used} / 剩 ${ent.free_remaining}`;
          return `<tr><td><b>${esc(u.nickname)}</b><div class="mini muted">${esc(u.username)}${u.role === "admin" ? " · 管理员" : ""}</div></td><td>${badge}</td><td>${creditCol}</td><td>${["无记录", "已看群码", "自报加入"][u.group_status] || "无记录"}</td><td>${ent.is_vip || ent.is_unlimited ? "—" : u.vip_intent ? '<span class="chip b">主动登记</span>' : "未登记"}</td><td>${u.allow_interview_invite ? "已允许" : "未授权"}</td><td><button class="link" onclick='OPS.openUser(${JSON.stringify(u).replace(/'/g, "&#39;")})'>管理 →</button></td></tr>`;
        })
        .join("") || `<tr><td colspan="7" class="center muted">没有符合条件的用户</td></tr>`;
      root.innerHTML = shellHtml(
        `<div class="panel"><div class="filters"><input id="opsUserSearch" type="text" placeholder="搜索用户名或昵称" value="${esc(userSearch)}" onkeydown="if(event.key==='Enter')OPS.searchUsers()" /><select id="opsUserFilt" onchange="OPS.filterUsers(this.value)">${opts.map(([k, l]) => `<option value="${k}" ${userFilter === k ? "selected" : ""}>${l}</option>`).join("")}</select><button class="btn sec sm" onclick="OPS.searchUsers()">筛选</button></div><div class="tablebox"><table><thead><tr><th>创作者</th><th>状态 / 权益</th><th>免费额度</th><th>共创群</th><th>VIP 意向</th><th>站内邀请</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div><div class="spread mt"><span class="mini muted">共 ${total} 位用户 · 第 ${userPage + 1} / ${maxPage + 1} 页</span><div class="row"><button class="btn sec sm" ${userPage <= 0 ? "disabled" : ""} onclick="OPS.goUserPage(${userPage - 1})">上一页</button><button class="btn sec sm" ${userPage >= maxPage ? "disabled" : ""} onclick="OPS.goUserPage(${userPage + 1})">下一页</button></div></div></div>`
      );
    } else if (activeTab === "vip_plan") {
      // Admin 独有：VIP 计划与会员权益管理界面
      const c = overview.config || {};
      const m = overview.metrics || {};
      const subFilt = window._opsVipSubFilt || "vip_intent";
      const res = await fetch(`/api/ops/users?filt=${encodeURIComponent(subFilt)}&limit=50&offset=0`, { credentials: "same-origin" });
      const data = await res.json();
      const rows = (data.items || [])
        .map((u) => {
          const ent = u.entitlement || {};
          const badge = ent.is_paid_vip
            ? `<span class="chip y">付费 VIP</span>`
            : ent.is_gift_vip
            ? `<span class="chip y">体验 VIP</span>`
            : `<span class="chip b">明确意向</span>`;
          const expText = ent.is_vip ? esc(ent.vip_until || "有效期内") : esc(u.vip_intent_reason || "主动登记");
          return `<tr><td><b>${esc(u.nickname)}</b><div class="mini muted">@${esc(u.username)}</div></td><td>${badge}</td><td>${expText}</td><td>${u.allow_interview_invite ? "已授权" : "未授权"}</td><td><button class="link" onclick='OPS.openUser(${JSON.stringify(u).replace(/'/g, "&#39;")})'>赠送 / 管理 →</button></td></tr>`;
        })
        .join("") || `<tr><td colspan="5" class="center muted">当前分类下暂无创作者</td></tr>`;
      root.innerHTML = shellHtml(
        `<div class="panel">` +
          `<div class="spread"><div><h3 style="margin:0;">VIP 计划管理（管理员独有）</h3><p class="mini muted" style="margin:4px 0 0;">统一查看与调整新用户免费体验次数与体验 VIP 赠送天数，并管理 VIP 意向与有效会员名单。</p></div><span class="chip b">仅 Admin 可见</span></div>` +
          `<div class="metric mt" style="margin-bottom:14px;">` +
            `<div class="panel"><label>免费体验版</label><strong>${c.free_credits ?? 3} 次</strong><p>新注册创作者默认免费总额度（0~100 次）</p></div>` +
            `<div class="panel"><label>体验 / 付费 VIP</label><strong>有效期内畅享</strong><p>当前有效：体验 ${m.gift_vip_users || 0} 人 · 付费 ${m.paid_vip_users || 0} 人（不扣免费次数）</p></div>` +
            `<div class="panel"><label>默认赠送体验</label><strong>${c.gift_vip_days ?? 7} 天</strong><p>待跟进明确 VIP 意向：${m.free_vip_intent_users || 0} 人</p></div>` +
          `</div>` +
          `<div class="row" style="gap:10px; align-items:flex-end; flex-wrap:wrap; padding:12px; border:1px solid var(--line, #e5e3dc); border-radius:10px; margin-bottom:16px;">` +
            `<div><label class="field">新用户免费次数（0~100）</label><input id="vipPlanFree" type="number" min="0" max="100" value="${c.free_credits ?? 3}" style="width:140px;" /></div>` +
            `<div><label class="field">赠送体验天数（1~365）</label><input id="vipPlanGiftDays" type="number" min="1" max="365" value="${c.gift_vip_days ?? 7}" style="width:140px;" /></div>` +
            `<button class="btn pri sm" onclick="OPS.saveVipPlanPolicy()">保存 VIP 计划参数</button>` +
          `</div>` +
          `<div class="pillnav" style="margin-bottom:12px;">` +
            `<button class="${subFilt === "vip_intent" ? "on" : ""}" onclick="OPS.setVipSubFilt('vip_intent')">明确 VIP 意向 (${m.free_vip_intent_users || 0})</button>` +
            `<button class="${subFilt === "gift_vip" ? "on" : ""}" onclick="OPS.setVipSubFilt('gift_vip')">体验 VIP (${m.gift_vip_users || 0})</button>` +
            `<button class="${subFilt === "paid_vip" ? "on" : ""}" onclick="OPS.setVipSubFilt('paid_vip')">付费 VIP (${m.paid_vip_users || 0})</button>` +
          `</div>` +
          `<div class="tablebox"><table><thead><tr><th>创作者</th><th>VIP 状态</th><th>到期时间 / 意向原因</th><th>访谈授权</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>` +
        `</div>`
      );
    } else if (activeTab === "triage") {
      const res = await fetch("/api/ops/ideas", { credentials: "same-origin" });
      const data = await res.json();
      const html = (data.items || [])
        .map(
          (p) =>
            `<div class="post"><div class="grow cut"><div class="row wrap"><span class="chip">${esc(p.status)}</span><span class="chip">${esc(p.category)}</span><span class="chip v">${p.is_public ? "公开" : "私密"}</span><span class="mini muted">${esc(p.code)} · ${esc(p.author_nickname)} (@${esc(p.author_username || "")})</span></div><h3 class="mt">${esc(p.title)}</h3><p>${esc(p.body)}</p>${p.team_reply ? `<div class="reply"><b>给用户的回复　</b>${esc(p.team_reply)}</div>` : ""}${p.internal_note ? `<div class="notice warn mt"><b>内部备注（仅团队可见）：</b>${esc(p.internal_note)}</div>` : ""}</div><button class="btn sec sm" onclick='OPS.openIdeaRespond(${JSON.stringify(p).replace(/'/g, "&#39;")})'>处理</button></div>`
        )
        .join("") || `<div class="notice">暂无创作者提交的需求。</div>`;
      root.innerHTML = shellHtml(`<div class="panel">${html}</div>`);
    } else if (activeTab === "topics") {
      const res = await fetch("/api/ops/topics", { credentials: "same-origin" });
      const data = await res.json();
      const html = (data.items || [])
        .map(
          (t) =>
            `<div class="post"><div class="grow"><div class="row wrap"><span class="chip">${esc(t.status)}</span><span class="chip">${esc(t.category)}</span>${t.is_weekly_featured ? '<span class="chip g">本周置顶</span>' : ""}${t.archived ? '<span class="chip r">已归档</span>' : ""}</div><h3 class="mt">${esc(t.title)}</h3><p>${esc(t.summary)}</p></div><button class="btn sec sm" onclick="OPS.toggleTopicArchive(${t.id}, ${t.archived ? "false" : "true"})">${t.archived ? "恢复" : "归档"}</button></div>`
        )
        .join("");
      root.innerHTML = shellHtml(
        `<div class="panel"><div class="spread mb"><h3>团队议题管理</h3><button class="btn pri sm" onclick="OPS.openCreateTopic()">+ 发布新议题</button></div>${html || '<div class="notice">暂无议题</div>'}</div>`
      );
    } else if (activeTab === "group") {
      const g = overview.group;
      root.innerHTML = shellHtml(
        `<div class="columns"><div class="panel"><h3>共创群二维码配置</h3><p class="small mt">图片存放于受保护存储目录，仅已登录正常用户主动查看时返回。</p><form id="opsGroupForm" onsubmit="OPS.saveGroup(event)">` +
          `<label class="field" for="gName">群名称</label><input id="gName" name="name" type="text" maxlength="40" value="${esc(g.name)}" required />` +
          `<label class="field" for="gFile">上传/更换二维码（PNG / JPG / WebP，≤ 2MB）</label><input id="gFile" name="file" type="file" accept="image/png,image/jpeg,image/webp" />` +
          `<div class="grid2"><div><label class="field" for="gExp">展示截止日期（含当天）</label><input id="gExp" name="expires_at" type="date" value="${esc(g.expires_at)}" required /></div>` +
          `<div><label class="field" for="gMode">入群状态</label><select id="gMode" name="mode"><option value="open" ${g.mode === "open" ? "selected" : ""}>开放邀请</option><option value="paused" ${g.mode === "paused" ? "selected" : ""}>暂停展示</option><option value="full" ${g.mode === "full" ? "selected" : ""}>群已满员</option></select></div></div>` +
          `<div class="top row wrap"><button class="btn pri" type="submit">保存群配置</button>${g.has_image ? `<button type="button" class="btn sec" onclick="OPS.clearGroupQR()">撤下当前二维码</button>` : ""}</div></form></div>` +
          `<div class="panel center"><h3>当前状态</h3>${g.has_image ? `<img class="qr" src="/api/ops/group/qr?v=${g.version}&t=${Date.now()}" alt="当前群码" />` : `<div class="notice warn mt">暂未配置二维码图片</div>`}<div class="mt"><span class="chip ${g.available ? "g" : "y"}">${esc(g.status_label)}</span> <span class="chip">v${g.version}</span></div><div class="notice top">失效反馈：${g.invalid_reports_count} 人<br/>查看过群码：${g.viewed_users_count} 人<br/>自报已加入：${g.self_reported_joined_count} 人<br/>更新人：${esc(g.updated_by_name)} (${esc(g.updated_at)})</div></div></div>`
      );
    } else if (activeTab === "audit") {
      const res = await fetch("/api/ops/audit-logs", { credentials: "same-origin" });
      const data = await res.json();
      const rows = (data.items || [])
        .map((l) => `<tr><td>${esc(l.created_at)}</td><td>${esc(l.operator_username)}</td><td>${esc(l.action)}</td><td>${esc(l.target_type)}#${esc(l.target_id)}</td><td>${esc(l.reason)}</td><td>${esc(l.result)}</td></tr>`)
        .join("") || `<tr><td colspan="6" class="center muted">暂无操作记录</td></tr>`;
      root.innerHTML = shellHtml(`<div class="panel"><div class="tablebox"><table><thead><tr><th>时间</th><th>操作人</th><th>动作</th><th>对象</th><th>原因</th><th>结果</th></tr></thead><tbody>${rows}</tbody></table></div></div>`);
    } else if (activeTab === "config") {
      const c = overview.config;
      root.innerHTML = shellHtml(
        `<div class="panel"><h3>商业化与功能开关配置</h3><div class="grid2 mt">` +
          `<div><label class="field">新用户免费体验次数</label><input id="cfgFree" type="number" min="0" max="100" value="${c.free_credits}" /></div>` +
          `<div><label class="field">运营赠送体验 VIP 天数</label><input id="cfgGift" type="number" min="1" max="365" value="${c.gift_vip_days}" /></div></div>` +
          `<label class="check"><input id="cfgReg" type="checkbox" ${c.registration_enabled ? "checked" : ""} /><span>开放新用户自助注册</span></label>` +
          `<label class="check"><input id="cfgCC" type="checkbox" ${c.cocreate_enabled ? "checked" : ""} /><span>开放创作者共创空间</span></label>` +
          `<label class="check"><input id="cfgP2" type="checkbox" ${c.phase2_public_forum_enabled ? "checked" : ""} /><span>开启二期公开讨论与投票（生产默认关闭，上线前须复核内容治理）</span></label>` +
          `<div class="top"><button class="btn pri" onclick="OPS.saveConfig()">保存配置</button></div></div>`
      );
    }
  }

  function searchUsers() {
    userSearch = document.getElementById("opsUserSearch")?.value || "";
    userPage = 0;
    renderTab();
  }
  function filterUsers(v) {
    userFilter = v;
    userPage = 0;
    renderTab();
  }
  function goUserPage(p) {
    userPage = Math.max(0, p);
    renderTab();
  }

  function openUser(u) {
    const ent = u.entitlement;
    const actions = [];
    if (u.status !== "active") {
      actions.push(["enable", "恢复账户使用（不补发新手额度）"]);
    } else {
      actions.push(["disable", "停用账户（立即作废所有会话）"]);
      if (!ent.is_paid_vip && !ent.is_gift_vip) actions.push(["gift_vip", `赠送 ${overview.config.gift_vip_days} 天体验 VIP`]);
      if (ent.is_gift_vip) actions.push(["end_gift_vip", "提前结束赠送体验 VIP"]);
      if (u.allow_interview_invite) actions.push(["send_interview_invite", "发送本轮站内内测/访谈邀请"]);
    }
    pop(
      `管理 · ${esc(u.nickname)}`,
      `<div class="notice">用户名：${esc(u.username)} · 来源：${esc(u.source)}<br/>免费额度：已用 ${ent.free_used} / 剩余 ${ent.free_remaining}<br/>VIP 意向：${u.vip_intent ? esc(u.vip_intent_reason || "主动登记") : "未登记"} · 站内邀请授权：${u.allow_interview_invite ? "是" : "否"}</div>` +
        `<label class="field" for="opsAct">管理操作</label><select id="opsAct">${actions.map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}</select>` +
        `<label class="field" for="opsReason">内部审计原因（必填，仅管理员可见，绝不发给用户）</label><input id="opsReason" type="text" maxlength="100" placeholder="例如：首轮核心种子用户定向回访" />` +
        `<label class="field" for="opsUserMsg">发给用户的站内邀请文案（仅发送邀请时生效，留空使用默认礼貌模板）</label><input id="opsUserMsg" type="text" maxlength="200" placeholder="例如：诚邀你参与本周新功能内测交流…" />` +
        `<label class="check"><input id="opsConfirm" type="checkbox" /><span>我已核对目标账号与操作影响</span></label>` +
        `<div class="top"><button class="btn pri fill" onclick="OPS.applyUser(${u.id})">确认执行</button></div>`
    );
  }

  async function applyUser(uid) {
    const errEl = document.getElementById("opsErr");
    errEl.textContent = "";
    const action = document.getElementById("opsAct").value;
    const reason = (document.getElementById("opsReason").value || "").trim();
    if (!reason || !document.getElementById("opsConfirm").checked) {
      errEl.textContent = "请填写变更原因并勾选确认复核。";
      return;
    }
    const user_message = (document.getElementById("opsUserMsg")?.value || "").trim();
    const res = await fetch(`/api/ops/users/${uid}/action`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ action, reason, user_message }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      errEl.textContent = data.detail || "操作失败";
      return;
    }
    modal().close();
    await loadOverview();
    await renderTab();
    FMAuth.snack("已执行并写入审计日志");
  }

  function openIdeaRespond(p) {
    const commentsHtml = (p.comments || []).length
      ? `<div class="ledger mt">${p.comments.map((c) => `<p><b>${esc(c.author_nickname)}</b> <span class="mini muted">${esc(c.created_at)}</span><br/>${esc(c.body)}</p>`).join("")}</div>`
      : "";
    const histHtml = (p.history || []).length
      ? `<div class="notice mt"><b>状态变更记录：</b><br/>${p.history.map((h) => `${esc(h.created_at)} · ${esc(h.from_status)} → ${esc(h.to_status)}`).join("<br/>")}</div>`
      : "";
    pop(
      `处理需求 · ${esc(p.code)}`,
      `<strong>${esc(p.title)}</strong><p class="small mt">${esc(p.body)}</p>${commentsHtml}${histHtml}` +
        `<label class="field" for="rStatus">当前进度</label><select id="rStatus">${STATUSES.map((s) => `<option ${s === p.status ? "selected" : ""}>${s}</option>`).join("")}</select>` +
        `<label class="field" for="rReply">给创作者的回复（同步写入站内消息）</label><textarea id="rReply" maxlength="500">${esc(p.team_reply || "")}</textarea>` +
        `<label class="field" for="rNote">团队内部备注（仅管理员可见，绝不发给用户）</label><textarea id="rNote" maxlength="500">${esc(p.internal_note || "")}</textarea>` +
        `<div class="top"><button class="btn pri fill" onclick="OPS.submitIdeaRespond(${p.id})">保存并通知创作者</button></div>`,
      true
    );
  }

  async function submitIdeaRespond(id) {
    const errEl = document.getElementById("opsErr");
    errEl.textContent = "";
    const status = document.getElementById("rStatus").value;
    const team_reply = (document.getElementById("rReply").value || "").trim();
    const internal_note = (document.getElementById("rNote").value || "").trim();
    if (!team_reply) {
      errEl.textContent = "请填写给创作者的处理说明。";
      return;
    }
    const res = await fetch(`/api/ops/ideas/${id}/respond`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ status, team_reply, internal_note }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      errEl.textContent = data.detail || "保存失败";
      return;
    }
    modal().close();
    await loadOverview();
    await renderTab();
    FMAuth.snack("需求状态已更新并发送站内消息");
  }

  function openCreateTopic() {
    pop(
      "发布团队议题",
      `<label class="field">议题标题</label><input id="tTitle" type="text" maxlength="60" />` +
        `<label class="field">分类</label><select id="tCat">${CATS.map((c) => `<option>${c}</option>`).join("")}</select>` +
        `<label class="field">引导说明</label><textarea id="tSum" maxlength="400"></textarea>` +
        `<label class="check"><input id="tFeat" type="checkbox" checked /><span>设为本周置顶头脑风暴</span></label>` +
        `<div class="top"><button class="btn pri fill" onclick="OPS.createTopic()">发布议题</button></div>`
    );
  }

  async function createTopic() {
    const title = (document.getElementById("tTitle").value || "").trim();
    const category = document.getElementById("tCat").value;
    const summary = (document.getElementById("tSum").value || "").trim();
    const is_weekly_featured = document.getElementById("tFeat").checked;
    const res = await fetch("/api/ops/topics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ title, category, summary, status: "收集中", is_weekly_featured }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      document.getElementById("opsErr").textContent = data.detail || "发布失败";
      return;
    }
    modal().close();
    await renderTab();
    FMAuth.snack("团队议题已发布");
  }

  async function toggleTopicArchive(id, archived) {
    await fetch(`/api/ops/topics/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ archived }),
    });
    await renderTab();
  }

  async function saveGroup(e) {
    e.preventDefault();
    const fd = new FormData(document.getElementById("opsGroupForm"));
    const res = await fetch("/api/ops/group", { method: "POST", credentials: "same-origin", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      FMAuth.snack(data.detail || "保存失败");
      return;
    }
    await loadOverview();
    await renderTab();
    FMAuth.snack("共创群配置已保存");
  }

  async function clearGroupQR() {
    if (!confirm("确认撤下当前共创群二维码？撤下后前台将显示「暂未配置」。")) return;
    const fd = new FormData(document.getElementById("opsGroupForm"));
    fd.set("clear_image", "true");
    fd.delete("file");
    const res = await fetch("/api/ops/group", { method: "POST", credentials: "same-origin", body: fd });
    if (res.ok) {
      await loadOverview();
      await renderTab();
      FMAuth.snack("已撤下当前二维码");
    } else {
      FMAuth.snack("撤下失败，请重试");
    }
  }

  async function saveConfig() {
    const updates = {
      free_credits: Number(document.getElementById("cfgFree").value),
      gift_vip_days: Number(document.getElementById("cfgGift").value),
      registration_enabled: document.getElementById("cfgReg").checked,
      cocreate_enabled: document.getElementById("cfgCC").checked,
      phase2_public_forum_enabled: document.getElementById("cfgP2").checked,
    };
    const res = await fetch("/api/ops/config", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ updates, reason: "后台调整商业化参数" }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      await loadOverview();
      FMAuth.snack("商业化配置已保存");
    } else {
      FMAuth.snack(data.detail || "配置保存失败，请检查输入是否为合法整数");
    }
  }

  async function setVipSubFilt(f) {
    window._opsVipSubFilt = f;
    await renderTab();
  }

  async function saveVipPlanPolicy() {
    const freeVal = Number(document.getElementById("vipPlanFree").value);
    const giftVal = Number(document.getElementById("vipPlanGiftDays").value);
    if (!Number.isInteger(freeVal) || freeVal < 0 || freeVal > 100) {
      FMAuth.snack("新用户免费次数必须为 0 到 100 之间的整数");
      return;
    }
    if (!Number.isInteger(giftVal) || giftVal < 1 || giftVal > 365) {
      FMAuth.snack("赠送体验天数必须为 1 到 365 之间的整数");
      return;
    }
    const updates = {
      free_credits: freeVal,
      gift_vip_days: giftVal,
    };
    const res = await fetch("/api/ops/config", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ updates, reason: "VIP 计划管理调整权益参数" }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      await loadOverview();
      await renderTab();
      FMAuth.snack("VIP 计划参数已保存并生效");
    } else {
      FMAuth.snack(data.detail || "保存失败，请检查输入是否为合法整数");
    }
  }

  window.OPS = { setTab, searchUsers, filterUsers, goUserPage, openUser, applyUser, openIdeaRespond, submitIdeaRespond, openCreateTopic, createTopic, toggleTopicArchive, saveGroup, clearGroupQR, saveConfig, setVipSubFilt, saveVipPlanPolicy };
  document.addEventListener("DOMContentLoaded", init);
})();
