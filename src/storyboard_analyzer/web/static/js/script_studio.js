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
      initScriptAssistant();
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

    // ========================================================================
    // Step 5: AI 拍摄策划助手（Copilot 对话 + 双层预设管理 + 一键回填表单）
    // ========================================================================
    const SS_ASSISTANT_STORAGE_KEY = "framemind_ss_assistant_sessions_v1";
    const SS_ASSISTANT_MAX_SESSIONS = 8;

    let ssAssistantInitialized = false;
    let ssAssistantPresets = [];
    let ssAssistantActivePresetId = "travel_vlog";
    let ssAssistantSessions = [];
    let ssAssistantCurrentSessionId = "";
    let ssAssistantAbortController = null;
    let ssAssistantDraftRegistry = {};

    const SS_TOD_LABELS = {
      any: "任意时段",
      morning: "清晨",
      afternoon: "午后",
      golden_hour: "黄金时刻",
      night: "夜景/蓝调",
    };

    const SS_CREW_LABELS = {
      solo_selfie: "单人自拍",
      two_person: "双人互拍",
      team: "小型团队",
    };

    function initScriptAssistant() {
      if (!ssAssistantInitialized) {
        ssAssistantInitialized = true;
        _loadAssistantSessionsFromStorage();
        if (!ssAssistantCurrentSessionId) {
          startNewScriptAssistantSession(false);
        } else {
          renderScriptAssistantSessionsSelect();
          renderScriptAssistantMessages();
        }
      }
      loadScriptAssistantPresets();
    }

    function _loadAssistantSessionsFromStorage() {
      try {
        const raw = localStorage.getItem(SS_ASSISTANT_STORAGE_KEY);
        const parsed = raw ? JSON.parse(raw) : [];
        if (Array.isArray(parsed) && parsed.length) {
          ssAssistantSessions = parsed.slice(0, SS_ASSISTANT_MAX_SESSIONS);
          ssAssistantCurrentSessionId = ssAssistantSessions[0].id || "";
          ssAssistantActivePresetId = ssAssistantSessions[0].presetId || "travel_vlog";
        }
      } catch (e) {
        ssAssistantSessions = [];
      }
    }

    function _saveAssistantSessionsToStorage() {
      try {
        localStorage.setItem(
          SS_ASSISTANT_STORAGE_KEY,
          JSON.stringify(ssAssistantSessions.slice(0, SS_ASSISTANT_MAX_SESSIONS))
        );
      } catch (e) {
        // 忽略本地存储空间不足等异常
      }
    }

    function _getCurrentAssistantSession() {
      return ssAssistantSessions.find(s => s.id === ssAssistantCurrentSessionId) || null;
    }

    function startNewScriptAssistantSession(notify = true) {
      if (ssAssistantAbortController) {
        stopScriptAssistantStream();
      }
      const id = `sess_${Date.now()}`;
      const newSession = {
        id,
        title: "新策划对话",
        presetId: ssAssistantActivePresetId || "travel_vlog",
        messages: [],
        updatedAt: Date.now(),
      };
      // 如果当前会话完全为空，直接复用避免产生一堆空会话
      const cur = _getCurrentAssistantSession();
      if (cur && cur.messages.length === 0) {
        cur.presetId = ssAssistantActivePresetId || "travel_vlog";
        cur.updatedAt = Date.now();
        renderScriptAssistantSessionsSelect();
        renderScriptAssistantMessages();
        if (notify) showToast("已在全新对话中，可直接输入新选题");
        return;
      }
      ssAssistantSessions.unshift(newSession);
      if (ssAssistantSessions.length > SS_ASSISTANT_MAX_SESSIONS) {
        ssAssistantSessions = ssAssistantSessions.slice(0, SS_ASSISTANT_MAX_SESSIONS);
      }
      ssAssistantCurrentSessionId = id;
      _saveAssistantSessionsToStorage();
      renderScriptAssistantSessionsSelect();
      renderScriptAssistantMessages();
      if (notify) showToast("已开启新对话（上下文已重置）");
    }

    // --- 自定义轻量下拉菜单控制 ---
    function closeAllScriptDropdowns() {
      document.querySelectorAll(".ss-dropdown.open").forEach(el => el.classList.remove("open"));
    }

    function toggleScriptDropdown(dropdownId, event) {
      if (event) event.stopPropagation();
      const target = document.getElementById(dropdownId);
      if (!target) return;
      const willOpen = !target.classList.contains("open");
      closeAllScriptDropdowns();
      if (willOpen) target.classList.add("open");
    }

    document.addEventListener("click", () => closeAllScriptDropdowns());
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeAllScriptDropdowns();
    });

    function switchScriptAssistantSession(sessionId) {
      closeAllScriptDropdowns();
      if (!sessionId) return;
      if (ssAssistantAbortController) stopScriptAssistantStream();
      const target = ssAssistantSessions.find(s => s.id === sessionId);
      if (!target) return;
      ssAssistantCurrentSessionId = target.id;
      if (target.presetId && ssAssistantPresets.some(p => p.id === target.presetId)) {
        ssAssistantActivePresetId = target.presetId;
        renderScriptAssistantPresetDropdown();
      }
      renderScriptAssistantSessionsSelect();
      renderScriptAssistantMessages();
    }

    function renderScriptAssistantSessionsSelect() {
      const labelEl = document.getElementById("ssSessionDropdownLabel");
      const menuEl = document.getElementById("ssSessionDropdownMenu");
      if (!labelEl || !menuEl) return;
      const current = _getCurrentAssistantSession();
      if (current) {
        const cnt = current.messages ? Math.floor(current.messages.length / 2) : 0;
        labelEl.textContent = cnt > 0 ? `${current.title} (${cnt}轮)` : current.title;
      } else {
        labelEl.textContent = "新策划对话";
      }
      menuEl.innerHTML = ssAssistantSessions.map(s => {
        const count = s.messages ? Math.floor(s.messages.length / 2) : 0;
        const active = s.id === ssAssistantCurrentSessionId;
        return `
          <button type="button" class="ss-dropdown-item ${active ? "active" : ""}"
            onclick="switchScriptAssistantSession('${escHtml(s.id)}')">
            <div class="ss-dropdown-item-main">
              <div class="ss-dropdown-item-title">${escHtml(s.title)}</div>
              <div class="ss-dropdown-item-desc">${count > 0 ? `共 ${count} 轮对话` : "空白新对话"}</div>
            </div>
            ${active ? '<span class="ss-dropdown-check">✓</span>' : ""}
          </button>
        `;
      }).join("");
    }

    function renderScriptAssistantPresetDropdown() {
      const labelEl = document.getElementById("ssPresetDropdownLabel");
      const menuEl = document.getElementById("ssPresetDropdownMenu");
      if (!labelEl || !menuEl) return;
      const activePreset = ssAssistantPresets.find(p => p.id === ssAssistantActivePresetId) || ssAssistantPresets[0];
      if (activePreset) {
        labelEl.textContent = activePreset.name + (activePreset.builtin ? "" : " · 自定义");
      }
      menuEl.innerHTML = ssAssistantPresets.map(p => {
        const active = p.id === ssAssistantActivePresetId;
        const badge = p.builtin ? "" : " <span style='color:var(--accent);font-size:10.5px;'>自定义</span>";
        return `
          <button type="button" class="ss-dropdown-item ${active ? "active" : ""}"
            onclick="selectScriptAssistantPreset('${escHtml(p.id)}')">
            <div class="ss-dropdown-item-main">
              <div class="ss-dropdown-item-title">${escHtml(p.name)}${badge}</div>
              ${p.description ? `<div class="ss-dropdown-item-desc">${escHtml(p.description)}</div>` : ""}
            </div>
            ${active ? '<span class="ss-dropdown-check">✓</span>' : ""}
          </button>
        `;
      }).join("") + `
        <div style="border-top:1px solid var(--border); margin:3px 0;"></div>
        <button type="button" class="ss-dropdown-item"
          onclick="closeAllScriptDropdowns(); openSettingsModal('prompts');">
          <div class="ss-dropdown-item-main">
            <div class="ss-dropdown-item-title" style="color:var(--ink-muted); font-weight:400; font-size:12px;">在系统设置中管理预设 →</div>
          </div>
        </button>
      `;
    }

    async function loadScriptAssistantPresets() {
      try {
        const res = await fetch("/api/script/assistant/presets");
        if (!res.ok) return;
        ssAssistantPresets = await res.json();
        if (!ssAssistantPresets.some(p => p.id === ssAssistantActivePresetId) && ssAssistantPresets.length) {
          ssAssistantActivePresetId = ssAssistantPresets[0].id;
        }
        renderScriptAssistantPresetDropdown();
      } catch (e) {
        // 静默忽略，不阻塞主界面
      }
    }

    function selectScriptAssistantPreset(presetId) {
      closeAllScriptDropdowns();
      if (!presetId || presetId === ssAssistantActivePresetId) return;
      ssAssistantActivePresetId = presetId;
      const cur = _getCurrentAssistantSession();
      if (cur) {
        cur.presetId = ssAssistantActivePresetId;
        _saveAssistantSessionsToStorage();
      }
      renderScriptAssistantPresetDropdown();
      const preset = ssAssistantPresets.find(p => p.id === ssAssistantActivePresetId);
      if (preset) {
        showToast(`已切换角色预设：${preset.name}`);
      }
    }

    // --- 统一设置中心「提示词预设」分区逻辑 ---
    async function loadSettingsPromptsPane() {
      await loadScriptAssistantPresets();
      renderScriptPresetModalList();
      const active = ssAssistantPresets.find(p => p.id === ssAssistantActivePresetId) || ssAssistantPresets[0];
      if (active) selectScriptPresetForEdit(active.id);
      loadStudioMasterPrompt();
    }

    function switchSettingsPromptSubTab(sub = "assistant") {
      const target = ["assistant", "studio", "drama_writer"].includes(sub) ? sub : "assistant";
      const panels = {
        assistant: {
          pane: document.getElementById("settingsPromptSubAssistant"),
          btn: document.getElementById("promptSubTabAssistant"),
        },
        studio: {
          pane: document.getElementById("settingsPromptSubStudio"),
          btn: document.getElementById("promptSubTabStudio"),
        },
        drama_writer: {
          pane: document.getElementById("settingsPromptSubDramaWriter"),
          btn: document.getElementById("promptSubTabDramaWriter"),
        },
      };
      Object.entries(panels).forEach(([key, item]) => {
        const active = key === target;
        if (item.pane) item.pane.style.display = active ? "block" : "none";
        if (item.btn) {
          item.btn.style.borderColor = active ? "var(--accent)" : "transparent";
          item.btn.style.color = active ? "var(--ink)" : "var(--ink-muted)";
        }
      });
      if (target === "studio") loadStudioMasterPrompt();
      if (target === "drama_writer" && typeof loadDramaWriterPresetsForSettings === "function") {
        loadDramaWriterPresetsForSettings();
      }
    }

    async function loadStudioMasterPrompt() {
      const editor = document.getElementById("studioPromptEditor");
      const badge = document.getElementById("studioPromptBadge");
      if (!editor) return;
      try {
        const res = await fetch("/api/script/studio-prompt");
        if (!res.ok) return;
        const data = await res.json();
        editor.value = data.content || "";
        if (badge) {
          badge.textContent = data.is_custom ? "已自定义" : "出厂默认";
          badge.style.color = data.is_custom ? "var(--accent)" : "var(--ink-muted)";
        }
      } catch (e) {
        // 静默忽略
      }
    }

    async function saveStudioMasterPrompt() {
      const editor = document.getElementById("studioPromptEditor");
      if (!editor) return;
      const content = editor.value.trim();
      if (content.length < 20) return showToast("提示词内容过短，请至少输入 20 个字符");
      try {
        const res = await fetch("/api/script/studio-prompt", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ content }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "保存失败");
        await loadStudioMasterPrompt();
        showToast("已保存实拍手册主提示词，下次生成即生效");
      } catch (e) {
        showToast(e.message || "保存失败");
      }
    }

    async function resetStudioMasterPrompt() {
      const ok = await showConfirmDialog(
        "恢复出厂默认提示词",
        "确定将「一键生成实拍手册」的导演级主提示词恢复为出厂默认版本吗？"
      );
      if (!ok) return;
      try {
        const res = await fetch("/api/script/studio-prompt", { method: "DELETE" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "恢复失败");
        await loadStudioMasterPrompt();
        showToast("已恢复出厂默认实拍手册主提示词");
      } catch (e) {
        showToast(e.message || "恢复失败");
      }
    }

    function renderScriptPresetModalList(selectedId = "") {
      const list = document.getElementById("ssPresetModalList");
      if (!list) return;
      const curId = selectedId || document.getElementById("ssPresetEditId").value;
      list.innerHTML = ssAssistantPresets.map(p => {
        const activeStyle = p.id === curId
          ? "border-color:var(--accent); background:color-mix(in srgb, var(--accent) 10%, var(--surface));"
          : "";
        return `
          <button type="button" class="style-option" style="padding:8px 10px; ${activeStyle}"
            onclick="selectScriptPresetForEdit('${escHtml(p.id)}')">
            <div class="style-option-name" style="font-size:12.5px;">${escHtml(p.name)}${p.builtin ? "" : " <span style='color:var(--accent);font-size:11px;'>自定义</span>"}</div>
            <div class="style-option-desc" style="font-size:11px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escHtml(p.description || "无简介")}</div>
          </button>
        `;
      }).join("");
    }

    function selectScriptPresetForEdit(presetId) {
      const p = ssAssistantPresets.find(item => item.id === presetId);
      if (!p) return;
      document.getElementById("ssPresetEditId").value = p.id;
      document.getElementById("ssPresetEditName").value = p.name || "";
      document.getElementById("ssPresetEditDesc").value = p.description || "";
      document.getElementById("ssPresetEditPrompt").value = p.system_prompt || "";
      const delBtn = document.getElementById("ssPresetDeleteBtn");
      if (delBtn) {
        delBtn.style.display = "inline-flex";
        delBtn.textContent = p.builtin ? "恢复默认提示词" : "删除预设";
      }
      renderScriptPresetModalList(p.id);
    }

    function createNewScriptPresetDraft() {
      document.getElementById("ssPresetEditId").value = "";
      document.getElementById("ssPresetEditName").value = "";
      document.getElementById("ssPresetEditDesc").value = "";
      document.getElementById("ssPresetEditPrompt").value = "";
      const delBtn = document.getElementById("ssPresetDeleteBtn");
      if (delBtn) delBtn.style.display = "none";
      renderScriptPresetModalList("__new__");
      document.getElementById("ssPresetEditName").focus();
    }

    async function saveCurrentScriptPreset() {
      const id = document.getElementById("ssPresetEditId").value.trim();
      const name = document.getElementById("ssPresetEditName").value.trim();
      const description = document.getElementById("ssPresetEditDesc").value.trim();
      const system_prompt = document.getElementById("ssPresetEditPrompt").value.trim();
      if (!name) return showToast("请填写预设名称");
      if (system_prompt.length < 5) return showToast("系统提示词内容过短，请至少输入 5 个字符");

      try {
        const res = await fetch("/api/script/assistant/presets", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id, name, description, system_prompt }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "保存预设失败");
        ssAssistantPresets = data.presets || [];
        ssAssistantActivePresetId = data.preset.id;
        await loadScriptAssistantPresets();
        selectScriptPresetForEdit(data.preset.id);
        showToast(`已保存预设「${data.preset.name}」`);
      } catch (e) {
        showToast(e.message || "保存预设失败");
      }
    }

    async function deleteCurrentScriptPreset() {
      const id = document.getElementById("ssPresetEditId").value.trim();
      if (!id) return;
      const p = ssAssistantPresets.find(item => item.id === id);
      const isBuiltin = p ? p.builtin : false;
      const ok = await showConfirmDialog(
        isBuiltin ? "恢复内置预设" : "删除自定义预设",
        isBuiltin
          ? `确定将内置预设「${p.name}」恢复为出厂默认提示词吗？`
          : `确定删除自定义预设「${p ? p.name : id}」吗？此操作不可撤销。`
      );
      if (!ok) return;

      try {
        const res = await fetch(`/api/script/assistant/presets/${encodeURIComponent(id)}`, {
          method: "DELETE",
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "操作失败");
        ssAssistantPresets = data.presets || [];
        await loadScriptAssistantPresets();
        const next = ssAssistantPresets.find(item => item.id === id) || ssAssistantPresets[0];
        if (next) selectScriptPresetForEdit(next.id);
        showToast(data.action === "reset" ? "已恢复出厂默认提示词" : "已删除自定义预设");
      } catch (e) {
        showToast(e.message || "删除预设失败");
      }
    }

    // --- 解析 framemind_draft 结构化草案 ---
    function _extractAssistantDraft(rawText) {
      const regex = /```framemind_draft\s*([\s\S]*?)```/i;
      const match = rawText.match(regex);
      if (!match) {
        return { cleanText: rawText, draft: null };
      }
      const cleanText = rawText.replace(regex, "").trim();
      try {
        const parsed = JSON.parse(match[1].trim());
        if (parsed && typeof parsed === "object") {
          return { cleanText, draft: parsed };
        }
      } catch (e) {
        // 流式输出尚未闭合或 JSON 不合法时暂不渲染预览卡
      }
      return { cleanText, draft: null };
    }

    function _renderDraftCardHtml(draft, draftKey) {
      const locs = Array.isArray(draft.locations) ? draft.locations : [];
      const prod = draft.production && typeof draft.production === "object" ? draft.production : {};
      const gearText = Array.isArray(prod.gear) && prod.gear.length ? prod.gear.join(", ") : "默认器材";
      const crewText = SS_CREW_LABELS[prod.crew_mode] || "单人自拍";
      const locHtml = locs.map((l, idx) => {
        const tod = SS_TOD_LABELS[l.time_of_day] || "任意时段";
        return `
          <div class="ss-draft-loc-item">
            <b>${idx + 1}. ${escHtml(l.name || "未命名地点")}</b>
            <span style="color:var(--accent); margin-left:6px;">${escHtml(tod)}</span>
            <span style="color:var(--ink-muted); margin-left:6px;">权重 ${l.duration_weight || 1.0}</span>
            ${l.must_shoot_notes ? `<div style="color:var(--ink-muted); margin-top:2px;">必拍：${escHtml(l.must_shoot_notes)}</div>` : ""}
          </div>
        `;
      }).join("");

      return `
        <div class="ss-draft-card">
          <div class="ss-draft-card-title">
            <span>拟回填拍摄方案</span>
            <span style="font-size:11.5px; font-weight:400; color:var(--ink-muted);">${draft.target_duration_sec || 180} 秒 · ${escHtml(crewText)}</span>
          </div>
          <div style="margin-bottom:4px; color:var(--ink);"><b>主题：</b>${escHtml(draft.topic || "未命名主题")}</div>
          <div style="font-size:11.5px; color:var(--ink-muted); margin-bottom:6px;"><b>器材：</b>${escHtml(gearText)}</div>
          <div class="ss-draft-loc-list">${locHtml}</div>
          <div style="display:flex; gap:8px; flex-wrap:wrap;">
            <button type="button" class="primary-btn" style="padding:5px 11px; font-size:12px;"
              onclick="applyAssistantDraftToForm('${draftKey}', 'replace')">覆盖填入左侧表单</button>
            <button type="button" class="ghost-btn" style="padding:5px 10px; font-size:12px;"
              onclick="applyAssistantDraftToForm('${draftKey}', 'append')">仅追加新地点</button>
          </div>
        </div>
      `;
    }

    function _flashField(el) {
      if (!el) return;
      el.classList.remove("ss-field-flash");
      void el.offsetWidth;
      el.classList.add("ss-field-flash");
    }

    function applyAssistantDraftToForm(draftKey, mode = "replace") {
      const draft = ssAssistantDraftRegistry[draftKey];
      if (!draft) return showToast("未找到可回填的方案数据");

      const container = document.getElementById("ssLocationsContainer");
      const locs = Array.isArray(draft.locations) ? draft.locations : [];

      if (mode === "append") {
        const existingNames = new Set(
          Array.from(container.querySelectorAll(".ss-loc-name"))
            .map(el => el.value.trim())
            .filter(Boolean)
        );
        let added = 0;
        locs.forEach(l => {
          const name = String(l.name || "").trim();
          if (!name || existingNames.has(name)) return;
          addScriptLocationRow({
            name,
            time_of_day: l.time_of_day || "any",
            duration_weight: l.duration_weight || 1.0,
            must_shoot_notes: l.must_shoot_notes || "",
          });
          added += 1;
        });
        _flashField(container);
        showToast(added > 0 ? `已追加 ${added} 个新地点到左侧白名单` : "草案中的地点均已在左侧白名单中");
        return;
      }

      // 覆盖填入模式
      if (draft.topic) {
        const el = document.getElementById("ssTopicInput");
        el.value = draft.topic;
        _flashField(el);
      }
      if (draft.target_duration_sec) {
        const el = document.getElementById("ssDurationInput");
        el.value = String(draft.target_duration_sec);
        _flashField(el);
      }
      if (locs.length) {
        container.innerHTML = "";
        locs.forEach(l => {
          addScriptLocationRow({
            name: l.name || "",
            time_of_day: l.time_of_day || "any",
            duration_weight: l.duration_weight || 1.0,
            must_shoot_notes: l.must_shoot_notes || "",
          });
        });
        _flashField(container);
      }
      const prod = draft.production && typeof draft.production === "object" ? draft.production : {};
      if (prod.crew_mode && SS_CREW_LABELS[prod.crew_mode]) {
        const el = document.getElementById("ssCrewSelect");
        el.value = prod.crew_mode;
        _flashField(el);
      }
      if (Array.isArray(prod.gear) && prod.gear.length) {
        const el = document.getElementById("ssGearInput");
        el.value = prod.gear.join(", ");
        _flashField(el);
      }
      if (typeof prod.on_camera_talking === "boolean") {
        document.getElementById("ssTalkingCheck").checked = prod.on_camera_talking;
      }
      if (typeof prod.weather_forecast === "string") {
        document.getElementById("ssWeatherInput").value = prod.weather_forecast;
      }
      if (Array.isArray(prod.forbidden_elements)) {
        document.getElementById("ssForbiddenInput").value = prod.forbidden_elements.join(", ");
      }
      if (typeof updateScriptAdvancedSummary === "function") {
        updateScriptAdvancedSummary();
      }
      showToast("已将策划方案一键填入左侧表单，微调后即可生成实拍手册");
    }

    function renderScriptAssistantMessages() {
      const box = document.getElementById("ssAssistantMessages");
      const warn = document.getElementById("ssAssistantContextWarn");
      if (!box) return;
      const session = _getCurrentAssistantSession();
      const msgs = session ? session.messages : [];

      if (warn) {
        warn.style.display = msgs.length >= 20 ? "block" : "none";
      }

      if (!msgs.length) {
        box.innerHTML = `
          <div style="font-size:12.5px; color:var(--ink-muted); line-height:1.7;">
            👋 告诉我你接下来想去哪旅游、或想拍什么题材。我会通过 1~2 轮简短沟通帮你收敛机位、光影时段与必拍元素，确认后可<b>一键回填左侧表单</b>。
          </div>
          <div style="display:flex; flex-direction:column; gap:6px; margin-top:4px;">
            <button type="button" class="ss-quick-chip" onclick="useScriptAssistantQuickPrompt('下周末想去京都玩 2 天，一个人带 Pocket 3，想拍 3 分钟治愈系 Vlog，帮我规划几个不拥挤的机位')">
              ✈️ 周末城市 Vlog 规划（单人 + Pocket 3）
            </button>
            <button type="button" class="ss-quick-chip" onclick="useScriptAssistantQuickPrompt('我想拍一期成都本地老巷子美食探店，大概 2 分钟，需要真人出镜口播，帮我策划拍摄点位和必拍特写')">
              🍜 探店 / 美食拍摄筹备（含口播与特写）
            </button>
            <button type="button" class="ss-quick-chip" onclick="useScriptAssistantQuickPrompt('周末准备去郊外徒步拍日落，双人互拍，有手机和微单，帮我规划拍摄时段和必拍空镜')">
              ⛰️ 户外轻装日落拍摄（双人互拍）
            </button>
          </div>
        `;
        return;
      }

      ssAssistantDraftRegistry = {};
      box.innerHTML = msgs.map((m, idx) => {
        if (m.role === "user") {
          return `
            <div class="ss-msg ss-msg-user">
              <div class="ss-bubble">${escHtml(m.content).replace(/\n/g, "<br/>")}</div>
            </div>
          `;
        }
        const { cleanText, draft } = _extractAssistantDraft(m.content || "");
        const rendered = cleanText ? renderMarkdownToHtml(cleanText) : "<span style='color:var(--ink-muted);'>思考中…</span>";
        let draftHtml = "";
        if (draft) {
          const key = `draft_${idx}`;
          ssAssistantDraftRegistry[key] = draft;
          draftHtml = _renderDraftCardHtml(draft, key);
        }
        return `
          <div class="ss-msg ss-msg-assistant">
            <div class="ss-bubble">${rendered}</div>
            ${draftHtml}
          </div>
        `;
      }).join("");
      box.scrollTop = box.scrollHeight;
    }

    function useScriptAssistantQuickPrompt(text) {
      const input = document.getElementById("ssAssistantInput");
      if (!input) return;
      input.value = text;
      sendScriptAssistantMessage();
    }

    function handleScriptAssistantKeydown(event) {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendScriptAssistantMessage();
      }
    }

    function _collectWorkspaceContextSnapshot() {
      const selVal = document.getElementById("ssCreatorSelect")?.value || "";
      const creatorName = (selVal === "__custom__"
        ? (document.getElementById("ssCreatorInput")?.value || "")
        : selVal).trim();
      const bible = (document.getElementById("ssBibleInput")?.value || "").trim();
      const topic = (document.getElementById("ssTopicInput")?.value || "").trim();
      const targetDuration = parseInt(document.getElementById("ssDurationInput")?.value || "180", 10) || 180;
      const locations = Array.from(document.querySelectorAll("#ssLocationsContainer .ss-loc-row"))
        .map(row => ({ name: row.querySelector(".ss-loc-name")?.value.trim() || "" }))
        .filter(l => l.name);
      return {
        creator_name: creatorName,
        style_bible_markdown: bible,
        topic,
        target_duration_sec: targetDuration,
        locations,
      };
    }

    function stopScriptAssistantStream() {
      if (ssAssistantAbortController) {
        ssAssistantAbortController.abort();
        ssAssistantAbortController = null;
      }
      const sendBtn = document.getElementById("ssAssistantSendBtn");
      const stopBtn = document.getElementById("ssAssistantStopBtn");
      if (sendBtn) sendBtn.disabled = false;
      if (stopBtn) stopBtn.style.display = "none";
      const status = document.getElementById("ssAssistantStatus");
      if (status) status.textContent = "已停止生成";
    }

    async function sendScriptAssistantMessage() {
      const input = document.getElementById("ssAssistantInput");
      if (!input) return;
      const text = input.value.trim();
      if (!text) return;

      if (typeof ensureLlmConfigured === "function") {
        const ready = await ensureLlmConfigured("使用「AI 拍摄策划助手」对话前，请先配置大模型 API Key。");
        if (!ready) return;
      }

      const session = _getCurrentAssistantSession();
      if (!session) {
        startNewScriptAssistantSession(false);
      }
      const curSession = _getCurrentAssistantSession();
      if (curSession.messages.length === 0) {
        curSession.title = text.slice(0, 14) + (text.length > 14 ? "…" : "");
      }
      curSession.messages.push({ role: "user", content: text });
      const assistantMsg = { role: "assistant", content: "" };
      curSession.messages.push(assistantMsg);
      curSession.updatedAt = Date.now();
      input.value = "";

      renderScriptAssistantSessionsSelect();
      renderScriptAssistantMessages();

      const sendBtn = document.getElementById("ssAssistantSendBtn");
      const stopBtn = document.getElementById("ssAssistantStopBtn");
      const status = document.getElementById("ssAssistantStatus");
      if (sendBtn) sendBtn.disabled = true;
      if (stopBtn) stopBtn.style.display = "inline-flex";
      if (status) status.textContent = "正在思考策划建议…";

      ssAssistantAbortController = new AbortController();
      const includeCtx = Boolean(document.getElementById("ssAssistantContextCheck")?.checked);

      try {
        const res = await fetch("/api/script/assistant/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: ssAssistantAbortController.signal,
          body: JSON.stringify({
            preset_id: ssAssistantActivePresetId,
            messages: curSession.messages.slice(0, -1),
            include_workspace_context: includeCtx,
            workspace_context: includeCtx ? _collectWorkspaceContextSnapshot() : {},
          }),
        });
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || `请求失败（HTTP ${res.status}）`);
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";
        let eventName = "";

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() || "";

          for (const rawLine of lines) {
            const line = rawLine.trim();
            if (!line) {
              eventName = "";
              continue;
            }
            if (line.startsWith("event:")) {
              eventName = line.slice(6).trim();
            } else if (line.startsWith("data:")) {
              const payloadStr = line.slice(5).trim();
              try {
                const payload = JSON.parse(payloadStr);
                if (eventName === "delta" && payload.content) {
                  assistantMsg.content += payload.content;
                  renderScriptAssistantMessages();
                } else if (eventName === "error") {
                  throw new Error(payload.message || "对话出错");
                }
              } catch (parseErr) {
                if (eventName === "error") throw parseErr;
              }
            }
          }
        }
        _saveAssistantSessionsToStorage();
        if (status) status.textContent = "确认方案后可一键回填左侧表单";
      } catch (e) {
        if (e.name !== "AbortError") {
          assistantMsg.content = assistantMsg.content || `⚠️ ${e.message || "请求失败"}`;
          renderScriptAssistantMessages();
          showToast(e.message || "策划助手请求失败");
          if (status) status.textContent = "请求异常，请检查设置后重试";
        }
      } finally {
        ssAssistantAbortController = null;
        if (sendBtn) sendBtn.disabled = false;
        if (stopBtn) stopBtn.style.display = "none";
      }
    }

    loadSettings();
    refreshCreatorSuggestions();
