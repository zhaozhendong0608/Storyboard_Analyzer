    let selectedStyle = "explainer_doc";
    let selectedDistillMode = "creator_playbook";
    let selectedFile = null;
    let currentPack = null;
    let currentReport = null;
    let currentDistillTitle = "";
    let currentDistillMarkdown = "";

    // 主题切换（同步更新顶栏图标与悬停提示）
    function applyTheme(theme) {
      document.documentElement.setAttribute("data-theme", theme);
      localStorage.setItem("framemind_theme", theme);
      const btn = document.getElementById("themeToggle");
      if (!btn) return;
      const nextLabel = theme === "dark" ? "切换浅色模式" : "切换深色模式";
      btn.title = nextLabel;
      btn.setAttribute("aria-label", nextLabel);
      btn.innerHTML = theme === "dark"
        ? '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"></path></svg>'
        : '<svg viewBox="0 0 24 24"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path></svg>';
    }
    function toggleTheme() {
      const cur = document.documentElement.getAttribute("data-theme") || "dark";
      applyTheme(cur === "dark" ? "light" : "dark");
    }
    applyTheme(localStorage.getItem("framemind_theme") || "dark");

    function showToast(msg) {
      const t = document.getElementById("toast");
      t.textContent = msg;
      t.classList.add("show");
      setTimeout(() => t.classList.remove("show"), 2200);
    }

    // 通用双主题确认弹窗（替代浏览器原生 window.confirm）
    function showConfirmDialog(message, options = {}) {
      return new Promise((resolve) => {
        const overlay = document.getElementById("appDialogOverlay");
        const titleEl = document.getElementById("appDialogTitle");
        const msgEl = document.getElementById("appDialogMessage");
        const inputWrap = document.getElementById("appDialogInputWrap");
        const okBtn = document.getElementById("appDialogOkBtn");
        const cancelBtn = document.getElementById("appDialogCancelBtn");
        if (!overlay) return resolve(window.confirm(message));

        titleEl.textContent = options.title || "请确认";
        msgEl.textContent = message || "";
        inputWrap.style.display = "none";
        okBtn.textContent = options.okText || "确定";
        cancelBtn.textContent = options.cancelText || "取消";
        okBtn.style.background = options.danger ? "var(--danger)" : "var(--accent)";
        okBtn.style.color = options.danger ? "#ffffff" : "var(--accent-ink)";

        overlay.style.display = "flex";
        const cleanup = (result) => {
          overlay.style.display = "none";
          okBtn.onclick = null;
          cancelBtn.onclick = null;
          overlay.onclick = null;
          document.removeEventListener("keydown", onKey);
          resolve(result);
        };
        const onKey = (e) => {
          if (e.key === "Escape") cleanup(false);
        };
        okBtn.onclick = () => cleanup(true);
        cancelBtn.onclick = () => cleanup(false);
        overlay.onclick = () => cleanup(false);
        document.addEventListener("keydown", onKey);
        okBtn.focus();
      });
    }

    // 通用双主题输入弹窗（替代浏览器原生 window.prompt）
    function showPromptDialog(message, defaultValue = "", options = {}) {
      return new Promise((resolve) => {
        const overlay = document.getElementById("appDialogOverlay");
        const titleEl = document.getElementById("appDialogTitle");
        const msgEl = document.getElementById("appDialogMessage");
        const inputWrap = document.getElementById("appDialogInputWrap");
        const inputEl = document.getElementById("appDialogInput");
        const okBtn = document.getElementById("appDialogOkBtn");
        const cancelBtn = document.getElementById("appDialogCancelBtn");
        if (!overlay) return resolve(window.prompt(message, defaultValue));

        titleEl.textContent = options.title || "请输入";
        msgEl.textContent = message || "";
        inputWrap.style.display = "block";
        inputEl.value = defaultValue || "";
        inputEl.placeholder = options.placeholder || "可留空直接确认…";
        okBtn.textContent = options.okText || "确定";
        cancelBtn.textContent = options.cancelText || "取消";
        okBtn.style.background = "var(--accent)";
        okBtn.style.color = "var(--accent-ink)";

        overlay.style.display = "flex";
        const cleanup = (result) => {
          overlay.style.display = "none";
          okBtn.onclick = null;
          cancelBtn.onclick = null;
          overlay.onclick = null;
          inputEl.onkeydown = null;
          document.removeEventListener("keydown", onKey);
          resolve(result);
        };
        const onKey = (e) => {
          if (e.key === "Escape") cleanup(null);
        };
        inputEl.onkeydown = (e) => {
          if (e.key === "Enter") cleanup(inputEl.value);
        };
        okBtn.onclick = () => cleanup(inputEl.value);
        cancelBtn.onclick = () => cleanup(null);
        overlay.onclick = () => cleanup(null);
        document.addEventListener("keydown", onKey);
        setTimeout(() => { inputEl.focus(); inputEl.select(); }, 10);
      });
    }

    let lastActiveStep = 1;

    // 切换左侧悬浮工作台导航栏的展开 / 收起状态，并持久化到本地存储
    function toggleWorkspaceDock() {
      const collapsed = document.body.classList.toggle("ws-dock-collapsed");
      try {
        localStorage.setItem("fm_ws_dock_collapsed", collapsed ? "1" : "0");
      } catch (_) {}
    }

    // 启动时恢复左侧悬浮导航栏的折叠偏好
    (function initWorkspaceDockState() {
      try {
        if (localStorage.getItem("fm_ws_dock_collapsed") === "1") {
          document.body.classList.add("ws-dock-collapsed");
        }
      } catch (_) {}
    })();

    // 切换主工作台步骤，并同步更新 URL Hash 以便刷新保持当前页面
    function switchStep(step, options = {}) {
      const stepNum = Number(step);
      const targetView = document.getElementById(`view-${stepNum}`);
      const targetBtn = document.querySelector(`.step-btn[data-step="${stepNum}"]`);
      if (!targetView || !targetBtn) return;

      lastActiveStep = stepNum;
      document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
      document.querySelectorAll(".step-btn").forEach(b => b.classList.remove("active"));
      targetView.classList.add("active");
      targetBtn.classList.add("active");
      // 进入「代码视频工坊」时启用宽屏自适应工作台布局，退出时恢复默认居中容器
      document.body.classList.toggle("cv-studio-active", stepNum === 7);

      if (options.updateHash !== false) {
        const nextHash = `#step-${stepNum}`;
        if (window.location.hash !== nextHash) {
          history.replaceState(null, "", nextHash);
        }
      }

      if (stepNum === 4) { loadDistillReportList(); loadDistillHistory(); }
      if (stepNum === 5) initScriptStudioView();
      if (stepNum === 6 && typeof initDramaStudioView === "function") initDramaStudioView();
      if (stepNum === 7 && typeof cvInit === "function") cvInit();
      if (!options.skipScroll) {
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    }

    // 从 URL Hash 恢复当前工作台步骤或系统设置页（支持 #step-6?subtab=...&view=... 深链）
    function restoreStepFromHash() {
      const hash = window.location.hash;
      if (hash === "#settings" || hash === "#settings-storage") {
        openSettingsModal(hash === "#settings-storage" ? "storage" : "llm", { updateHash: false, skipScroll: true });
        return;
      }
      const [baseHash, queryStr] = hash.split("?");
      const m = baseHash.match(/^#step-([1-7])$/);
      if (m) {
        const stepNum = Number(m[1]);
        const params = new URLSearchParams(queryStr || "");
        if (stepNum === 6) {
          const subtab = params.get("subtab");
          const view = params.get("view");
          if (subtab && typeof switchDramaSubTab === "function") {
            currentDramaSubTab = subtab;
          }
          if (view === "actor" && typeof switchDramaResultView === "function") {
            currentDramaViewMode = "actor";
          }
        }
        switchStep(stepNum, { updateHash: false, skipScroll: true });
        if (stepNum === 6 && params.get("view") === "actor") {
          setTimeout(() => {
            if (typeof switchDramaResultView === "function") {
              switchDramaResultView("actor");
            }
            if (!currentDramaEpisode) {
              showToast("请先在左侧选择已有剧集，或前往「1. 剧本与生成」创建剧本生成演员台本");
            }
          }, 350);
        }
      }
    }

    function formatMs(ms) {
      const s = Math.max(0, ms) / 1000;
      const m = Math.floor(s / 60);
      const rem = (s - m * 60).toFixed(1).padStart(4, "0");
      return `${String(m).padStart(2, "0")}:${rem}`;
    }

    // Style selection
    document.querySelectorAll(".style-option").forEach(btn => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".style-option").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        selectedStyle = btn.dataset.style;
      });
    });

    // 拖拽上传与本地文件/链接互斥防呆
    const dropzone = document.getElementById("dropzone");
    const fileInput = document.getElementById("fileInput");
    const sourceInput = document.getElementById("sourceInput");

    /** 格式化本地文件大小为易读文本 */
    function formatFileSize(bytes) {
      if (!Number.isFinite(bytes) || bytes < 0) return "";
      if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
      if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
      return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
    }

    /** 设置已选本地视频文件，并自动清空链接输入避免静默互斥 */
    function setSelectedFile(file) {
      selectedFile = file;
      const titleEl = document.getElementById("dropzoneTitle");
      const hintEl = document.getElementById("dropzoneHint");
      const metaEl = document.getElementById("dropzoneFileMeta");
      const sizeEl = document.getElementById("dropzoneFileSize");
      if (titleEl) titleEl.textContent = `已选择：${file.name}`;
      if (hintEl) hintEl.style.display = "none";
      if (sizeEl) sizeEl.textContent = `大小：${formatFileSize(file.size)}`;
      if (metaEl) metaEl.classList.add("visible");
      dropzone.classList.add("has-file");
      if (sourceInput && sourceInput.value.trim()) {
        sourceInput.value = "";
      }
    }

    /** 清除已选本地视频文件 */
    function clearSelectedFile(e) {
      if (e) e.stopPropagation();
      selectedFile = null;
      if (fileInput) fileInput.value = "";
      const titleEl = document.getElementById("dropzoneTitle");
      const hintEl = document.getElementById("dropzoneHint");
      const metaEl = document.getElementById("dropzoneFileMeta");
      if (titleEl) titleEl.textContent = "点击或拖拽本地视频到此处";
      if (hintEl) hintEl.style.display = "";
      if (metaEl) metaEl.classList.remove("visible");
      dropzone.classList.remove("has-file");
    }

    dropzone.addEventListener("dragover", e => { e.preventDefault(); dropzone.classList.add("dragover"); });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", e => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      if (e.dataTransfer.files.length) {
        setSelectedFile(e.dataTransfer.files[0]);
      }
    });
    dropzone.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fileInput.click();
      }
    });
    fileInput.addEventListener("change", () => {
      if (fileInput.files.length) {
        setSelectedFile(fileInput.files[0]);
      }
    });

    if (sourceInput) {
      // 输入或粘贴链接时自动移除已选本地文件，保持单一明确来源
      sourceInput.addEventListener("input", () => {
        if (sourceInput.value.trim() && selectedFile) {
          clearSelectedFile();
        }
      });
      // 按 Enter 键直接开始预处理
      sourceInput.addEventListener("keydown", e => {
        if (e.key === "Enter" && !e.isComposing) {
          e.preventDefault();
          const btn = document.getElementById("startPackBtn");
          if (btn && !btn.disabled) startPack();
        }
      });
    }

    /** 实时更新高级选项折叠栏摘要文案 */
    function updateAdvancedSummary() {
      const summaryEl = document.getElementById("advancedSummaryText");
      if (!summaryEl) return;
      const creator = (document.getElementById("packCreatorInput")?.value || "").trim();
      const tags = (document.getElementById("packTagsInput")?.value || "").trim();
      const sensitivity = document.getElementById("sceneSensitivity")?.value || "standard";
      const skipWhisper = Boolean(document.getElementById("skipWhisper")?.checked);

      const parts = [];
      const sensMap = { loose: "宽松切镜", fine: "精细切镜" };
      if (sensMap[sensitivity]) parts.push(sensMap[sensitivity]);
      if (creator) parts.push(`博主：${creator}`);
      if (tags) parts.push("已填标签");
      if (skipWhisper) parts.push("跳过语音转写");

      summaryEl.textContent = parts.length
        ? `归档标签与高级选项（${parts.join(" · ")}）`
        : "归档标签与高级选项（可选 · 默认标准切镜）";
    }

    ["packCreatorInput", "packTagsInput", "sceneSensitivity", "skipWhisper"].forEach(id => {
      const el = document.getElementById(id);
      if (!el) return;
      el.addEventListener("input", updateAdvancedSummary);
      el.addEventListener("change", updateAdvancedSummary);
    });

    async function startPack() {
      const sourceText = document.getElementById("sourceInput").value.trim();
      const skipWhisper = document.getElementById("skipWhisper").checked;
      const sceneSensitivity = document.getElementById("sceneSensitivity").value;
      if (!selectedFile && !sourceText) {
        showToast("请先拖入视频文件或输入链接/路径");
        return;
      }

      const btn = document.getElementById("startPackBtn");
      const box = document.getElementById("progressBox");
      const msg = document.getElementById("progressMessage");
      const fill = document.getElementById("progressFill");
      btn.disabled = true;
      box.classList.add("visible");
      msg.textContent = "正在提交预处理任务...";
      fill.style.width = "10%";
      fill.classList.add("running");

      try {
        const packCreator = (document.getElementById("packCreatorInput")?.value || "").trim();
        const packTagsRaw = (document.getElementById("packTagsInput")?.value || "").trim();
        const packTagsList = packTagsRaw ? packTagsRaw.replace(/，/g, ",").split(",").map(s => s.trim().replace(/^#/, "")).filter(Boolean) : [];
        const cookiesFromBrowser = (document.getElementById("cookiesBrowser")?.value || "").trim() || null;
        let res;
        if (selectedFile && !sourceText) {
          const fd = new FormData();
          fd.append("file", selectedFile);
          fd.append("style_focus", selectedStyle);
          fd.append("skip_whisper", String(skipWhisper));
          fd.append("scene_sensitivity", sceneSensitivity);
          fd.append("creator", packCreator);
          fd.append("tags", packTagsRaw);
          res = await fetch("/api/pack/upload", { method: "POST", body: fd });
        } else {
          res = await fetch("/api/pack/source", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              source: sourceText,
              style_focus: selectedStyle,
              skip_whisper: skipWhisper,
              scene_sensitivity: sceneSensitivity,
              cookies_from_browser: cookiesFromBrowser,
              creator: packCreator,
              tags: packTagsList,
            }),
          });
        }
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "提交失败");
        pollTask(data.task_id);
      } catch (err) {
        btn.disabled = false;
        fill.classList.remove("running");
        msg.textContent = `出错：${err.message}`;
      }
    }

    let activeTaskId = "";
    let activeTaskPoll = null;

    function pollTask(taskId) {
      if (activeTaskPoll) {
        clearInterval(activeTaskPoll);
        activeTaskPoll = null;
      }
      activeTaskId = taskId;
      const btn = document.getElementById("startPackBtn");
      const box = document.getElementById("progressBox");
      const msg = document.getElementById("progressMessage");
      const fill = document.getElementById("progressFill");
      const cancelBtn = document.getElementById("cancelTaskBtn");
      const retryBtn = document.getElementById("retryTaskBtn");
      btn.disabled = true;
      box.classList.add("visible");
      fill.classList.add("running");
      if (cancelBtn) cancelBtn.style.display = "inline-flex";
      if (retryBtn) retryBtn.style.display = "none";

      activeTaskPoll = setInterval(async () => {
        try {
          const r = await fetch(`/api/tasks/${encodeURIComponent(taskId)}`);
          if (!r.ok) return;
          const t = await r.json();
          msg.textContent = t.message || "处理中...";
          fill.style.width = `${Math.min(100, Math.max(10, (t.step || 1) * 25))}%`;
          if (t.status === "done") {
            clearInterval(activeTaskPoll);
            activeTaskPoll = null;
            btn.disabled = false;
            fill.classList.remove("running");
            if (cancelBtn) cancelBtn.style.display = "none";
            if (retryBtn) retryBtn.style.display = "none";
            showToast("预处理完成");
            await loadPack(t.pack_name);
            switchStep(2);
          } else if (t.status === "error" || t.status === "cancelled" || t.status === "interrupted") {
            clearInterval(activeTaskPoll);
            activeTaskPoll = null;
            btn.disabled = false;
            fill.classList.remove("running");
            if (cancelBtn) cancelBtn.style.display = "none";
            if (retryBtn) retryBtn.style.display = "inline-flex";
            const prefix = t.status === "cancelled" ? "已取消" : (t.status === "interrupted" ? "已中断" : "处理失败");
            msg.textContent = `${prefix}：${t.message || ""}`;
          }
        } catch (err) {
          console.error("pollTask error:", err);
        }
      }, 1200);
    }

    async function cancelCurrentTask() {
      if (!activeTaskId) return;
      const cancelBtn = document.getElementById("cancelTaskBtn");
      if (cancelBtn) cancelBtn.disabled = true;
      try {
        const res = await fetch(`/api/tasks/${encodeURIComponent(activeTaskId)}/cancel`, { method: "POST" });
        if (res.ok) {
          showToast("已发送取消请求");
        }
      } finally {
        if (cancelBtn) cancelBtn.disabled = false;
      }
    }

    async function retryPackTask(taskId) {
      if (!taskId) return;
      try {
        const res = await fetch(`/api/tasks/${encodeURIComponent(taskId)}/retry`, { method: "POST" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "重试失败");
        closeDrawer();
        switchStep(1);
        document.getElementById("progressMessage").textContent = "正在重试预处理任务...";
        document.getElementById("progressFill").style.width = "10%";
        pollTask(data.task_id);
        showToast("已重新启动预处理任务");
      } catch (err) {
        showToast(err.message);
      }
    }

    let lightboxImages = [];
    let lightboxIndex = 0;

    /** 打开 Lightbox 大图预览并定位到指定索引 */
    function openLightbox(index) {
      if (!lightboxImages.length) return;
      lightboxIndex = (index + lightboxImages.length) % lightboxImages.length;
      const lb = document.getElementById("lightbox");
      const img = document.getElementById("lightboxImg");
      const counter = document.getElementById("lightboxCounter");
      const prevBtn = document.getElementById("lightboxPrev");
      const nextBtn = document.getElementById("lightboxNext");
      if (img) img.src = lightboxImages[lightboxIndex];
      if (counter) {
        counter.textContent = `Grid ${String(lightboxIndex + 1).padStart(2, "0")} / ${String(lightboxImages.length).padStart(2, "0")}（← → 切换 · Esc 关闭）`;
      }
      const showNav = lightboxImages.length > 1;
      if (prevBtn) prevBtn.style.display = showNav ? "inline-flex" : "none";
      if (nextBtn) nextBtn.style.display = showNav ? "inline-flex" : "none";
      if (lb) lb.classList.add("open");
    }

    /** 切换上一张/下一张拼图 */
    function stepLightbox(delta) {
      if (!lightboxImages.length) return;
      openLightbox(lightboxIndex + delta);
    }

    /** 关闭 Lightbox 大图预览 */
    function closeLightbox() {
      const lb = document.getElementById("lightbox");
      if (lb) lb.classList.remove("open");
    }

    document.addEventListener("keydown", e => {
      const lb = document.getElementById("lightbox");
      if (!lb || !lb.classList.contains("open")) return;
      if (e.key === "Escape") {
        closeLightbox();
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        stepLightbox(-1);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        stepLightbox(1);
      }
    });

    /** 标记复制按钮为已打卡状态 */
    function markButtonCopied(btn) {
      if (!btn) return;
      if (!btn.dataset.origText) btn.dataset.origText = btn.textContent;
      btn.classList.add("copied");
      btn.textContent = `✓ ${btn.dataset.origText}`;
    }

    /** 重置 Step 2 所有复制按钮的打卡状态 */
    function resetPackCopyStates() {
      document.querySelectorAll("#view-2 .ghost-btn.copied").forEach(btn => {
        btn.classList.remove("copied");
        if (btn.dataset.origText) btn.textContent = btn.dataset.origText;
      });
    }

    /** 复制素材包 Prompt 并保留已打卡标记 */
    function copyPackPrompt(field, btn, toastMsg) {
      const text = currentPack?.[field];
      if (!text) {
        showToast("当前素材包暂无可复制的提示词");
        return;
      }
      copyText(text, toastMsg);
      markButtonCopied(btn);
    }

    async function loadPack(packName) {
      const res = await fetch(`/api/packs/detail?pack=${encodeURIComponent(packName)}`);
      if (!res.ok) return;
      currentPack = await res.json();
      resetPackCopyStates();

      // 隐藏空态引导并启用右侧操作按钮
      const emptyEl = document.getElementById("packEmptyState");
      if (emptyEl) emptyEl.style.display = "none";
      document.querySelectorAll("#view-2 [data-require-pack='1']").forEach(btn => {
        btn.disabled = false;
      });

      document.getElementById("packTitle").textContent = currentPack.title;
      const creatorLabel = currentPack.creator ? `@${currentPack.creator} · ` : "";
      const subtitleEl = document.getElementById("packSubtitle");
      subtitleEl.innerHTML = "";
      const infoSpan = document.createElement("span");
      infoSpan.textContent = `${creatorLabel}${currentPack.grids.length} 张 3x3 故事板拼图`;
      subtitleEl.appendChild(infoSpan);
      if (currentPack.local_path) {
        const pathBtn = document.createElement("button");
        pathBtn.type = "button";
        pathBtn.className = "pack-path-pill mono";
        pathBtn.title = `点击复制路径：${currentPack.local_path}`;
        pathBtn.innerHTML = `<span>${escHtml(currentPack.local_path)}</span>`;
        pathBtn.onclick = () => copyText(currentPack.local_path, "已复制素材包本地路径");
        subtitleEl.appendChild(pathBtn);
      }

      lightboxImages = Array.isArray(currentPack.grids) ? [...currentPack.grids] : [];
      const gallery = document.getElementById("galleryGrid");
      gallery.innerHTML = "";
      const totalGrids = currentPack.grids.length;
      currentPack.grids.forEach((url, idx) => {
        const div = document.createElement("div");
        div.className = "grid-frame";
        div.innerHTML = `<img src="${url}" alt="Grid ${idx + 1}" loading="lazy" /><div class="grid-caption mono"><span>Grid ${String(idx + 1).padStart(2, "0")} / ${String(totalGrids).padStart(2, "0")}</span><span>点击放大</span></div>`;
        div.onclick = () => openLightbox(idx);
        gallery.appendChild(div);
      });

      const audio = document.getElementById("packAudio");
      const noAudio = document.getElementById("noAudioHint");
      if (currentPack.audio_url) {
        audio.src = currentPack.audio_url;
        audio.style.display = "block";
        noAudio.style.display = "none";
      } else {
        audio.style.display = "none";
        noAudio.style.display = "block";
      }

      document.getElementById("jsonInput").value = currentPack.raw_result || "";

      const partsBox = document.getElementById("packPartsBox");
      const partsActions = document.getElementById("packPartsActions");
      const partsTitle = document.getElementById("packPartsTitle");
      if (Array.isArray(currentPack.parts) && currentPack.parts.length > 1) {
        partsBox.style.display = "block";
        partsTitle.textContent = `自动分段拆解（共 ${currentPack.parts.length} 段）`;
        partsActions.innerHTML = "";
        currentPack.parts.forEach((part) => {
          const btn = document.createElement("button");
          btn.className = "ghost-btn";
          const startStr = String(part.shot_start).padStart(3, "0");
          const endStr = String(part.shot_end).padStart(3, "0");
          btn.textContent = `复制 Part ${part.part_index} (#${startStr}-#${endStr} · ${part.grid_count}图)`;
          btn.onclick = () => {
            copyText(part.user_prompt, `已复制 Part ${part.part_index} User Prompt`);
            markButtonCopied(btn);
          };
          partsActions.appendChild(btn);
        });
      } else {
        partsBox.style.display = "none";
        partsActions.innerHTML = "";
      }
    }

    async function copyText(text, successMsg) {
      if (!text) { showToast("暂无可复制内容"); return; }
      await navigator.clipboard.writeText(text);
      showToast(successMsg);
    }

    async function openPackFolder() {
      if (!currentPack) return;
      await fetch("/api/packs/open-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pack_name: currentPack.name }),
      });
      showToast("已在访达中打开素材文件夹");
    }

    let isAnalyzingPackQwen = false;
    async function analyzePackByQwen() {
      if (!currentPack) {
        showToast("请先完成素材打包或选择一个历史素材包");
        return;
      }
      if (isAnalyzingPackQwen) return;
      isAnalyzingPackQwen = true;
      const btn = document.getElementById("btnAnalyzePackQwen");
      const statusBox = document.getElementById("packQwenStatus");
      const origText = btn ? btn.textContent : "";
      if (btn) {
        btn.disabled = true;
        btn.textContent = "⏳ 百炼大模型流式分析中...";
      }
      if (statusBox) {
        statusBox.style.display = "block";
        statusBox.textContent = "正在连接百炼大模型，打包上传提示词、拼图与音频...";
      }

      try {
        const res = await fetch("/api/packs/analyze-qwen/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pack_name: currentPack.name }),
        });
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || `百炼分析请求失败（HTTP ${res.status}）`);
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buf = "";
        let finalRawText = "";
        let usedModel = "";
        let usageInfo = null;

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
            if (evt === "status") {
              if (statusBox) statusBox.textContent = obj.message || "处理中...";
            } else if (evt === "delta") {
              if (statusBox) statusBox.textContent = `⚡ 百炼大模型正在流式输出分镜 JSON（已接收 ${obj.chars || 0} 字）...`;
            } else if (evt === "error") {
              throw new Error(obj.detail || "百炼大模型分析失败");
            } else if (evt === "done") {
              finalRawText = obj.raw_text || "";
              usedModel = obj.model || "";
              usageInfo = obj.usage || null;
            }
          }
        }

        if (!finalRawText) {
          throw new Error("未收到有效分镜 JSON 输出");
        }
        const jsonInput = document.getElementById("jsonInput");
        if (jsonInput) jsonInput.value = finalRawText;
        let costSummary = "";
        if (usageInfo && usageInfo.total_tokens > 0) {
          costSummary = `｜输入 ${usageInfo.prompt_tokens.toLocaleString()} · 输出 ${usageInfo.completion_tokens.toLocaleString()} · 共 ${usageInfo.total_tokens.toLocaleString()} tokens · 约 ¥${Number(usageInfo.estimated_cost_cny || 0).toFixed(4)}（${usageInfo.elapsed_sec || 0}s）`;
        } else if (usageInfo && usageInfo.elapsed_sec) {
          costSummary = `（耗时 ${usageInfo.elapsed_sec}s）`;
        }
        if (statusBox) {
          statusBox.textContent = `✅ 已完成百炼分析（${usedModel}）${costSummary}`;
        }
        showToast(`百炼分析完成${costSummary}`);
        switchStep(3);
        await renderReport();
      } catch (err) {
        const msg = (err && err.message) || "百炼大模型分析失败";
        if (statusBox) {
          statusBox.style.display = "block";
          statusBox.textContent = `❌ ${msg}`;
        }
        showToast(msg);
      } finally {
        isAnalyzingPackQwen = false;
        if (btn) {
          btn.disabled = !currentPack;
          btn.textContent = origText || "⑤ 一键调用百炼大模型分析（图文+音频）";
        }
      }
    }

    let currentReportFilename = "";
    let currentReportPackName = "";

    async function renderReport() {
      const rawText = document.getElementById("jsonInput").value;
      const outputDir = document.getElementById("outputDirInput").value.trim() || null;
      const status = document.getElementById("renderStatus");
      status.textContent = "正在校验并导出...";
      try {
        const res = await fetch("/api/render", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            raw_text: rawText,
            output_dir: outputDir,
            pack_name: currentPack ? currentPack.name : null,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "校验失败");
        currentReportFilename = data.filename || "";
        currentReportPackName = data.pack_name || "";
        const rawNote = data.raw_result_path ? ` · 已同步备份 ${data.raw_result_path}` : "";
        status.textContent = `已导出 Markdown：${data.md_path}${rawNote}`;
        displayReport(data.report, data.coverage_pct, data.needs_continuation, data.continuation_prompt);
        refreshCreatorSuggestions();
        showToast("分镜报告已生成");
      } catch (err) {
        status.textContent = err.message;
      }
    }

    let currentContinuationPrompt = "";

    async function mergeContinuation() {
      if (!currentReport) return;
      const contText = document.getElementById("continuationInput").value;
      if (!contText.trim()) {
        showToast("请先粘贴 AI Studio 续写返回的 JSON");
        return;
      }
      const btn = document.getElementById("mergeBtn");
      const mergeStatus = document.getElementById("mergeStatus");
      const outputDir = document.getElementById("outputDirInput").value.trim() || null;
      btn.disabled = true;
      mergeStatus.textContent = "正在合并并重新导出...";
      try {
        const res = await fetch("/api/render/merge", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            base_report: currentReport,
            continuation_text: contText,
            output_dir: outputDir,
            pack_name: currentPack ? currentPack.name : null,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "合并失败");
        currentReportFilename = data.filename || currentReportFilename;
        currentReportPackName = data.pack_name || currentReportPackName;
        document.getElementById("continuationInput").value = "";
        document.getElementById("renderStatus").textContent = `已合并并重新导出：${data.md_path}`;
        mergeStatus.textContent = `合并成功，当前共 ${data.report.metadata.total_shots} 个镜头（覆盖率 ${data.coverage_pct}%）`;
        displayReport(data.report, data.coverage_pct, data.needs_continuation, data.continuation_prompt);
        showToast(`续写合并成功（覆盖率 ${data.coverage_pct}%）`);
      } catch (err) {
        mergeStatus.textContent = err.message;
        showToast(`合并失败：${err.message}`);
      } finally {
        btn.disabled = false;
      }
    }

    async function saveReportMeta() {
      if (!currentReport || !currentReportFilename) {
        showToast("请先生成或加载一份本地分镜报告");
        return;
      }
      const btn = document.getElementById("saveMetaBtn");
      const creator = document.getElementById("repCreatorInput").value.trim();
      const rawTags = document.getElementById("repTagsInput").value.trim();
      const tags = rawTags ? rawTags.replace(/，/g, ",").split(",").map(s => s.trim().replace(/^#/, "")).filter(Boolean) : [];
      btn.disabled = true;
      try {
        const res = await fetch("/api/reports/meta", {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            filename: currentReportFilename,
            creator,
            tags,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "保存失败");
        currentReportFilename = data.filename || currentReportFilename;
        currentReportPackName = data.pack_name || currentReportPackName;
        currentReport = data.report;
        document.getElementById("jsonInput").value = JSON.stringify(data.report, null, 2);
        document.getElementById("renderStatus").textContent = `已归档至：${data.md_path}`;
        displayReport(data.report, data.coverage_pct, data.needs_continuation, data.continuation_prompt);
        refreshCreatorSuggestions();
        showToast(data.moved ? `已归档至「${creator || "未分类"}」目录` : "博主与标签已保存");
      } catch (err) {
        showToast(`保存失败：${err.message}`);
      } finally {
        btn.disabled = false;
      }
    }

    /** 折叠或展开 Step 3 的 JSON 粘贴面板 */
    function toggleJsonPanel(collapsed) {
      const panel = document.getElementById("renderInputPanel");
      if (!panel) return;
      panel.classList.toggle("collapsed", Boolean(collapsed));
      if (!collapsed) {
        const ta = document.getElementById("jsonInput");
        if (ta) ta.focus();
      }
    }

    /** 一键清空 JSON 输入框并聚焦 */
    function clearJsonInput() {
      const ta = document.getElementById("jsonInput");
      if (!ta) return;
      ta.value = "";
      ta.focus();
      const status = document.getElementById("renderStatus");
      if (status) status.textContent = "";
    }

    // 支持在 JSON 输入框内按 Cmd/Ctrl + Enter 快捷校验生成报告
    const jsonInputEl = document.getElementById("jsonInput");
    if (jsonInputEl) {
      jsonInputEl.addEventListener("keydown", e => {
        if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
          e.preventDefault();
          const btn = document.getElementById("renderBtn");
          if (btn && !btn.disabled) renderReport();
        }
      });
    }

    function displayReport(rep, coveragePct, needsContinuation = false, continuationPrompt = "") {
      currentReport = rep;
      currentContinuationPrompt = continuationPrompt || "";
      document.getElementById("reportContainer").style.display = "block";
      // 报告渲染成功后自动折叠顶部 JSON 输入区，聚焦报告阅读
      toggleJsonPanel(true);
      const searchEl = document.getElementById("shotSearchInput");
      if (searchEl) searchEl.value = "";
      const contBox = document.getElementById("continuationBox");
      if (needsContinuation && currentContinuationPrompt) {
        document.getElementById("continuationTitle").textContent =
          `⚠️ 检测到输出被截断（当前覆盖率 ${coveragePct}%，已拆解 ${rep.metadata.total_shots} 镜）`;
        contBox.style.display = "block";
      } else {
        contBox.style.display = "none";
      }
      document.getElementById("repTitle").textContent = rep.metadata.title;
      document.getElementById("repCoverage").textContent = `时序覆盖率 ${coveragePct}%`;
      document.getElementById("repTone").textContent = rep.metadata.audiovisual_tone;
      const repCreatorInput = document.getElementById("repCreatorInput");
      const repTagsInput = document.getElementById("repTagsInput");
      if (repCreatorInput) repCreatorInput.value = rep.metadata.creator || "";
      if (repTagsInput) repTagsInput.value = Array.isArray(rep.metadata.tags) ? rep.metadata.tags.join(", ") : "";

      document.getElementById("mDuration").textContent = formatMs(rep.metadata.duration_ms);
      document.getElementById("mShots").textContent = `${rep.metadata.total_shots}`;
      document.getElementById("mAvg").textContent = `${(rep.metadata.avg_shot_duration_ms / 1000).toFixed(1)}s`;
      document.getElementById("mHook").textContent = `${(rep.pacing_metrics.hook_avg_shot_ms / 1000).toFixed(1)}s`;

      renderVisualizations(rep);

      const actsEl = document.getElementById("repActs");
      actsEl.innerHTML = rep.narrative_structure.map(a => `
        <div class="act-item">
          <div class="act-title">${a.act_name}</div>
          <div class="act-time mono">${formatMs(a.start_ms)} – ${formatMs(a.end_ms)}</div>
          <div style="font-size:13px; color:var(--ink-muted);">${a.summary}</div>
        </div>
      `).join("");

      filterShots();

      const rulesEl = document.getElementById("repRules");
      rulesEl.innerHTML = rep.reusable_rules.map((r, i) => `
        <div class="rule-item">
          <div style="font-weight:500; margin-bottom:4px;">${i + 1}. ${r.rule_name}</div>
          <div style="font-size:13px; color:var(--ink-muted); margin-bottom:4px;">触发条件：${r.trigger_condition}</div>
          <div style="font-size:13px;">${r.action_description}</div>
        </div>
      `).join("");
    }

    const SHOT_SIZE_LABELS = {
      ECU: "大特写 (ECU)",
      CU: "特写 (CU)",
      MCU: "中近景 (MCU)",
      MS: "中景 (MS)",
      MLS: "中全景 (MLS)",
      LS: "全景 (LS)",
      ELS: "远景 (ELS)",
      GFX: "图形动效 (GFX)",
      UNKNOWN: "未知 (UNKNOWN)",
    };

    const pacingState = {
      shots: [],
      durations: [],
      avgDur: 0,
      minDur: 0,
      maxDur: 1,
      startIdx: 0,
      endIdx: 0,
      yAutoFit: true,
      hoverIdx: -1,
    };

    function renderVisualizations(rep) {
      const vizGrid = document.getElementById("vizGrid");
      const distEl = document.getElementById("vizShotDist");
      const shots = Array.isArray(rep?.shots) ? rep.shots : [];
      if (!shots.length) {
        vizGrid.style.display = "none";
        pacingState.shots = [];
        return;
      }
      vizGrid.style.display = "grid";

      // 1. Shot size distribution
      const counts = {};
      shots.forEach(s => {
        const key = s.shot_size || "UNKNOWN";
        counts[key] = (counts[key] || 0) + 1;
      });
      const sortedSizes = Object.entries(counts).sort((a, b) => b[1] - a[1]);
      distEl.innerHTML = sortedSizes.map(([size, count]) => {
        const pct = ((count / shots.length) * 100).toFixed(1);
        const label = SHOT_SIZE_LABELS[size] || size;
        return `
          <div class="shot-dist-row" title="点击筛选 ${label}" onclick="applyShotSizeFilter('${size}')">
            <span class="shot-dist-label">${label}</span>
            <div class="shot-dist-track"><div class="shot-dist-fill" style="width:${pct}%"></div></div>
            <span class="shot-dist-val mono">${pct}% (${count})</span>
          </div>
        `;
      }).join("");

      // 2. Initialize pacing chart state
      const durations = shots.map(s => Math.max(0.1, (s.end_ms - s.start_ms) / 1000));
      pacingState.shots = shots;
      pacingState.durations = durations;
      pacingState.maxDur = Math.max(...durations, 1);
      pacingState.minDur = Math.min(...durations);
      pacingState.avgDur = (rep.metadata?.avg_shot_duration_ms || 0) / 1000 || (durations.reduce((a, b) => a + b, 0) / durations.length);
      pacingState.startIdx = 0;
      pacingState.endIdx = Math.max(0, shots.length - 1);
      pacingState.hoverIdx = -1;

      renderAllPacingCharts();
    }

    function _renderPacingInto(container, isModal) {
      if (!container) return;
      const { shots, durations, avgDur, maxDur, startIdx, endIdx, yAutoFit, hoverIdx } = pacingState;
      if (!shots.length) {
        container.innerHTML = "";
        return;
      }
      const n = shots.length;
      const span = Math.max(0.0001, endIdx - startIdx);
      const isZoomed = n > 1 && span < (n - 1) - 0.01;
      container.classList.toggle("is-zoomed", isZoomed);

      const rect = container.getBoundingClientRect();
      const W = Math.max(360, Math.round(rect.width || (isModal ? 1040 : 560)));
      const H = isModal ? 440 : 210;
      const padL = 46, padR = 18, padT = 20, padB = 28;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;

      const visStart = Math.max(0, Math.floor(startIdx));
      const visEnd = Math.min(n - 1, Math.ceil(endIdx));
      let localMax = maxDur;
      if (yAutoFit && isZoomed) {
        localMax = 1;
        for (let i = visStart; i <= visEnd; i++) {
          if (durations[i] > localMax) localMax = durations[i];
        }
      }
      const yMax = Math.max(1, Math.ceil(localMax * 1.15 * 10) / 10);

      const xFor = (idx) => n === 1 ? padL + plotW / 2 : padL + ((idx - startIdx) / span) * plotW;
      const yFor = (val) => padT + plotH - (Math.min(val, yMax) / yMax) * plotH;

      const ptsArr = [];
      for (let i = visStart; i <= visEnd; i++) {
        ptsArr.push(`${xFor(i).toFixed(1)},${yFor(durations[i]).toFixed(1)}`);
      }
      const pts = ptsArr.join(" ");
      const firstX = xFor(visStart).toFixed(1);
      const lastX = xFor(visEnd).toFixed(1);
      const baseY = (padT + plotH).toFixed(1);
      const areaPts = `${firstX},${baseY} ${pts} ${lastX},${baseY}`;

      const avgClamped = Math.min(avgDur, yMax);
      const avgYNum = yFor(avgClamped);
      const avgY = avgYNum.toFixed(1);
      const showAvgLine = avgDur <= yMax;
      const showAvgLeftLabel = showAvgLine && (padT + plotH - avgYNum > 14) && (avgYNum - padT > 14);

      const visibleCount = visEnd - visStart + 1;
      const dotRadius = visibleCount > 90 ? 2 : (isModal ? 4.2 : 3.2);
      const dots = [];
      for (let i = visStart; i <= visEnd; i++) {
        const cx = xFor(i).toFixed(1);
        const cy = yFor(durations[i]).toFixed(1);
        const isHovered = i === hoverIdx;
        if (isHovered) {
          dots.push(`<circle cx="${cx}" cy="${cy}" r="${dotRadius + 3}" fill="none" stroke="var(--accent)" stroke-width="1.8" opacity="0.55" />`);
        }
        dots.push(`<circle cx="${cx}" cy="${cy}" r="${isHovered ? dotRadius + 1.2 : dotRadius}" fill="var(--accent)" />`);
      }

      // Horizontal reference grid lines (mid + top + bottom)
      const midVal = yMax / 2;
      const midY = yFor(midVal).toFixed(1);
      const showMidLabel = Math.abs(Number(midY) - avgYNum) > 14 || !showAvgLeftLabel;

      // X-axis tick labels
      const xTicks = [];
      const tickCount = isModal ? Math.min(10, visibleCount) : Math.min(5, visibleCount);
      if (tickCount >= 2) {
        const seenTicks = new Set();
        for (let t = 0; t < tickCount; t++) {
          const idx = Math.round(visStart + (t / (tickCount - 1)) * (visEnd - visStart));
          if (seenTicks.has(idx)) continue;
          seenTicks.add(idx);
          const tx = xFor(idx).toFixed(1);
          const anchor = t === 0 ? "start" : (t === tickCount - 1 ? "end" : "middle");
          xTicks.push(`<text x="${tx}" y="${H - 7}" text-anchor="${anchor}" fill="var(--ink-muted)" font-size="10" class="mono">#${shots[idx].shot_id}</text>`);
        }
      } else {
        xTicks.push(`<text x="${xFor(visStart).toFixed(1)}" y="${H - 7}" text-anchor="middle" fill="var(--ink-muted)" font-size="10" class="mono">#${shots[visStart].shot_id}</text>`);
      }

      const hoverLine = (hoverIdx >= visStart && hoverIdx <= visEnd)
        ? `<line x1="${xFor(hoverIdx).toFixed(1)}" y1="${padT}" x2="${xFor(hoverIdx).toFixed(1)}" y2="${padT + plotH}" stroke="var(--accent)" stroke-width="1" stroke-dasharray="3 3" opacity="0.7" />`
        : "";

      const gradId = isModal ? "pacingGradModal" : "pacingGradInline";
      const clipId = isModal ? "pacingClipModal" : "pacingClipInline";

      let tooltipEl = container.querySelector(".pacing-tooltip");
      const svgMarkup = `
        <svg class="pacing-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="镜头时长节奏折线图">
          <defs>
            <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.28" />
              <stop offset="100%" stop-color="var(--accent)" stop-opacity="0.02" />
            </linearGradient>
            <clipPath id="${clipId}">
              <rect x="${padL - 4}" y="${padT - 6}" width="${plotW + 8}" height="${plotH + 12}" />
            </clipPath>
          </defs>
          <line x1="${padL}" y1="${padT}" x2="${W - padR}" y2="${padT}" stroke="var(--border)" stroke-width="1" />
          <line x1="${padL}" y1="${midY}" x2="${W - padR}" y2="${midY}" stroke="var(--border)" stroke-width="1" opacity="0.55" />
          <line x1="${padL}" y1="${padT + plotH}" x2="${W - padR}" y2="${padT + plotH}" stroke="var(--border)" stroke-width="1" />
          ${showAvgLine ? `<line x1="${padL}" y1="${avgY}" x2="${W - padR}" y2="${avgY}" stroke="var(--ink-muted)" stroke-width="1" stroke-dasharray="4 4" opacity="0.75" />` : ""}
          <g clip-path="url(#${clipId})">
            <polygon points="${areaPts}" fill="url(#${gradId})" />
            <polyline points="${pts}" fill="none" stroke="var(--accent)" stroke-width="${isModal ? 2.4 : 2}" stroke-linejoin="round" stroke-linecap="round" />
            ${hoverLine}
            ${dots.join("")}
          </g>
          <text x="${padL - 6}" y="${padT + 4}" text-anchor="end" fill="var(--ink-muted)" font-size="10" class="mono">${yMax.toFixed(1)}s</text>
          ${showMidLabel ? `<text x="${padL - 6}" y="${Number(midY) + 3}" text-anchor="end" fill="var(--ink-muted)" font-size="10" class="mono">${midVal.toFixed(1)}s</text>` : ""}
          ${showAvgLeftLabel ? `<text x="${padL - 6}" y="${avgYNum + 3}" text-anchor="end" fill="var(--accent)" font-size="10" class="mono">${avgDur.toFixed(1)}s</text>` : ""}
          <text x="${padL - 6}" y="${padT + plotH + 3}" text-anchor="end" fill="var(--ink-muted)" font-size="10" class="mono">0s</text>
          ${showAvgLine ? `<text x="${W - padR}" y="${Math.max(padT + 10, avgYNum - 5)}" text-anchor="end" fill="var(--ink-muted)" font-size="10" class="mono">均值 ${avgDur.toFixed(1)}s</text>` : ""}
          ${xTicks.join("")}
        </svg>
      `;

      if (!tooltipEl) {
        container.innerHTML = svgMarkup + `<div class="pacing-tooltip"></div>`;
      } else {
        const oldSvg = container.querySelector("svg");
        if (oldSvg) oldSvg.outerHTML = svgMarkup;
        else container.insertAdjacentHTML("afterbegin", svgMarkup);
      }

      container._plotMeta = { W, H, padL, padR, padT, padB, plotW, plotH };
    }

    function renderAllPacingCharts() {
      const { shots, minDur, avgDur, maxDur, startIdx, endIdx } = pacingState;
      if (!shots.length) return;
      const n = shots.length;
      const span = Math.max(0.0001, endIdx - startIdx);
      const zoomPct = n <= 1 ? 100 : Math.round(((n - 1) / span) * 100);
      const visStart = Math.max(0, Math.floor(startIdx));
      const visEnd = Math.min(n - 1, Math.ceil(endIdx));

      const subEl = document.getElementById("vizPacingSub");
      if (subEl) {
        subEl.textContent = `最短 ${minDur.toFixed(1)}s · 均值 ${avgDur.toFixed(1)}s · 最长 ${maxDur.toFixed(1)}s`;
      }
      const inlineReset = document.getElementById("inlineResetZoomBtn");
      if (inlineReset) {
        inlineReset.style.display = zoomPct > 101 ? "inline-flex" : "none";
      }

      const modalSub = document.getElementById("pacingModalSub");
      if (modalSub) {
        modalSub.textContent = `当前窗口 #${shots[visStart].shot_id} – #${shots[visEnd].shot_id}（共 ${visEnd - visStart + 1}/${n} 镜） · 最短 ${minDur.toFixed(1)}s · 均值 ${avgDur.toFixed(1)}s · 最长 ${maxDur.toFixed(1)}s`;
      }
      const zoomBadge = document.getElementById("pacingZoomBadge");
      if (zoomBadge) zoomBadge.textContent = `${zoomPct}%`;

      _renderPacingInto(document.getElementById("vizPacingChart"), false);
      const modal = document.getElementById("pacingModal");
      if (modal && modal.classList.contains("open")) {
        _renderPacingInto(document.getElementById("pacingModalChart"), true);
      }
    }

    function zoomPacingBy(factor, anchorRatio = 0.5) {
      const n = pacingState.shots.length;
      if (n <= 1) return;
      const maxSpan = n - 1;
      const minSpan = Math.min(4, maxSpan);
      const curSpan = pacingState.endIdx - pacingState.startIdx;
      const newSpan = Math.max(minSpan, Math.min(maxSpan, curSpan * factor));
      const anchorVal = pacingState.startIdx + curSpan * anchorRatio;
      let newStart = anchorVal - newSpan * anchorRatio;
      let newEnd = newStart + newSpan;
      if (newStart < 0) {
        newEnd -= newStart;
        newStart = 0;
      }
      if (newEnd > maxSpan) {
        newStart -= (newEnd - maxSpan);
        newEnd = maxSpan;
      }
      pacingState.startIdx = Math.max(0, newStart);
      pacingState.endIdx = Math.min(maxSpan, newEnd);
      renderAllPacingCharts();
    }

    function resetPacingZoom() {
      pacingState.startIdx = 0;
      pacingState.endIdx = Math.max(0, pacingState.shots.length - 1);
      renderAllPacingCharts();
    }

    function togglePacingYMode() {
      pacingState.yAutoFit = !pacingState.yAutoFit;
      const btn = document.getElementById("pacingYModeBtn");
      if (btn) btn.textContent = pacingState.yAutoFit ? "纵轴：自适应" : "纵轴：全局锁定";
      renderAllPacingCharts();
    }

    function openPacingModal() {
      if (!pacingState.shots.length) return;
      const modal = document.getElementById("pacingModal");
      modal.classList.add("open");
      requestAnimationFrame(() => renderAllPacingCharts());
    }

    function closePacingModal() {
      const modal = document.getElementById("pacingModal");
      if (modal) modal.classList.remove("open");
    }

    function bindPacingInteractions(containerId, isModal) {
      const el = document.getElementById(containerId);
      if (!el) return;
      let dragging = false;
      let dragLastX = 0;

      el.addEventListener("wheel", (e) => {
        if (pacingState.shots.length <= 1) return;
        e.preventDefault();
        const rect = el.getBoundingClientRect();
        const meta = el._plotMeta || { padL: 46, plotW: rect.width - 64 };
        const relX = e.clientX - rect.left;
        const anchorRatio = Math.max(0, Math.min(1, (relX - meta.padL) / Math.max(1, meta.plotW)));
        const factor = e.deltaY < 0 ? 0.84 : 1.19;
        zoomPacingBy(factor, anchorRatio);
      }, { passive: false });

      if (!isModal) {
        el.addEventListener("dblclick", () => openPacingModal());
      }

      el.addEventListener("mousedown", (e) => {
        const n = pacingState.shots.length;
        if (n <= 1 || (pacingState.endIdx - pacingState.startIdx) >= (n - 1) - 0.01) return;
        dragging = true;
        dragLastX = e.clientX;
        el.classList.add("is-dragging");
      });

      window.addEventListener("mousemove", (e) => {
        if (!dragging) return;
        const rect = el.getBoundingClientRect();
        const meta = el._plotMeta || { plotW: rect.width - 64 };
        const dx = e.clientX - dragLastX;
        dragLastX = e.clientX;
        const curSpan = pacingState.endIdx - pacingState.startIdx;
        const shift = -(dx / Math.max(1, meta.plotW)) * curSpan;
        const maxIdx = pacingState.shots.length - 1;
        let ns = pacingState.startIdx + shift;
        let ne = pacingState.endIdx + shift;
        if (ns < 0) { ne -= ns; ns = 0; }
        if (ne > maxIdx) { ns -= (ne - maxIdx); ne = maxIdx; }
        pacingState.startIdx = Math.max(0, ns);
        pacingState.endIdx = Math.min(maxIdx, ne);
        renderAllPacingCharts();
      });

      window.addEventListener("mouseup", () => {
        if (!dragging) return;
        dragging = false;
        el.classList.remove("is-dragging");
      });

      el.addEventListener("mousemove", (e) => {
        if (dragging || !pacingState.shots.length) return;
        const rect = el.getBoundingClientRect();
        const meta = el._plotMeta || { padL: 46, plotW: rect.width - 64 };
        const relX = e.clientX - rect.left;
        const ratio = Math.max(0, Math.min(1, (relX - meta.padL) / Math.max(1, meta.plotW)));
        const rawIdx = pacingState.shots.length === 1
          ? 0
          : Math.round(pacingState.startIdx + ratio * (pacingState.endIdx - pacingState.startIdx));
        const idx = Math.max(0, Math.min(pacingState.shots.length - 1, rawIdx));

        if (pacingState.hoverIdx !== idx) {
          pacingState.hoverIdx = idx;
          _renderPacingInto(el, isModal);
        }

        const tooltip = el.querySelector(".pacing-tooltip");
        if (!tooltip) return;
        const s = pacingState.shots[idx];
        const d = pacingState.durations[idx];
        const sizeLabel = SHOT_SIZE_LABELS[s.shot_size] || s.shot_size;
        const desc = (s.visual_description || "").slice(0, 52);
        const shotFile = `shots/shot_${String(s.shot_id).padStart(3, "0")}.jpg`;
        const thumbHtml = currentReportPackName
          ? `<img class="pacing-tooltip-img" src="/api/packs/file?pack=${encodeURIComponent(currentReportPackName)}&rel=${encodeURIComponent(shotFile)}" alt="Shot #${s.shot_id}" onerror="this.style.display='none'" />`
          : "";
        tooltip.innerHTML = `
          ${thumbHtml}
          <div style="font-weight:600; color:var(--accent);">#${s.shot_id} · ${d.toFixed(1)}s · ${escHtml(sizeLabel)}</div>
          <div class="mono" style="font-size:11px; color:var(--ink-muted);">${formatMs(s.start_ms)} – ${formatMs(s.end_ms)} · ${escHtml(s.camera_movement || "")}</div>
          ${desc ? `<div style="margin-top:3px; color:var(--ink);">${escHtml(desc)}${s.visual_description.length > 52 ? "…" : ""}</div>` : ""}
        `;
        tooltip.style.display = "block";
        const tipW = tooltip.offsetWidth || 260;
        const tipH = tooltip.offsetHeight || 200;
        let left = e.clientX + 16;
        if (left + tipW > window.innerWidth - 12) left = e.clientX - tipW - 16;
        let top = e.clientY - tipH - 12;
        if (top < 12) top = e.clientY + 16;
        if (top + tipH > window.innerHeight - 12) top = Math.max(12, window.innerHeight - tipH - 12);
        tooltip.style.left = `${Math.max(12, left)}px`;
        tooltip.style.top = `${Math.max(12, top)}px`;
      });

      el.addEventListener("mouseleave", () => {
        if (pacingState.hoverIdx !== -1) {
          pacingState.hoverIdx = -1;
          _renderPacingInto(el, isModal);
        }
        const tooltip = el.querySelector(".pacing-tooltip");
        if (tooltip) tooltip.style.display = "none";
      });
    }

    bindPacingInteractions("vizPacingChart", false);
    bindPacingInteractions("pacingModalChart", true);

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closePacingModal();
    });
    window.addEventListener("resize", () => {
      if (pacingState.shots.length) renderAllPacingCharts();
    });

    function applyShotSizeFilter(size) {
      const sel = document.getElementById("shotFilter");
      if (!sel) return;
      sel.value = sel.value === size ? "ALL" : size;
      filterShots();
    }

    function filterShots() {
      if (!currentReport) return;
      const val = document.getElementById("shotFilter").value;
      const kw = (document.getElementById("shotSearchInput")?.value || "").trim().toLowerCase();
      const total = currentReport.shots.length;
      const shots = currentReport.shots.filter(s => {
        if (val !== "ALL" && s.shot_size !== val) return false;
        if (!kw) return true;
        const haystack = [
          s.shot_id,
          s.shot_size,
          SHOT_SIZE_LABELS[s.shot_size] || "",
          s.camera_movement,
          s.visual_description,
          s.on_screen_text,
          s.dialogue_and_audio,
          s.transition_in,
          s.editing_intent,
        ].join(" ").toLowerCase();
        return haystack.includes(kw);
      });

      const countEl = document.getElementById("shotFilterCount");
      if (countEl) {
        countEl.textContent = shots.length === total ? `共 ${total} 镜` : `显示 ${shots.length} / ${total} 镜`;
      }

      const tbody = document.getElementById("repShotsBody");
      if (!shots.length) {
        tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding:28px; color:var(--ink-muted);">没有匹配的分镜记录，可尝试调整关键词或切换景别筛选。</td></tr>`;
        return;
      }

      tbody.innerHTML = shots.map(s => `
        <tr>
          <td class="mono" style="color:var(--ink-muted);">${s.shot_id}</td>
          <td class="mono" style="white-space:nowrap;">${formatMs(s.start_ms)} – ${formatMs(s.end_ms)}</td>
          <td style="white-space:nowrap;"><span class="shot-badge">${SHOT_SIZE_LABELS[s.shot_size] || s.shot_size}</span></td>
          <td>
            <div style="color:var(--accent); font-size:12px; margin-bottom:2px;">${s.camera_movement}</div>
            <div>${s.visual_description}</div>
            ${s.on_screen_text ? `<div style="font-size:12px; color:var(--ink-muted); margin-top:4px;">屏幕文字：${s.on_screen_text}</div>` : ""}
          </td>
          <td>${s.dialogue_and_audio}</td>
          <td style="white-space:nowrap; color:var(--ink-muted);">${s.transition_in}</td>
          <td style="color:var(--ink-muted);">${s.editing_intent}</td>
        </tr>
      `).join("");
    }

    function escHtml(s) {
      return String(s || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    async function refreshCreatorSuggestions() {
      try {
        const [packsRes, repsRes] = await Promise.all([fetch("/api/packs"), fetch("/api/reports")]);
        const packs = packsRes.ok ? await packsRes.json() : [];
        const reps = repsRes.ok ? await repsRes.json() : [];
        const creators = new Set();
        packs.forEach(p => { if (p.creator) creators.add(p.creator); });
        reps.forEach(r => { if (r.creator) creators.add(r.creator); });
        const dl = document.getElementById("creatorSuggestions");
        if (dl) {
          dl.innerHTML = Array.from(creators).sort().map(c => `<option value="${escHtml(c)}"></option>`).join("");
        }
      } catch (_) {}
    }

    async function openDrawer() {
      document.getElementById("drawerBackdrop").classList.add("open");
      const [tasksRes, packsRes, repsRes] = await Promise.all([
        fetch("/api/tasks"),
        fetch("/api/packs"),
        fetch("/api/reports"),
      ]);
      const tasks = tasksRes.ok ? await tasksRes.json() : [];
      const packs = await packsRes.json();
      const reps = await repsRes.json();

      const statusLabels = {
        queued: "排队中",
        running: "进行中",
        done: "已完成",
        error: "失败",
        cancelled: "已取消",
        interrupted: "已中断",
      };
      const drawerTasksEl = document.getElementById("drawerTasks");
      if (drawerTasksEl) {
        drawerTasksEl.innerHTML = tasks.length
          ? tasks.slice(0, 8).map(t => {
              const src = (t.params && t.params.source) ? String(t.params.source).split("/").pop() : t.task_id;
              const stLabel = statusLabels[t.status] || t.status;
              const canRetry = ["error", "cancelled", "interrupted"].includes(t.status);
              const actionHtml = canRetry
                ? `<button type="button" class="ghost-btn" style="padding:2px 8px; font-size:11px;" onclick="event.stopPropagation(); retryPackTask('${escHtml(t.task_id)}')">重试</button>`
                : (t.status === "done" && t.pack_name
                    ? `<button type="button" class="ghost-btn" style="padding:2px 8px; font-size:11px;" onclick="event.stopPropagation(); loadPack(decodeURIComponent('${encodeURIComponent(t.pack_name)}')); closeDrawer(); switchStep(2);">打开</button>`
                    : "");
              return `
                <div class="drawer-item" style="cursor:default;">
                  <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
                    <span style="font-weight:500; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escHtml(src)}</span>
                    <div style="display:flex; align-items:center; gap:6px; flex-shrink:0;">
                      <span class="meta-tag-badge">${stLabel}</span>
                      ${actionHtml}
                    </div>
                  </div>
                  <div style="font-size:11px; color:var(--ink-muted); margin-top:2px;">${escHtml(t.message || "")}</div>
                </div>
              `;
            }).join("")
          : `<div style="font-size:13px; color:var(--ink-muted);">暂无后台任务记录</div>`;
      }

      document.getElementById("drawerPacks").innerHTML = packs.length
        ? packs.map(p => `
            <button class="drawer-item" onclick="loadPack(decodeURIComponent('${encodeURIComponent(p.name)}')); closeDrawer(); switchStep(2);">
              <div style="font-weight:500; display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
                <span>${escHtml(p.title)}</span>
                ${p.creator ? `<span class="meta-creator-badge">@${escHtml(p.creator)}</span>` : ""}
              </div>
              <div style="font-size:12px; color:var(--ink-muted);">${p.grid_count} 张拼图 ${p.has_audio ? "· 含音频" : ""}</div>
            </button>
          `).join("")
        : `<div style="font-size:13px; color:var(--ink-muted);">暂无素材包</div>`;

      document.getElementById("drawerReports").innerHTML = reps.length
        ? reps.map(r => `
            <button class="drawer-item" onclick="loadSavedReport(decodeURIComponent('${encodeURIComponent(r.filename)}')); closeDrawer(); switchStep(3);">
              <div style="font-weight:500; display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
                <span>${escHtml(r.title)}</span>
                ${r.creator ? `<span class="meta-creator-badge">@${escHtml(r.creator)}</span>` : ""}
              </div>
              <div style="font-size:12px; color:var(--ink-muted);">${r.total_shots} 个镜头 · ${formatMs(r.duration_ms)}${r.tags?.length ? " · " + r.tags.map(t => "#" + escHtml(t)).join(" ") : ""}</div>
            </button>
          `).join("")
        : `<div style="font-size:13px; color:var(--ink-muted);">暂无已渲染报告</div>`;
    }

    function closeDrawer() {
      document.getElementById("drawerBackdrop").classList.remove("open");
    }

    async function loadSavedReport(filename) {
      const res = await fetch(`/api/reports/item?filename=${encodeURIComponent(filename)}`);
      if (!res.ok) return;
      const data = await res.json();
      currentReportFilename = data.filename || filename;
      currentReportPackName = data.pack_name || "";
      document.getElementById("jsonInput").value = JSON.stringify(data.report, null, 2);
      displayReport(data.report, data.coverage_pct, data.needs_continuation, data.continuation_prompt);
      document.getElementById("renderStatus").textContent = `已加载本地报告：${data.md_path || data.json_path}`;
    }

    // 检查是否已配置 Obsidian 本地目录；未配置时弹窗引导直达「系统设置 → Obsidian 与存储」
    async function ensureObsidianConfigured() {
      const input = document.getElementById("outputDirInput");
      let dir = (input ? input.value : "").trim();
      if (dir) return dir;
      await loadSettings();
      dir = (input ? input.value : "").trim();
      if (dir) return dir;

      const go = await showConfirmDialog(
        "尚未配置本地 Obsidian 知识库目录。\n\n是否立即前往「系统设置 → Obsidian 与存储」选择并保存目录？",
        { title: "请先配置 Obsidian 路径", okText: "前往设置", cancelText: "暂不导出" }
      );
      if (go) {
        openSettingsModal("storage");
      }
      return null;
    }

    // 检查是否已配置大模型 API Key（或具备体验码额度）；未配置时弹窗引导直达「系统设置 → 大模型与额度」
    async function ensureLlmConfigured() {
      try {
        const res = await fetch("/api/settings");
        if (res.ok) {
          const s = await res.json();
          const hasQuota = typeof s.quota_remaining === "number" && s.quota_remaining > 0;
          if (s.llm_api_key_configured || hasQuota) {
            return true;
          }
        }
      } catch (_) {
        // 网络异常时不阻塞，交由后续接口兜底报错
        return true;
      }

      const go = await showConfirmDialog(
        "尚未配置大模型 API Key（如 DeepSeek / OpenAI 兼容接口）。\n\n是否立即前往「系统设置 → 大模型与额度」完成配置？",
        { title: "请先配置大模型 API", okText: "前往设置", cancelText: "暂不配置" }
      );
      if (go) {
        openSettingsModal("llm");
      }
      return false;
    }

    // 同步更新 Step 3 轻状态条上的 Obsidian 目录提示
    function syncObsidianHint(dirPath) {
      const hintEl = document.getElementById("step3ObsidianHint");
      if (!hintEl) return;
      const p = (dirPath || "").trim();
      hintEl.textContent = p || "未配置";
      hintEl.title = p || "尚未配置本地 Obsidian 知识库路径";
    }

    // 保存 Obsidian 本地知识库路径到后端配置
    async function saveObsidianSettings() {
      const input = document.getElementById("outputDirInput");
      const obsidian_dir = (input ? input.value : "").trim();
      try {
        const res = await fetch("/api/settings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ obsidian_dir }),
        });
        if (!res.ok) throw new Error("保存失败");
        syncObsidianHint(obsidian_dir);
        showToast(obsidian_dir ? "Obsidian 知识库路径已保存" : "已清空 Obsidian 路径");
      } catch (err) {
        showToast(`保存失败：${err.message}`);
      }
    }

    async function loadSettings() {
      try {
        const res = await fetch("/api/settings");
        if (!res.ok) return;
        const s = await res.json();
        const dirInput = document.getElementById("outputDirInput");
        if (dirInput) dirInput.value = s.obsidian_dir || "";
        syncObsidianHint(s.obsidian_dir || "");
        if (s.llm_base_url) document.getElementById("cfgBaseUrl").value = s.llm_base_url;
        const apiKeyInput = document.getElementById("cfgApiKey");
        apiKeyInput.value = "";
        if (s.llm_api_key_configured) {
          const srcLabel = s.llm_api_key_source === "env" ? " · 环境变量" : "";
          apiKeyInput.placeholder = `已配置 (${s.llm_api_key_masked}${srcLabel})，留空则保持不变`;
        } else {
          apiKeyInput.placeholder = "sk-...";
        }
        if (s.llm_model) document.getElementById("cfgModel").value = s.llm_model;
        const pixabayInput = document.getElementById("cfgPixabayKey");
        if (pixabayInput) {
          pixabayInput.value = "";
          if (s.pixabay_api_key_configured) {
            pixabayInput.placeholder = `已配置 (${s.pixabay_api_key_masked})，留空则保持不变`;
          } else {
            pixabayInput.placeholder = "免费申请于 pixabay.com/api/docs（留空则用免 Key 图源）";
          }
        }
      } catch (_) {}
    }

    // 切换系统设置页面内的左侧分区（llm / storage / prompts）
    function switchSettingsTab(tab = "llm") {
      const target = (tab === "storage" || tab === "prompts") ? tab : "llm";
      const tabs = {
        llm: [document.getElementById("settingsTabLlm"), document.getElementById("settingsPaneLlm")],
        storage: [document.getElementById("settingsTabStorage"), document.getElementById("settingsPaneStorage")],
        prompts: [document.getElementById("settingsTabPrompts"), document.getElementById("settingsPanePrompts")],
      };
      Object.entries(tabs).forEach(([key, [btn, pane]]) => {
        const active = key === target;
        if (pane) pane.style.display = active ? "block" : "none";
        if (btn) btn.classList.toggle("active", active);
      });
      if (target === "storage") loadCacheStats();
      if (target === "prompts" && typeof loadSettingsPromptsPane === "function") {
        loadSettingsPromptsPane();
      }
    }

    // 打开页面级系统设置中心，支持定向切换到指定分区
    function openSettingsModal(defaultTab = "llm", options = {}) {
      loadSettings();
      loadCacheStats();
      document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
      document.querySelectorAll(".step-btn").forEach(b => b.classList.remove("active"));
      const settingsView = document.getElementById("view-settings");
      if (settingsView) settingsView.classList.add("active");
      switchSettingsTab(defaultTab);
      if (options.updateHash !== false) {
        const nextHash = defaultTab === "storage" ? "#settings-storage" : "#settings";
        if (window.location.hash !== nextHash) {
          history.replaceState(null, "", nextHash);
        }
      }
      if (!options.skipScroll) {
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    }

    async function loadCacheStats() {
      const el = document.getElementById("cacheSizeText");
      if (!el) return;
      try {
        const res = await fetch("/api/cache/stats");
        if (!res.ok) return;
        const data = await res.json();
        el.textContent = `${data.human_size}（${data.file_count} 个文件）`;
      } catch (_) {
        el.textContent = "读取失败";
      }
    }

    async function clearLocalCache() {
      const btn = document.getElementById("clearCacheBtn");
      btn.disabled = true;
      btn.textContent = "清理中...";
      try {
        const res = await fetch("/api/cache/clear", { method: "POST" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "清理失败");
        showToast(`已释放 ${data.freed_human} 缓存空间`);
        await loadCacheStats();
      } catch (err) {
        showToast(`清理失败：${err.message}`);
      } finally {
        btn.disabled = false;
        btn.textContent = "一键清理缓存";
      }
    }

    // 关闭系统设置页，返回之前所在的工作台步骤
    function closeSettingsModal() {
      switchStep(lastActiveStep || 1);
    }

    function applyPreset(url, model) {
      document.getElementById("cfgBaseUrl").value = url;
      document.getElementById("cfgModel").value = model;
    }

    async function saveModelSettings() {
      const payload = {
        llm_base_url: document.getElementById("cfgBaseUrl").value,
        llm_model: document.getElementById("cfgModel").value,
      };
      const newKey = document.getElementById("cfgApiKey").value.trim();
      if (newKey) payload.llm_api_key = newKey;
      const newPixabayKey = (document.getElementById("cfgPixabayKey")?.value || "").trim();
      if (newPixabayKey) payload.pixabay_api_key = newPixabayKey;
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        await loadSettings();
        showToast("模型配置已保存到本地");
        closeSettingsModal();
      }
    }



    // 清理上一账号的前端内存视图与缓存，防止退出或换号后闪现旧作品
    function clearWorkspaceAccountState() {
      try {
        if (typeof dramaProjects !== "undefined") dramaProjects = [];
        if (typeof activeDramaProjectId !== "undefined") activeDramaProjectId = "";
        if (typeof activeDramaEpisodes !== "undefined") activeDramaEpisodes = [];
        if (typeof currentDramaEpisode !== "undefined") currentDramaEpisode = null;
        if (typeof dramaBibleCharacters !== "undefined") dramaBibleCharacters = [];
        if (typeof dramaBibleOutlines !== "undefined") dramaBibleOutlines = [];
        const dsList = document.getElementById("dsProjectList");
        if (dsList) dsList.innerHTML = "";
        const dsEp = document.getElementById("dsEpisodeList");
        if (dsEp) dsEp.innerHTML = "";
        const histList = document.getElementById("historyList");
        if (histList) histList.innerHTML = "";
      } catch (_) {}
    }

    // 统一工作台准入校验：公网模式严格以服务端有效会话为准，彻底移除旧问答弹窗
    async function checkPublicAccessGate() {
      const overlay = document.getElementById("accessGateOverlay");
      if (overlay) overlay.style.display = "none";
      try {
        const res = await fetch("/api/access/status");
        if (!res.ok) return;
        const data = await res.json();
        if (data.requires_auth && !data.authenticated) {
          clearWorkspaceAccountState();
          const currentTarget = window.location.pathname + window.location.search + window.location.hash;
          if (window.FMAuth && typeof window.FMAuth.openAuth === "function") {
            window.FMAuth.openAuth("login", currentTarget);
          } else {
            window.location.href = `/?next=${encodeURIComponent(currentTarget)}`;
          }
        }
      } catch (_) {}
    }

    async function submitAccessGateAnswer() {
      // 旧问答入口已退役，引导至统一登录弹窗
      const overlay = document.getElementById("accessGateOverlay");
      if (overlay) overlay.style.display = "none";
      if (window.FMAuth && typeof window.FMAuth.openAuth === "function") {
        window.FMAuth.openAuth("login", window.location.pathname + window.location.search + window.location.hash);
      }
    }

    async function loadUserQuotaBadge() {
      const el = document.getElementById("userQuotaBadge");
      if (!el) return;
      try {
        const accessRes = await fetch("/api/access/status");
        if (accessRes.ok) {
          const accessData = await accessRes.json();
          // 公网模式下额度统一由顶栏新账号体系展示，隐藏旧体验码配额徽标避免冲突
          if (accessData.deploy_mode === "public") {
            el.style.display = "none";
            return;
          }
        }
        const res = await fetch("/api/quota/me");
        if (!res.ok) return;
        const data = await res.json();
        if (data.has_code) {
          el.textContent = `额度 ${(data.remaining_tokens || 0).toLocaleString()} Tok`;
          el.title = `体验码 ${data.code}｜已用 ${data.used_tokens} / 总额度 ${data.quota_tokens} Tokens`;
          el.style.display = "inline-flex";
        } else {
          el.style.display = "none";
        }
      } catch (_) {}
    }

    async function loadUserAuthBadge() {
      if (window.FMAuth) {
        const st = await FMAuth.refresh();
        FMAuth.renderHeader("wsGlobalHeader", "workspace");
        const banner = document.getElementById("wsCoCreateBanner");
        if (banner && st.authenticated && st.user && !st.user.hide_workspace_invite) {
          banner.style.display = "flex";
        }
      }
    }

    async function dismissWorkspaceCoCreateBanner() {
      const banner = document.getElementById("wsCoCreateBanner");
      if (banner) banner.style.display = "none";
      await fetch("/api/auth/profile", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ hide_workspace_invite: true }),
      }).catch(() => {});
    }

    document.addEventListener("DOMContentLoaded", () => {
      checkPublicAccessGate();
      loadUserQuotaBadge();
      loadUserAuthBadge();
      restoreStepFromHash();
    });

    // 支持手动修改地址栏 Hash 时自动切换工作台
    window.addEventListener("hashchange", restoreStepFromHash);

    // 专业工作台一键切换至简约工作台（持久化偏好并保留当前步骤映射）
    async function switchToSimpleWorkspace() {
      try {
        await fetch("/api/auth/workspace-mode", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "same-origin",
          body: JSON.stringify({ mode: "simple" }),
        });
      } catch (_) {}
      const hash = window.location.hash || "";
      window.location.href = hash ? `/workspace/simple${hash}` : "/workspace/simple";
    }
