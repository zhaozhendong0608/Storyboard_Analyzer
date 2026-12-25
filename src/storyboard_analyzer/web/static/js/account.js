/* FrameMind My Account Page — Profile, Entitlements, Recovery Code, Inbox, Consent & VIP Intent */

(function () {
  const esc = FMAuth.esc;
  let notifications = [];

  function modal() {
    return document.getElementById("accModal");
  }

  function pop(title, html) {
    const d = modal();
    d.innerHTML = `<div class="dtop spread"><h2>${title}</h2><button class="x" aria-label="关闭" onclick="document.getElementById('accModal').close()">×</button></div><div class="dbody">${html}<p class="error" id="accErr"></p></div>`;
    if (!d.open) d.showModal();
  }

  async function init() {
    const st = await FMAuth.refresh();
    FMAuth.renderHeader("accHeader", "account");
    if (!st.authenticated) {
      document.getElementById("accRoot").innerHTML =
        `<div class="panel center" style="padding:48px 24px"><h2>登录后管理你的账户</h2><p class="small mt">查看剩余体验额度、站内消息、恢复码设置和共创偏好。</p><div class="top"><button class="btn pri" onclick="FMAuth.openAuth('login','/account')">登录 / 注册</button></div></div>`;
      return;
    }
    const res = await fetch("/api/auth/notifications", { credentials: "same-origin" });
    if (res.ok) {
      const data = await res.json();
      notifications = data.items || [];
    }
    render();
  }

  function render() {
    const st = FMAuth.getState();
    const u = st.user;
    const ent = u.entitlement;
    const tierLabel = ent.is_unlimited ? "管理员 · 无限额度" : ent.is_paid_vip ? "付费 VIP" : ent.is_gift_vip ? "体验 VIP" : "免费会员";
    const pct = ent.free_total > 0 ? Math.min(100, Math.round((ent.free_remaining / ent.free_total) * 100)) : 0;

    const notifHtml = notifications.length
      ? notifications
          .map(
            (n) =>
              `<p>${n.is_read ? "" : '<span class="chip tag" style="margin-right:6px">未读</span>'}<b>${esc(n.title)}</b><br/><span class="small">${esc(n.body)}</span> <span class="mini muted">${esc(n.created_at)}</span>${n.target_url ? ` <a class="link" href="${esc(n.target_url)}">查看详情 →</a>` : ""}</p>`
          )
          .join("")
      : `<p class="muted">团队更新你提出的需求进度或权益变动后，消息会出现在这里。</p>`;

    document.getElementById("accRoot").innerHTML =
      `<div class="spread title wrap"><div><h2>我的账户</h2><p>账户信息、额度权益、站内消息与参与偏好</p></div><button class="btn sec sm" onclick="FMAuth.logout()">退出登录</button></div>` +
      `<div class="columns"><div class="stack">` +
      `<div class="panel"><div class="row"><span class="av">${esc((u.nickname || u.username).slice(0, 1))}</span><div><h3>${esc(u.nickname)} <span class="chip ${ent.is_vip ? "y" : "g"}">${tierLabel}</span></h3><p class="small">用户名：${esc(u.username)} · 注册于 ${esc(u.created_at.slice(0, 10))}</p></div></div>` +
      `<div class="notice top">${u.recovery_saved ? "你已标记保存恢复码，请妥善离线保管。" : "还没有标记保存恢复码，建议重新验证密码生成一份备用。"}</div>` +
      `<div class="row wrap mt"><button class="btn sec sm" onclick="ACC.openRotateRecovery()">更换恢复码</button><button class="btn sec sm" onclick="ACC.openEditNick()">修改昵称</button><a class="btn sec sm" href="/cocreate">我的共创记录</a><a class="btn sec sm" href="/workspace">进入工作台</a></div></div>` +
      `<div class="panel"><div class="spread"><h3>我的站内消息</h3>${notifications.some((n) => !n.is_read) ? `<button class="link" onclick="ACC.markAllRead()">全部标为已读</button>` : ""}</div><div class="ledger mt">${notifHtml}</div></div>` +
      `</div><aside class="stack">` +
      `<div class="panel">${
        ent.is_unlimited
          ? `<div class="spread"><h3>管理员额度</h3><span class="chip b">无限次</span></div><p class="small mt">管理员账号不受免费次数限制，可直接无限制使用全部创作与管理功能。</p>`
          : ent.is_vip
          ? `<div class="spread"><h3>${tierLabel}</h3><span class="chip y">生效中</span></div><p class="small mt">有效期至 ${esc(ent.vip_until)}。剩余免费体验额度（${ent.free_remaining} 次）已保留。</p>`
          : `<div class="spread"><h3>免费体验额度</h3><span class="chip g">一次性发放</span></div><div class="mt"><strong style="font-size:32px">${ent.free_remaining}</strong> / ${ent.free_total} 次可用</div><div class="barline"><i style="width:${pct}%"></i></div><p class="small">仅在真实模型生成成功时扣次；查看样例、历史结果、群码与提建议均不扣次。</p>`
      }</div>` +
      `<div class="panel"><h3>参与偏好</h3><label class="check"><input type="checkbox" ${u.allow_interview_invite ? "checked" : ""} onchange="ACC.toggleInterview(this.checked, this)" /><span>允许团队通过站内消息邀请我试用新功能或参加访谈</span></label><p class="mini muted mt">默认关闭，可随时撤回。与入群及 VIP 意向完全独立。</p></div>` +
      `<div class="panel"><h3>VIP 计划</h3><p class="small mt">${
        ent.is_vip
          ? `当前为${tierLabel}，有效期至 ${esc(ent.vip_until)}。`
          : u.vip_intent
          ? `已登记了解意向（${esc(u.vip_intent_reason || "暂未选择具体原因")}），暂未扣费。`
          : "计划提供更多生成额度、批量导出与团队协作。当前暂未开放线上付费。"
      }</p>${!ent.is_vip ? `<button class="link mt" onclick="ACC.openVipIntent()">${u.vip_intent ? "修改或撤回意向 →" : "了解并登记 VIP 意向 →"}</button>` : ""}</div>` +
      `</aside></div>`;
  }

  function openEditNick() {
    const u = FMAuth.getState().user;
    pop(
      "修改展示昵称",
      `<label class="field" for="newNick">新昵称</label><input id="newNick" type="text" maxlength="24" value="${esc(u.nickname)}" />` +
        `<div class="top"><button class="btn pri fill" onclick="ACC.saveNick()">保存</button></div>`
    );
  }

  async function saveNick() {
    const nick = (document.getElementById("newNick").value || "").trim();
    const res = await fetch("/api/auth/profile", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ nickname: nick }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      document.getElementById("accErr").textContent = data.detail || "保存失败";
      return;
    }
    modal().close();
    await init();
    FMAuth.snack("昵称已更新");
  }

  function openRotateRecovery() {
    pop(
      "更换一次性恢复码",
      `<p class="small">更换后旧恢复码立即作废。请输入当前登录密码完成身份复核：</p>` +
        `<label class="field" for="curPw">当前密码</label><input id="curPw" type="password" autocomplete="current-password" />` +
        `<div class="top"><button class="btn pri fill" onclick="ACC.doRotateRecovery()">验证并生成新恢复码</button></div>`
    );
  }

  async function doRotateRecovery() {
    const pw = document.getElementById("curPw").value || "";
    const res = await fetch("/api/auth/recovery-code/rotate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ current_password: pw }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      document.getElementById("accErr").textContent = data.detail || "验证失败";
      return;
    }
    modal().close();
    FMAuth.showRecoveryModal(FMAuth.getState().user.username, data.recovery_code, false, false);
  }

  async function toggleInterview(allow, checkboxEl) {
    try {
      const res = await fetch("/api/auth/profile", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ allow_interview_invite: allow }),
      });
      if (!res.ok) {
        if (checkboxEl) checkboxEl.checked = !allow;
        const data = await res.json().catch(() => ({}));
        FMAuth.snack(data.detail || "保存失败，请重新登录后重试");
        return;
      }
      await FMAuth.refresh();
      FMAuth.snack(allow ? "已开启站内访谈/内测邀请" : "已撤回站内邀请授权");
    } catch (_) {
      if (checkboxEl) checkboxEl.checked = !allow;
      FMAuth.snack("网络异常，设置未保存");
    }
  }

  function openVipIntent() {
    const u = FMAuth.getState().user;
    const opts = ["暂不选择", "需要更多生成次数", "需要批量导出", "需要团队协作", "想了解具体价格"];
    pop(
      "VIP 计划 · 意向登记",
      `<div class="notice">计划提供更多生成额度、批量导出与多版本管理。当前暂未接入真实支付，登记不会扣款或自动订阅。</div>` +
        `<label class="field" for="vipReason">你希望优先解决什么？（选填）</label><select id="vipReason">${opts.map((o) => `<option ${u.vip_intent_reason === o ? "selected" : ""}>${o}</option>`).join("")}</select>` +
        `<div class="top"><button class="btn pri fill" onclick="ACC.saveVipIntent(true)">${u.vip_intent ? "更新我的意向" : "我想了解 VIP"}</button></div>` +
        (u.vip_intent ? `<div class="center mt"><button class="link" onclick="ACC.saveVipIntent(false)">撤回我的意向</button></div>` : "")
    );
  }

  async function saveVipIntent(intent) {
    const reason = intent ? document.getElementById("vipReason").value : "";
    const res = await fetch("/api/auth/vip-intent", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ intent, reason }),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      const errEl = document.getElementById("accErr");
      if (errEl) errEl.textContent = data.detail || "保存失败，请重试";
      return;
    }
    modal().close();
    await init();
    FMAuth.snack(intent ? "已记录 VIP 意向（不产生费用）" : "已撤回 VIP 意向");
  }

  async function markAllRead() {
    const res = await fetch("/api/auth/notifications/read", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({}),
    });
    if (!res.ok) {
      FMAuth.snack("标记已读失败，请重试");
      return;
    }
    await init();
    FMAuth.snack("已全部标为已读");
  }

  window.ACC = { openEditNick, saveNick, openRotateRecovery, doRotateRecovery, toggleInterview, openVipIntent, saveVipIntent, markAllRead };
  document.addEventListener("DOMContentLoaded", init);
})();
