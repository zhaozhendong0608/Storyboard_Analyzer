/* Shared FrameMind Auth, Recovery Code & Safe Redirect Module */

window.FMAuth = (function () {
  let state = { authenticated: false, user: null, features: {} };
  let pendingNext = "/workspace";

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  }

  function isSafeRelativeUrl(url) {
    if (typeof url !== "string") return false;
    return url.startsWith("/") && !url.startsWith("//") && !url.includes("\\");
  }

  function snack(msg) {
    const el = document.getElementById("snack") || document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(snack._t);
    snack._t = setTimeout(() => {
      el.classList.remove("show");
      if (el.id === "snack") el.textContent = "";
    }, 2600);
  }

  async function refresh() {
    try {
      const res = await fetch("/api/auth/me", { credentials: "same-origin" });
      if (res.ok) state = await res.json();
    } catch (_) {}
    return state;
  }

  function getState() {
    return state;
  }

  function getModal() {
    let d = document.getElementById("fmAuthModal");
    if (!d) {
      d = document.createElement("dialog");
      d.id = "fmAuthModal";
      document.body.appendChild(d);
      d.addEventListener("click", (e) => {
        if (e.target === d) {
          const r = d.getBoundingClientRect();
          if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) d.close();
        }
      });
    }
    return d;
  }

  function openAuth(mode = "register", nextUrl = "/workspace") {
    pendingNext = isSafeRelativeUrl(nextUrl) ? nextUrl : "/workspace";
    const d = getModal();
    const isReg = mode === "register";
    const isRec = mode === "recover";
    const title = isRec ? "用恢复码找回账号" : isReg ? "创建免费账号" : "欢迎回来";
    const sub = isRec
      ? "输入用户名和上次保存的一次性恢复码，重置密码后将签发新恢复码。"
      : isReg
      ? "注册后即可免费体验创作功能。加入共创群完全自愿。"
      : "登录后回到你刚才的操作。";

    d.innerHTML =
      `<div class="dtop spread"><h2>${title}</h2><button class="x" aria-label="关闭" onclick="document.getElementById('fmAuthModal').close()">×</button></div>` +
      `<div class="dbody">` +
      `<div class="tabs mt"><button type="button" class="${isReg ? "on" : ""}" onclick="FMAuth.openAuth('register','${esc(pendingNext)}')">注册</button><button type="button" class="${mode === "login" ? "on" : ""}" onclick="FMAuth.openAuth('login','${esc(pendingNext)}')">登录</button></div>` +
      `<p class="small mt">${sub}</p>` +
      `<form id="fmAuthForm" autocomplete="off">` +
      `<label class="field" for="fmUn">用户名（3~24位字母、数字或下划线）</label><input id="fmUn" name="fm_username_input" type="text" maxlength="24" required autocomplete="off" value="" placeholder="例如：cc_creator" />` +
      (isReg ? `<label class="field" for="fmNick">展示昵称（可选，随时可改）</label><input id="fmNick" name="fm_nickname_input" type="text" maxlength="24" autocomplete="off" value="" placeholder="例如：小陈拍短剧" />` : "") +
      (isRec ? `<label class="field" for="fmRc">一次性恢复码</label><input id="fmRc" name="fm_recovery_input" type="text" required autocomplete="off" value="" placeholder="FM-XXXX-XXXX-XXXX-XXXX" />` : "") +
      `<label class="field" for="fmPw">${isRec ? "新密码（至少 8 位）" : "密码（至少 8 位）"}</label><input id="fmPw" name="fm_password_input" type="password" minlength="8" maxlength="128" required autocomplete="new-password" value="" />` +
      (isReg
        ? `<label class="check"><input type="checkbox" id="fmAgree" /><span>我已阅读并同意 <button type="button" class="link" onclick="FMAuth.toggleTerms()">使用与隐私说明</button></span></label><div id="fmTermsBox"></div>`
        : "") +
      `<p class="error" id="fmAuthErr"></p>` +
      `<button class="btn pri fill top" id="fmAuthSubmit" type="submit">${isRec ? "重置密码并获取新恢复码" : isReg ? "注册并继续" : "登录并继续"}</button>` +
      `</form>` +
      (mode === "login" ? `<div class="center mt"><button type="button" class="link" onclick="FMAuth.openAuth('recover','${esc(pendingNext)}')">忘记密码？使用恢复码找回</button></div>` : "") +
      `<p class="center mini muted mt">取消验证将留在当前公开页面，不会自动扣减额度。</p>` +
      `</div>`;

    if (!d.open) d.showModal();
    setTimeout(() => {
      const uEl = document.getElementById("fmUn");
      const pEl = document.getElementById("fmPw");
      if (uEl) uEl.value = "";
      if (pEl) pEl.value = "";
      uEl?.focus();
    }, 60);

    document.getElementById("fmAuthForm").onsubmit = async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("fmAuthErr");
      const btn = document.getElementById("fmAuthSubmit");
      errEl.textContent = "";
      const username = (document.getElementById("fmUn").value || "").trim();
      const password = document.getElementById("fmPw").value || "";
      if (isReg && !document.getElementById("fmAgree").checked) {
        errEl.textContent = "请先阅读并勾选使用与隐私说明。";
        return;
      }
      btn.disabled = true;
      try {
        let url = "/api/auth/login";
        let body = { username, password };
        if (isReg) {
          url = "/api/auth/register";
          body = {
            username,
            password,
            nickname: (document.getElementById("fmNick")?.value || "").trim(),
            agreed_terms: true,
          };
        } else if (isRec) {
          url = "/api/auth/recover";
          body = {
            username,
            recovery_code: (document.getElementById("fmRc")?.value || "").trim(),
            new_password: password,
          };
        }
        const res = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "same-origin",
          body: JSON.stringify(body),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          errEl.textContent = data.detail || "操作失败，请重试";
          return;
        }
        if (isReg && data.recovery_code) {
          showRecoveryModal(data.user.username, data.recovery_code, true, false);
        } else if (isRec && data.new_recovery_code) {
          showRecoveryModal(username, data.new_recovery_code, false, true);
        } else {
          d.close();
          window.location.href = pendingNext;
        }
      } catch (err) {
        errEl.textContent = "网络异常：" + err.message;
      } finally {
        btn.disabled = false;
      }
    };
  }

  function toggleTerms() {
    const box = document.getElementById("fmTermsBox");
    if (!box) return;
    box.innerHTML = box.innerHTML
      ? ""
      : `<div class="notice mt"><strong>FrameMind 用户服务协议与隐私说明（v2026-01）</strong><br/>1. 仅收集用户名、不可逆加密后的密码散列及你主动提交的创作与共创内容。<br/>2. 你的个人项目、剧本、分镜与私密建议仅作者本人及获授权处理该需求的团队成员可见，绝不向其他用户泄露或自动转发至群聊。<br/>3. 共创群加入、访谈邀请与 VIP 意向均为完全自愿且彼此独立，可随时撤回。</div>`;
  }

  function showRecoveryModal(username, code, isFirst, afterRecover) {
    const d = getModal();
    d.innerHTML =
      `<div class="dtop spread"><h2>${afterRecover ? "密码已重置" : isFirst ? "欢迎加入 FrameMind" : "保存新恢复码"}</h2><button class="x" aria-label="关闭" onclick="FMAuth.finishRecovery(${afterRecover ? "true" : "false"})">×</button></div>` +
      `<div class="dbody">` +
      `<div class="notice memo mt">${afterRecover ? "原恢复码与旧会话已作废。请保存下方新恢复码后重新登录。" : "免费账户已开通，你可以直接创作，无需加入任何群。"}</div>` +
      `<h3 class="top">请保存一次性恢复码（仅展示一次）</h3>` +
      `<p class="small mt">忘记密码时凭用户名与恢复码重设。服务端仅保存校验值，无法代为找回，请勿发到群里。</p>` +
      `<div class="code" id="fmRecCode">${esc(username)}<br/>${esc(code)}</div>` +
      `<div class="row top"><button type="button" class="btn sec grow" onclick="navigator.clipboard?.writeText('${esc(code)}').then(()=>FMAuth.snack('已复制恢复码'))">复制恢复码</button><button type="button" class="btn pri grow" onclick="FMAuth.ackRecovery(${afterRecover ? "true" : "false"})">我已保存，继续</button></div>` +
      (!afterRecover ? `<div class="center mt"><button type="button" class="link" onclick="FMAuth.finishRecovery(false)">稍后再说</button></div>` : "") +
      `</div>`;
    if (!d.open) d.showModal();
  }

  async function ackRecovery(afterRecover) {
    if (!afterRecover) {
      await fetch("/api/auth/recovery-code/ack", { method: "POST", credentials: "same-origin" }).catch(() => {});
    }
    finishRecovery(afterRecover);
  }

  function finishRecovery(afterRecover) {
    const d = getModal();
    if (d.open) d.close();
    if (afterRecover) {
      openAuth("login", pendingNext);
    } else {
      window.location.href = pendingNext;
    }
  }

  async function requireOrNavigate(targetUrl, mode = "register") {
    await refresh();
    if (state.authenticated) {
      window.location.href = targetUrl;
    } else {
      openAuth(mode, targetUrl);
    }
  }

  async function logout() {
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }).catch(() => {});
    state = { authenticated: false, user: null, features: state.features };
    window.location.href = "/";
  }

  function renderHeader(containerId, activeKey) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const u = state.user;
    const logoSvg = `<a class="logo" href="/"><svg viewBox="0 0 38 38"><path d="M5 13V7Q5 4 8 4H15M24 4H30Q33 4 33 7V13M5 25V31Q5 34 8 34H15M24 34H30Q33 34 33 31V25" stroke="#ef582e" stroke-width="3.5" fill="none" stroke-linecap="round"/><path d="M14 11Q14 9 16 10L28 18Q30 19 28 20L16 28Q14 29 14 27Z" fill="#ef582e"/></svg>FrameMind</a>`;
    const unread = u && u.unread_notifications > 0 ? ` · ${u.unread_notifications}` : "";
    const navLinks = [
      ["home", "/", "首页"],
      ["workspace", "/workspace", "工作台"],
      ["cocreate", "/cocreate", "共创空间"],
      ["account", "/account", `我的账户${unread}`],
    ];
    if (u && u.role === "admin") {
      navLinks.push(["ops", "/ops", "运营后台"]);
    }
    const navHtml = `<nav>${navLinks
      .map(([k, href, label]) => {
        if (!u && k !== "home") {
          return `<a href="${href}" class="${activeKey === k ? "active" : ""}" onclick="event.preventDefault();FMAuth.requireOrNavigate('${href}','register')">${label}</a>`;
        }
        return `<a href="${href}" class="${activeKey === k ? "active" : ""}">${label}</a>`;
      })
      .join("")}</nav>`;
    const modeSwitchBtn =
      activeKey === "workspace" && typeof window.switchToSimpleWorkspace === "function"
        ? `<button type="button" class="btn" onclick="switchToSimpleWorkspace()" title="切换到创作者简约工作台" style="padding:5px 12px; font-size:12.5px; border-radius:999px; border:1px solid rgba(237,88,46,0.35); background:rgba(237,88,46,0.06); color:#ed582e; cursor:pointer;">✨ 简约模式</button>`
        : "";
    let rightHtml = `<div class="row" style="gap:10px; align-items:center;">${modeSwitchBtn}<button class="btn" onclick="FMAuth.openAuth('login','/workspace')">登录 / 注册</button></div>`;
    if (u) {
      const tierLabel = u.entitlement?.is_unlimited
        ? "无限额度"
        : u.entitlement?.is_paid_vip
        ? "付费 VIP"
        : u.entitlement?.is_gift_vip
        ? "体验 VIP"
        : `免费 ${u.entitlement?.free_remaining ?? 0} 次`;
      const tierCls = u.entitlement?.is_unlimited ? "b" : u.entitlement?.is_vip ? "y" : "g";
      rightHtml = `<div class="row" style="gap:10px; align-items:center;">${modeSwitchBtn}<a class="row small" href="/account"><span class="av">${esc((u.nickname || u.username).slice(0, 1))}</span><span>${esc(u.nickname)}</span><span class="chip ${tierCls}">${tierLabel}</span></a></div>`;
    }
    el.innerHTML = logoSvg + navHtml + rightHtml;
  }

  return {
    refresh,
    getState,
    openAuth,
    toggleTerms,
    showRecoveryModal,
    ackRecovery,
    finishRecovery,
    requireOrNavigate,
    logout,
    renderHeader,
    snack,
    esc,
  };
})();
