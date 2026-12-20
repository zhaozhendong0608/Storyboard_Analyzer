    // ========================================================================
    // Step 5: Script Studio (Style-Transfer & Constrained Field Shooting Guide)
    // ========================================================================
    let ssInitialized = false;
    let ssCreatorsCache = [];
    let currentScriptMarkdown = "";
    let currentScriptTitle = "";
    let currentScriptCreator = "";

    function initScriptStudioView() {
      if (!ssInitialized) {
        ssInitialized = true;
        const container = document.getElementById("ssLocationsContainer");
        container.innerHTML = "";
        addScriptLocationRow({ name: "首尔明洞夜市", time_of_day: "night", duration_weight: 1.2, must_shoot_notes: "霓虹招牌、辣炒年糕热气特写" });
        addScriptLocationRow({ name: "景福宫与北村韩屋村", time_of_day: "golden_hour", duration_weight: 1.0, must_shoot_notes: "传统屋檐光影、小巷纵深感" });
        addScriptLocationRow({ name: "汉江公园", time_of_day: "afternoon", duration_weight: 0.8, must_shoot_notes: "江风吹拂、便利店泡面互动" });
      }
      loadScriptStudioReports().then(() => loadScriptStudioCreators());
      loadScriptHistory();
    }

    async function loadScriptStudioCreators(preselectCreator = "") {
      const sel = document.getElementById("ssCreatorSelect");
      if (!sel) return;
      try {
        const res = await fetch("/api/script/creators");
        ssCreatorsCache = await res.json();
        const prev = preselectCreator || sel.value;
        sel.innerHTML = ssCreatorsCache.map(c => {
          const tag = c.has_bible ? " · 含圣经" : "";
          return `<option value="${escHtml(c.creator)}">${escHtml(c.creator)}（${c.report_count} 份报告${tag}）</option>`;
        }).join("") + `<option value="__custom__">自定义 / 手动输入</option>`;

        if (prev && ssCreatorsCache.some(c => c.creator === prev)) {
          sel.value = prev;
        } else if (ssCreatorsCache.length > 0 && !preselectCreator) {
          sel.value = ssCreatorsCache[0].creator;
        } else {
          sel.value = "__custom__";
        }
        onScriptCreatorChange(false);
      } catch (e) {
        // Fallback silently to custom input
      }
    }

    function onScriptCreatorChange(notify = true) {
      const sel = document.getElementById("ssCreatorSelect");
      const customInput = document.getElementById("ssCreatorInput");
      if (!sel || !customInput) return;
      const val = sel.value;
      if (val === "__custom__") {
        customInput.style.display = "block";
        return;
      }
      customInput.style.display = "none";
      customInput.value = val;

      const entry = ssCreatorsCache.find(c => c.creator === val);
      if (!entry) return;

      // Auto-check all reports belonging to this creator
      const targetSet = new Set(entry.report_filenames || []);
      document.querySelectorAll(".ss-report-chk").forEach(chk => {
        chk.checked = targetSet.has(chk.value);
      });

      // Auto-fill saved Style Bible if present
      if (entry.style_bible_markdown) {
        document.getElementById("ssBibleInput").value = entry.style_bible_markdown;
      }
      if (notify) {
        showToast(
          entry.has_bible
            ? `已切换至「${val}」，自动勾选 ${entry.report_count} 份报告并载入《风格圣经》`
            : `已切换至「${val}」，自动勾选 ${entry.report_count} 份分镜报告`
        );
      }
    }

    function sendDistillToScriptStudio() {
      initScriptStudioView();
      if (currentDistillMarkdown) {
        document.getElementById("ssBibleInput").value = currentDistillMarkdown;
      }
      const creatorInput = document.getElementById("creatorNameInput");
      const creatorName = creatorInput ? creatorInput.value.trim() : "";
      if (creatorName) {
        document.getElementById("ssCreatorInput").value = creatorName;
        loadScriptStudioCreators(creatorName);
      }
      switchStep(5);
      showToast("已将《风格圣经》带入脚本创作工作台");
    }

    function addScriptLocationRow(preset = {}) {
      const container = document.getElementById("ssLocationsContainer");
      const idx = container.children.length + 1;
      const row = document.createElement("div");
      row.className = "ss-loc-row";
      row.style.cssText = "display:grid; grid-template-columns: 1.4fr 0.9fr 0.6fr 1.6fr auto; gap:8px; align-items:center;";
      const tod = preset.time_of_day || "any";
      row.innerHTML = `
        <input class="text-input ss-loc-name" type="text" placeholder="地点名称，如：明洞夜市" value="${escHtml(preset.name || "")}" />
        <select class="text-input ss-loc-tod">
          <option value="any" ${tod === "any" ? "selected" : ""}>任意时段</option>
          <option value="morning" ${tod === "morning" ? "selected" : ""}>清晨</option>
          <option value="afternoon" ${tod === "afternoon" ? "selected" : ""}>午后</option>
          <option value="golden_hour" ${tod === "golden_hour" ? "selected" : ""}>黄金时刻</option>
          <option value="night" ${tod === "night" ? "selected" : ""}>夜景/蓝调</option>
        </select>
        <input class="text-input ss-loc-weight" type="number" step="0.1" min="0.1" value="${preset.duration_weight || 1.0}" title="时长权重" />
        <input class="text-input ss-loc-notes" type="text" placeholder="必拍元素/备注" value="${escHtml(preset.must_shoot_notes || "")}" />
        <button class="ghost-btn" style="padding:6px 10px; font-size:12px;" onclick="this.parentElement.remove()">删</button>
      `;
      row.dataset.locIdx = String(idx);
      container.appendChild(row);
    }

    async function loadScriptStudioReports() {
      const box = document.getElementById("ssReportChecklist");
      if (!box) return;
      try {
        const res = await fetch("/api/reports");
        const reports = await res.json();
        if (!reports.length) {
          box.innerHTML = `<div style="font-size:12px; color:var(--ink-muted);">暂无已渲染的分镜报告（可直接填写下方《风格圣经》生成脚本）</div>`;
          return;
        }
        box.innerHTML = reports.map(r => `
          <label style="display:flex; align-items:center; gap:8px; font-size:13px; padding:6px 10px; border:1px solid var(--border); border-radius:8px; cursor:pointer;">
            <input type="checkbox" class="ss-report-chk" value="${escHtml(r.filename)}" />
            <span>${escHtml(r.title || r.filename)}</span>
            <span style="margin-left:auto; font-size:11px; color:var(--ink-muted);">${escHtml(r.creator || "未分类")} · ${r.total_shots || 0} 镜</span>
          </label>
        `).join("");
      } catch (e) {
        box.innerHTML = `<div style="font-size:12px; color:var(--danger);">加载报告列表失败</div>`;
      }
    }

    function collectScriptStudioPayload() {
      const topic = document.getElementById("ssTopicInput").value.trim();
      if (!topic) throw new Error("请填写本次拍摄主题");

      const targetDuration = parseInt(document.getElementById("ssDurationInput").value, 10) || 180;
      const selVal = document.getElementById("ssCreatorSelect").value;
      const creatorName = (selVal === "__custom__" ? document.getElementById("ssCreatorInput").value : selVal).trim();
      const bible = document.getElementById("ssBibleInput").value.trim();
      const reportFilenames = Array.from(document.querySelectorAll(".ss-report-chk:checked")).map(el => el.value);

      const locRows = Array.from(document.querySelectorAll("#ssLocationsContainer .ss-loc-row"));
      const locations = [];
      locRows.forEach((row, i) => {
        const name = row.querySelector(".ss-loc-name").value.trim();
        if (!name) return;
        const letter = String.fromCharCode(65 + (i % 26));
        locations.push({
          location_id: `LOC_${letter}${i >= 26 ? i : ""}`,
          name,
          time_of_day: row.querySelector(".ss-loc-tod").value,
          duration_weight: parseFloat(row.querySelector(".ss-loc-weight").value) || 1.0,
          must_shoot_notes: row.querySelector(".ss-loc-notes").value.trim(),
        });
      });
      if (!locations.length) throw new Error("请至少填写 1 个允许拍摄的地点（地点白名单不能为空）");

      const gear = document.getElementById("ssGearInput").value
        .split(/[,，]/)
        .map(s => s.trim())
        .filter(Boolean);
      const forbidden = document.getElementById("ssForbiddenInput").value
        .split(/[,，]/)
        .map(s => s.trim())
        .filter(Boolean);
      const weather = document.getElementById("ssWeatherInput").value.trim() || "未知（请按最佳天气推荐并附带坏天气 Plan B）";

      return {
        topic,
        target_duration_sec: targetDuration,
        creator_name: creatorName,
        report_filenames: reportFilenames,
        style_bible_markdown: bible,
        locations,
        production: {
          crew_mode: document.getElementById("ssCrewSelect").value,
          gear: gear.length ? gear : ["phone"],
          on_camera_talking: document.getElementById("ssTalkingCheck").checked,
          weather_forecast: weather,
          forbidden_elements: forbidden,
        },
      };
    }

    function displayScriptResult(data) {
      currentScriptMarkdown = data.markdown || "";
      currentScriptTitle = data.title || "实拍分镜手册";
      currentScriptCreator = data.creator_name || "";
      document.getElementById("ssResultBox").style.display = "block";
      document.getElementById("ssResultTitle").textContent = currentScriptTitle;
      const banner = document.getElementById("ssValidationBanner");
      banner.innerHTML = "";
      document.getElementById("ssResultBody").innerHTML = renderMarkdownToHtml(currentScriptMarkdown);
    }

    async function copyScriptStudioPrompt() {
      try {
        const payload = collectScriptStudioPayload();
        const res = await fetch("/api/script/prompt", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "生成 Prompt 失败");
        await copyText(data.combined_prompt, `已复制导演级 Prompt（约 ${data.estimated_tokens} Tokens），可直接粘贴到 AI Studio`);
      } catch (e) {
        showToast(e.message || "复制失败");
      }
    }

    async function renderScriptStudioRawJson() {
      try {
        const reqPayload = collectScriptStudioPayload();
        const rawJson = document.getElementById("ssRawJsonInput").value.trim();
        if (!rawJson) throw new Error("请先粘贴大模型返回的 JSON");
        const res = await fetch("/api/script/render", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ request: reqPayload, raw_json: rawJson }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "渲染失败");
        displayScriptResult(data);
        loadScriptHistory(data.saved_filename || "");
        showToast("脚本校验与渲染完成，已自动存档");
      } catch (e) {
        showToast(e.message || "渲染失败");
      }
    }

    let ssAbortController = null;
    let activeScriptHistoryFile = "";

    function stopScriptGeneration() {
      if (ssAbortController) {
        ssAbortController.abort();
        ssAbortController = null;
      }
    }

    async function loadScriptHistory(highlightFile = "") {
      const box = document.getElementById("ssHistoryList");
      if (!box) return;
      if (highlightFile) activeScriptHistoryFile = highlightFile;
      try {
        const res = await fetch("/api/script/history");
        if (!res.ok) throw new Error("获取历史脚本失败");
        const items = await res.json();
        if (!items.length) {
          box.innerHTML = `<div style="font-size:12px; color:var(--ink-muted); line-height:1.6;">暂无历史脚本。<br/>生成或渲染一次实拍手册后会自动存档，随时点击回显或导出 Excel。</div>`;
          return;
        }
        box.innerHTML = items.map(item => {
          const isActive = activeScriptHistoryFile === item.filename;
          const encFile = encodeURIComponent(item.filename);
          const creatorText = item.creator_name ? escHtml(item.creator_name) : "自定义";
          const metaInfo = item.source === "obsidian"
            ? `<span style="color:var(--accent);">${creatorText} · Obsidian</span> · ${escHtml(item.updated_at)}`
            : `<span style="color:var(--accent);">${creatorText}</span> · ${item.shot_count} 镜 / ${item.total_estimated_sec}s · ${escHtml(item.updated_at)}`;
          return `
            <button
              type="button"
              onclick="openScriptHistoryItem(decodeURIComponent('${encFile}'))"
              style="text-align:left; padding:8px 12px; border-radius:10px; cursor:pointer; background:${isActive ? "var(--surface-2, rgba(128,128,128,0.12))" : "transparent"}; border:1px solid ${isActive ? "var(--accent)" : "var(--border)"}; transition:border-color 0.15s;"
            >
              <div style="font-size:13px; font-weight:600; color:var(--ink); line-height:1.35;">${escHtml(item.title)}</div>
              <div style="font-size:11px; color:var(--ink-muted); margin-top:2px;">
                ${metaInfo}
              </div>
            </button>
          `;
        }).join("");
      } catch (e) {
        box.innerHTML = `<div style="font-size:12px; color:var(--ink-muted);">加载历史脚本失败</div>`;
      }
    }

    async function openScriptHistoryItem(filename) {
      try {
        const res = await fetch(`/api/script/history/content?path=${encodeURIComponent(filename)}`);
        if (!res.ok) throw new Error("读取历史脚本失败");
        const data = await res.json();
        activeScriptHistoryFile = data.filename || filename;
        document.getElementById("ssRawJsonInput").value = data.plan_json || "";
        displayScriptResult(data);
        if (data.source === "obsidian") {
          document.getElementById("ssStatus").textContent = "已从 Obsidian 回显历史实拍手册";
        } else {
          const shotCnt = (data.plan && data.plan.shots) ? data.plan.shots.length : 0;
          const estSec = (data.plan && data.plan.total_estimated_sec) ? data.plan.total_estimated_sec : 0;
          document.getElementById("ssStatus").textContent = `已回显历史脚本：共 ${shotCnt} 镜，预计总时长 ${estSec}s`;
        }
        loadScriptHistory(activeScriptHistoryFile);
        document.getElementById("ssResultBox").scrollIntoView({ behavior: "smooth", block: "start" });
      } catch (e) {
        showToast(e.message || "回显失败");
      }
    }

    /** 实时更新 Step 5 可选拍摄约束的折叠摘要 */
    function updateScriptAdvancedSummary() {
      const el = document.getElementById("ssAdvancedSummaryText");
      if (!el) return;
      const weather = (document.getElementById("ssWeatherInput")?.value || "").trim();
      const forbidden = (document.getElementById("ssForbiddenInput")?.value || "").trim();
      const talking = Boolean(document.getElementById("ssTalkingCheck")?.checked);
      const parts = [talking ? "真人出镜口播" : "纯旁白 + 空镜"];
      if (weather) parts.push(`天气：${weather}`);
      if (forbidden) parts.push("已设禁止项");
      el.textContent = `可选拍摄约束（${parts.join(" · ")}）`;
    }

    ["ssWeatherInput", "ssForbiddenInput", "ssTalkingCheck"].forEach(id => {
      const node = document.getElementById(id);
      if (!node) return;
      node.addEventListener("input", updateScriptAdvancedSummary);
      node.addEventListener("change", updateScriptAdvancedSummary);
    });

    async function runScriptStudioStream() {
      const btn = document.getElementById("ssGenerateBtn");
      const stopBtn = document.getElementById("ssStopBtn");
      const statusEl = document.getElementById("ssStatus");
      let payload;
      try {
        payload = collectScriptStudioPayload();
      } catch (e) {
        showToast(e.message);
        return;
      }

      if (typeof ensureLlmConfigured === "function" && !(await ensureLlmConfigured())) {
        return;
      }

      if (ssAbortController) ssAbortController.abort();
      ssAbortController = new AbortController();

      btn.disabled = true;
      btn.textContent = "生成中...";
      if (stopBtn) stopBtn.style.display = "inline-flex";
      statusEl.textContent = "正在连接大模型流式生成导演级实拍脚本...";
      const resultBox = document.getElementById("ssResultBox");
      resultBox.style.display = "block";
      document.getElementById("ssResultTitle").textContent = `正在生成：${payload.topic}`;
      document.getElementById("ssValidationBanner").innerHTML = "";
      const bodyEl = document.getElementById("ssResultBody");
      bodyEl.innerHTML = `<pre style="white-space:pre-wrap; font-size:12px; color:var(--ink-muted);">等待模型响应...</pre>`;
      resultBox.scrollIntoView({ behavior: "smooth", block: "start" });

      let rawBuffer = "";
      let reasoningChars = 0;

      try {
        const res = await fetch("/api/script/generate/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
          signal: ssAbortController.signal,
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || `请求失败 (${res.status})`);
        }
        const reader = res.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let sseBuf = "";
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          sseBuf += decoder.decode(value, { stream: true });
          const frames = sseBuf.split("\n\n");
          sseBuf = frames.pop() || "";
          for (const frame of frames) {
            const eventMatch = frame.match(/^event:\s*(.+)$/m);
            const dataMatch = frame.match(/^data:\s*(.+)$/m);
            if (!eventMatch || !dataMatch) continue;
            const ev = eventMatch[1].trim();
            const d = JSON.parse(dataMatch[1]);
            if (ev === "status") {
              statusEl.textContent = d.message || "正在自动续写下一段镜头...";
            } else if (ev === "reasoning") {
              reasoningChars += (d.text || "").length;
              statusEl.textContent = `模型深度思考中（已输出 ${reasoningChars} 字思考过程）...`;
            } else if (ev === "delta") {
              rawBuffer += d.text || "";
              statusEl.textContent = `正在生成结构化分镜 JSON（已接收 ${rawBuffer.length} 字符）...`;
              bodyEl.innerHTML = `<pre style="white-space:pre-wrap; font-size:12px; color:var(--ink-muted); max-height:360px; overflow:auto;">${escHtml(rawBuffer)}</pre>`;
            } else if (ev === "result") {
              if (d.plan_json) {
                document.getElementById("ssRawJsonInput").value = d.plan_json;
              }
              displayScriptResult(d);
              const shotCnt = (d.plan && d.plan.shots) ? d.plan.shots.length : 0;
              const estSec = (d.plan && d.plan.total_estimated_sec) ? d.plan.total_estimated_sec : 0;
              statusEl.textContent = `生成完成！共 ${shotCnt} 镜，预计总时长 ${estSec}s（已自动存档）`;
              loadScriptHistory(d.saved_filename || "");
            } else if (ev === "parse_error") {
              statusEl.textContent = d.detail || "JSON 解析失败";
              document.getElementById("ssRawJsonInput").value = d.raw_text || rawBuffer;
              showToast("JSON 校验未通过，原文已填入下方零 API 框方便微调");
            } else if (ev === "error") {
              throw new Error(d.detail || "生成出错");
            }
          }
        }
        if (rawBuffer && !document.getElementById("ssRawJsonInput").value.trim()) {
          document.getElementById("ssRawJsonInput").value = rawBuffer;
        }
      } catch (e) {
        if (e && e.name === "AbortError") {
          statusEl.textContent = "已手动停止生成";
          showToast("已停止生成");
        } else {
          statusEl.textContent = e.message || "生成失败";
          showToast(e.message || "生成失败");
        }
      } finally {
        ssAbortController = null;
        btn.disabled = false;
        btn.textContent = "一键生成实拍手册";
        if (stopBtn) stopBtn.style.display = "none";
      }
    }

    let currentScriptRefs = {};

    async function fetchScriptReferenceFrames() {
      const rawJson = (document.getElementById("ssRawJsonInput")?.value || "").trim();
      if (!rawJson) return showToast("暂无结构化脚本 JSON，请先生成或加载本地存档脚本");
      const btn = document.getElementById("ssFetchRefsBtn");
      const statusEl = document.getElementById("ssStatus");
      let reqPayload;
      try {
        reqPayload = collectScriptStudioPayload();
      } catch (e) {
        return showToast(e.message || "请先填写拍摄主题和地点");
      }

      if (btn) {
        btn.disabled = true;
        btn.textContent = "配图中...";
      }
      if (statusEl) statusEl.textContent = "正在按地点与景别批量检索在线参考关键帧（0 Token 消耗）...";

      try {
        const res = await fetch("/api/script/fetch-refs", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ request: reqPayload, raw_json: rawJson }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "检索参考图失败");

        currentScriptRefs = data.refs || {};
        injectScriptRefThumbnails();
        const srcLabel = data.source === "pixabay"
          ? "Pixabay"
          : (data.source === "pexels" ? "Pexels" : "Wikimedia（免 Key）");
        if (statusEl) {
          statusEl.textContent = `参考帧配图完成（来源：${srcLabel}，已匹配 ${data.matched_shots}/${data.total_shots} 镜）`;
        }
        showToast(`已为 ${data.matched_shots} 个镜头配上参考关键帧`);
      } catch (e) {
        if (statusEl) statusEl.textContent = e.message || "配图失败";
        showToast(e.message || "配图失败");
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = "一键配参考图";
        }
      }
    }

    function _renderRefCellHtml(shotId) {
      const entry = currentScriptRefs[String(shotId)];
      if (!entry || !entry.candidates || !entry.candidates.length) {
        return `<span style="font-size:11px; color:var(--ink-muted);">—</span>`;
      }
      const cur = entry.candidates[entry.index % entry.candidates.length];
      const nextBtn = entry.candidates.length > 1
        ? `<button type="button" class="ghost-btn" style="font-size:10px; padding:2px 6px; margin-top:4px;" onclick="cycleScriptRefImage(${shotId})">换一张 (${(entry.index % entry.candidates.length) + 1}/${entry.candidates.length})</button>`
        : "";
      return `
        <div style="display:flex; flex-direction:column; align-items:flex-start; gap:2px; min-width:116px;">
          <a href="${escHtml(cur.full_url)}" target="_blank" rel="noopener noreferrer" title="点击查看大图（${escHtml(cur.credit || '')}）">
            <img src="${escHtml(cur.thumb_url)}" alt="shot #${shotId}" loading="lazy" style="width:112px; height:64px; object-fit:cover; border-radius:6px; border:1px solid var(--border); display:block;" />
          </a>
          ${nextBtn}
        </div>
      `;
    }

    function injectScriptRefThumbnails() {
      const bodyEl = document.getElementById("ssResultBody");
      if (!bodyEl) return;
      const tables = bodyEl.querySelectorAll("table");
      if (!tables.length) return;
      const timelineTable = tables[tables.length - 1];
      const headerRow = timelineTable.querySelector("thead tr") || timelineTable.querySelector("tr");
      if (headerRow && !headerRow.querySelector(".ss-ref-col-th")) {
        const th = document.createElement("th");
        th.className = "ss-ref-col-th";
        th.textContent = "参考帧";
        headerRow.insertBefore(th, headerRow.children[1] || null);
      }
      const bodyRows = timelineTable.querySelectorAll("tbody tr");
      bodyRows.forEach(tr => {
        const firstCell = tr.querySelector("td");
        if (!firstCell) return;
        const m = (firstCell.textContent || "").match(/#?(\d+)/);
        if (!m) return;
        const shotId = parseInt(m[1], 10);
        let td = tr.querySelector(".ss-ref-col-td");
        if (!td) {
          td = document.createElement("td");
          td.className = "ss-ref-col-td";
          tr.insertBefore(td, tr.children[1] || null);
        }
        td.innerHTML = _renderRefCellHtml(shotId);
      });
    }

    function cycleScriptRefImage(shotId) {
      const entry = currentScriptRefs[String(shotId)];
      if (!entry || !entry.candidates || entry.candidates.length < 2) return;
      entry.index = (entry.index + 1) % entry.candidates.length;
      injectScriptRefThumbnails();
    }

    async function exportScriptToExcel() {
      const rawJson = (document.getElementById("ssRawJsonInput")?.value || "").trim();
      if (!rawJson) return showToast("暂无可导出的分镜脚本 JSON，请先生成或粘贴 JSON");
      try {
        const reqPayload = collectScriptStudioPayload();
        const res = await fetch("/api/script/export/xlsx", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ request: reqPayload, raw_json: rawJson }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || "导出 Excel 失败");
        }
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${(currentScriptTitle || "实拍分镜脚本").replace(/[\\/:*?"<>|]/g, "_")}.xlsx`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        showToast("已下载 Excel 分镜脚本 (.xlsx)");
      } catch (e) {
        showToast(e.message || "导出 Excel 失败");
      }
    }

    async function exportScriptToObsidian() {
      if (!currentScriptMarkdown) return showToast("暂无可导出的实拍手册");
      const dir = await ensureObsidianConfigured();
      if (!dir) return;
      try {
        const res = await fetch("/api/export/markdown", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: currentScriptTitle || "实拍分镜手册",
            markdown_content: currentScriptMarkdown,
            obsidian_dir: dir,
            creator_name: currentScriptCreator,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "导出失败");
        showToast(`已导出至：${data.md_path}`);
      } catch (e) {
        showToast(e.message || "导出失败");
      }
    }

    loadSettings();
    refreshCreatorSuggestions();
