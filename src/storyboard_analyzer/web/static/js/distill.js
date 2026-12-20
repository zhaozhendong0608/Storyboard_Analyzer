    document.querySelectorAll("#distillModeGrid .style-option").forEach(btn => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#distillModeGrid .style-option").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        selectedDistillMode = btn.dataset.mode;
      });
    });

    let allDistillReports = [];
    let activeDistillCreator = "ALL";
    let activeDistillTag = "ALL";
    let selectedDistillFiles = new Set();

    function getFilteredDistillReports() {
      const kw = (document.getElementById("distillReportSearch")?.value || "").trim().toLowerCase();
      return allDistillReports.filter(r => {
        const c = r.creator || "";
        const matchCreator =
          activeDistillCreator === "ALL" ||
          (activeDistillCreator === "__UNCLASSIFIED__" ? !c : c === activeDistillCreator);
        const matchTag =
          activeDistillTag === "ALL" || (Array.isArray(r.tags) && r.tags.includes(activeDistillTag));
        const matchKw = !kw || [r.title, c, ...(r.tags || [])].join(" ").toLowerCase().includes(kw);
        return matchCreator && matchTag && matchKw;
      });
    }

    /** 实时更新「已选 X 份」徽标 */
    function updateDistillSelectedBadge() {
      const badge = document.getElementById("distillSelectedBadge");
      if (badge) badge.textContent = `已选 ${selectedDistillFiles.size} 份`;
    }

    /** 清空全局所有已选报告（避免跨博主筛选时误混） */
    function clearAllDistillSelection() {
      selectedDistillFiles.clear();
      renderDistillFilterAndList();
      updateDistillEstimate();
    }

    // 补充要求框按 Enter 直接开始深度蒸馏
    const customInstEl = document.getElementById("customInstructionInput");
    if (customInstEl) {
      customInstEl.addEventListener("keydown", e => {
        if (e.key === "Enter" && !e.isComposing) {
          e.preventDefault();
          const btn = document.getElementById("distillBtn");
          if (btn && !btn.disabled) runDistill();
        }
      });
    }

    function setDistillCreatorFilter(creatorVal) {
      activeDistillCreator = creatorVal;
      const creatorInput = document.getElementById("creatorNameInput");
      if (creatorInput) {
        if (creatorVal !== "ALL" && creatorVal !== "__UNCLASSIFIED__") {
          creatorInput.value = creatorVal;
        } else if (creatorVal === "ALL") {
          creatorInput.value = "";
        }
      }
      renderDistillFilterAndList();
    }

    function setDistillTagFilter(tagVal) {
      activeDistillTag = activeDistillTag === tagVal ? "ALL" : tagVal;
      renderDistillFilterAndList();
    }

    function toggleDistillReportSelection(filename, checked, checkboxEl) {
      if (checked) selectedDistillFiles.add(filename);
      else selectedDistillFiles.delete(filename);
      if (checkboxEl && checkboxEl.closest(".distill-report-row")) {
        checkboxEl.closest(".distill-report-row").classList.toggle("checked", Boolean(checked));
      }
      updateDistillSelectedBadge();
      updateDistillEstimate();
    }

    function selectAllFilteredDistill(selectAll) {
      const filtered = getFilteredDistillReports();
      if (selectAll) {
        filtered.forEach(r => selectedDistillFiles.add(r.filename));
      } else {
        filtered.forEach(r => selectedDistillFiles.delete(r.filename));
      }
      renderDistillFilterAndList();
      updateDistillEstimate();
    }

    function renderDistillFilterAndList() {
      const creatorPillsEl = document.getElementById("distillCreatorPills");
      const tagPillsEl = document.getElementById("distillTagPills");
      const container = document.getElementById("distillReportChecklist");

      if (!allDistillReports.length) {
        creatorPillsEl.innerHTML = "";
        tagPillsEl.style.display = "none";
        container.innerHTML = `<div style="font-size:13px; color:var(--ink-muted);">暂无已渲染的分镜报告，请先在「3. 分镜报告」中生成至少一份报告。</div>`;
        return;
      }

      // Build creator counts
      const creatorCounts = new Map();
      let unclassifiedCount = 0;
      const tagCounts = new Map();
      allDistillReports.forEach(r => {
        if (r.creator) {
          creatorCounts.set(r.creator, (creatorCounts.get(r.creator) || 0) + 1);
        } else {
          unclassifiedCount++;
        }
        (r.tags || []).forEach(t => tagCounts.set(t, (tagCounts.get(t) || 0) + 1));
      });

      const creatorBtns = [
        `<button type="button" class="filter-pill ${activeDistillCreator === "ALL" ? "active" : ""}" onclick="setDistillCreatorFilter('ALL')">全部 (${allDistillReports.length})</button>`,
      ];
      Array.from(creatorCounts.entries()).sort((a, b) => b[1] - a[1]).forEach(([c, cnt]) => {
        creatorBtns.push(
          `<button type="button" class="filter-pill ${activeDistillCreator === c ? "active" : ""}" onclick="setDistillCreatorFilter(decodeURIComponent('${encodeURIComponent(c)}'))">@${escHtml(c)} (${cnt})</button>`
        );
      });
      if (unclassifiedCount > 0) {
        creatorBtns.push(
          `<button type="button" class="filter-pill ${activeDistillCreator === "__UNCLASSIFIED__" ? "active" : ""}" onclick="setDistillCreatorFilter('__UNCLASSIFIED__')">未分类 (${unclassifiedCount})</button>`
        );
      }
      creatorPillsEl.innerHTML = creatorBtns.join("");

      if (tagCounts.size > 0) {
        tagPillsEl.style.display = "flex";
        tagPillsEl.innerHTML = Array.from(tagCounts.entries())
          .sort((a, b) => b[1] - a[1])
          .map(([t, cnt]) => `<button type="button" class="filter-pill ${activeDistillTag === t ? "active" : ""}" onclick="setDistillTagFilter(decodeURIComponent('${encodeURIComponent(t)}'))">#${escHtml(t)} (${cnt})</button>`)
          .join("");
      } else {
        tagPillsEl.style.display = "none";
        tagPillsEl.innerHTML = "";
      }

      const filtered = getFilteredDistillReports();
      if (!filtered.length) {
        container.innerHTML = `<div style="font-size:13px; color:var(--ink-muted); padding:8px 0;">当前筛选条件下暂无匹配的分镜报告。</div>`;
        return;
      }

      container.innerHTML = filtered.map(r => {
        const isChecked = selectedDistillFiles.has(r.filename);
        const encFile = encodeURIComponent(r.filename);
        const creatorBadge = r.creator ? `<span class="meta-creator-badge">@${escHtml(r.creator)}</span>` : "";
        const tagBadges = (r.tags || []).map(t => `<span class="meta-tag-badge">#${escHtml(t)}</span>`).join("");
        return `
          <label class="checkbox-label distill-report-row ${isChecked ? "checked" : ""}">
            <input type="checkbox" class="distill-report-cb" value="${escHtml(r.filename)}" ${isChecked ? "checked" : ""} onchange="toggleDistillReportSelection(decodeURIComponent('${encFile}'), this.checked, this)" />
            <span style="font-weight:500;">${escHtml(r.title)}</span>
            ${creatorBadge}
            ${tagBadges}
            <span class="mono" style="margin-left:auto; font-size:12px; color:var(--ink-muted);">${r.total_shots} 镜 · ${formatMs(r.duration_ms)}</span>
          </label>
        `;
      }).join("");
      updateDistillSelectedBadge();
    }

    async function loadDistillReportList() {
      const res = await fetch("/api/reports");
      allDistillReports = await res.json();
      const validSet = new Set(allDistillReports.map(r => r.filename));
      selectedDistillFiles = new Set(Array.from(selectedDistillFiles).filter(f => validSet.has(f)));
      if (selectedDistillFiles.size === 0 && allDistillReports.length > 0) {
        selectedDistillFiles.add(allDistillReports[0].filename);
      }
      renderDistillFilterAndList();
      updateDistillEstimate();
    }

    async function updateDistillEstimate() {
      const status = document.getElementById("distillStatus");
      const checked = Array.from(selectedDistillFiles);
      if (!checked.length) {
        status.style.color = "var(--ink-muted)";
        status.textContent = "请勾选至少 1 份分镜报告";
        return;
      }
      try {
        const res = await fetch("/api/analyze/distill/estimate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            report_filenames: checked,
            mode: selectedDistillMode,
            creator_name: document.getElementById("creatorNameInput").value,
            custom_instruction: document.getElementById("customInstructionInput").value,
          }),
        });
        if (!res.ok) return;
        const est = await res.json();
        if (est.warning) {
          status.style.color = "#e5a00d";
          status.textContent = `⚠️ ${est.warning_message}`;
        } else {
          status.style.color = "var(--ink-muted)";
          status.textContent = `已选 ${est.report_count} 份报告 · 约 ${est.total_chars.toLocaleString()} 字符（~${est.estimated_tokens.toLocaleString()} tokens）`;
        }
      } catch (_) {}
    }

    async function runDistill() {
      const checked = Array.from(selectedDistillFiles);
      if (!checked.length) {
        showToast("请至少勾选 1 份分镜报告");
        return;
      }
      if (typeof ensureLlmConfigured === "function" && !(await ensureLlmConfigured())) {
        return;
      }
      const btn = document.getElementById("distillBtn");
      const status = document.getElementById("distillStatus");
      const resultBox = document.getElementById("distillResultBox");
      const resultTitle = document.getElementById("distillResultTitle");
      const resultBody = document.getElementById("distillResultBody");
      btn.disabled = true;
      status.style.color = "var(--ink-muted)";
      status.textContent = `正在连接大模型流式分析 ${checked.length} 份报告...`;
      if (resultBox) {
        resultBox.style.display = "block";
        if (resultTitle) resultTitle.textContent = "正在流式蒸馏中…";
        if (resultBody) resultBody.innerHTML = `<div style="color:var(--ink-muted); font-size:13px;">正在等待模型返回首字…</div>`;
        resultBox.scrollIntoView({ behavior: "smooth", block: "start" });
      }

      currentDistillMarkdown = "";
      let activeModel = "";
      let reasoningChars = 0;

      try {
        const res = await fetch("/api/analyze/distill/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            report_filenames: checked,
            mode: selectedDistillMode,
            creator_name: document.getElementById("creatorNameInput").value,
            custom_instruction: document.getElementById("customInstructionInput").value,
          }),
        });
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || `分析失败 (${res.status})`);
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";
        let renderScheduled = false;
        let streamDonePayload = null;

        const scheduleRender = () => {
          if (renderScheduled) return;
          renderScheduled = true;
          requestAnimationFrame(() => {
            renderScheduled = false;
            resultBody.innerHTML = renderMarkdownToHtml(currentDistillMarkdown);
          });
        };

        const handleSseBlock = (block) => {
          const lines = block.split("\n");
          let eventName = "message";
          const dataLines = [];
          for (const line of lines) {
            if (line.startsWith("event:")) eventName = line.slice(6).trim();
            else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
          }
          if (!dataLines.length) return;
          const payload = JSON.parse(dataLines.join("\n"));

          if (eventName === "meta") {
            currentDistillTitle = payload.title || "分镜深度分析报告";
            activeModel = payload.model || "";
            resultTitle.textContent = currentDistillTitle;
            resultBody.innerHTML = "";
            resultBox.style.display = "block";
            status.textContent = `已连接 ${activeModel}，正在生成...`;
          } else if (eventName === "reasoning") {
            reasoningChars += (payload.text || "").length;
            status.textContent = `模型深度思考中（已思考 ${reasoningChars} 字）...`;
          } else if (eventName === "delta") {
            currentDistillMarkdown += payload.text || "";
            scheduleRender();
            status.textContent = `正在流式生成（已输出 ${currentDistillMarkdown.length} 字）...`;
          } else if (eventName === "error") {
            throw new Error(payload.detail || "流式生成出错");
          } else if (eventName === "done") {
            streamDonePayload = payload;
          }
        };

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const blocks = buffer.split("\n\n");
          buffer = blocks.pop() || "";
          for (const block of blocks) {
            if (block.trim()) handleSseBlock(block);
          }
        }
        if (buffer.trim()) handleSseBlock(buffer);
        // Final full render
        resultBody.innerHTML = renderMarkdownToHtml(currentDistillMarkdown);

        if (streamDonePayload && streamDonePayload.finish_reason === "length") {
          status.style.color = "#e5a00d";
          status.textContent = `⚠️ 已达模型单次输出上限（length），共输出 ${currentDistillMarkdown.length} 字，内容可能被截断`;
          showToast("输出达到长度上限，部分内容可能被截断");
        } else if (!streamDonePayload || (!streamDonePayload.saw_done && streamDonePayload.finish_reason !== "stop")) {
          const reason = streamDonePayload ? streamDonePayload.finish_reason : "disconnected";
          status.style.color = "#e5a00d";
          status.textContent = `⚠️ 流式连接提前结束（${reason}），当前已输出 ${currentDistillMarkdown.length} 字`;
          showToast("流式连接提前结束，请检查网络或重试");
        } else {
          status.style.color = "var(--ink-muted)";
          status.textContent = `分析完成（模型：${activeModel || streamDonePayload.model}，共 ${currentDistillMarkdown.length} 字）`;
          showToast("深度蒸馏完成，已自动存档");
        }
        if (currentDistillMarkdown.trim()) {
          loadDistillHistory(streamDonePayload && streamDonePayload.saved_path ? streamDonePayload.saved_path : "");
        }
      } catch (err) {
        status.textContent = err.message;
        showToast(err.message);
      } finally {
        btn.disabled = false;
      }
    }

    let activeDistillHistoryPath = "";

    async function loadDistillHistory(highlightPath = "") {
      const box = document.getElementById("distillHistoryList");
      if (!box) return;
      if (highlightPath) activeDistillHistoryPath = highlightPath;
      try {
        const res = await fetch("/api/analyze/distill/history");
        if (!res.ok) throw new Error("获取历史记录失败");
        const items = await res.json();
        if (!items.length) {
          box.innerHTML = `<div style="font-size:12px; color:var(--ink-muted); line-height:1.6;">暂无历史蒸馏记录。<br/>完成一次深度蒸馏后会自动存档于此，随时点击回显。</div>`;
          return;
        }
        box.innerHTML = items.map(item => {
          const isActive = activeDistillHistoryPath === item.path;
          const encPath = encodeURIComponent(item.path);
          const sourceTag = item.source === "obsidian" ? " · Obsidian" : "";
          const creatorBadge = item.creator
            ? `<span style="font-size:11px; color:var(--accent);">${escHtml(item.creator)}${sourceTag}</span>`
            : `<span style="font-size:11px; color:var(--ink-muted);">综合${sourceTag}</span>`;
          return `
            <button
              type="button"
              onclick="openDistillHistoryItem(decodeURIComponent('${encPath}'))"
              style="text-align:left; width:100%; padding:10px 12px; border-radius:10px; cursor:pointer; background:${isActive ? "var(--surface-2, rgba(128,128,128,0.12))" : "transparent"}; border:1px solid ${isActive ? "var(--accent)" : "var(--border)"}; transition:border-color 0.15s;"
            >
              <div style="font-size:13px; font-weight:600; color:var(--ink); line-height:1.4; margin-bottom:4px; word-break:break-word;">${escHtml(item.title)}</div>
              <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; font-size:11px; color:var(--ink-muted);">
                ${creatorBadge}
                <span>${escHtml(item.updated_at)} · ${item.size_chars} 字</span>
              </div>
            </button>
          `;
        }).join("");
      } catch (err) {
        box.innerHTML = `<div style="font-size:12px; color:var(--ink-muted);">加载历史记录失败</div>`;
      }
    }

    async function openDistillHistoryItem(relPath) {
      try {
        const res = await fetch(`/api/analyze/distill/history/content?path=${encodeURIComponent(relPath)}`);
        if (!res.ok) throw new Error("读取历史蒸馏记录失败");
        const data = await res.json();
        activeDistillHistoryPath = data.path || relPath;
        currentDistillTitle = data.title || "分镜深度分析报告";
        currentDistillMarkdown = data.markdown || "";

        const creatorInput = document.getElementById("creatorNameInput");
        if (creatorInput && data.creator) {
          creatorInput.value = data.creator;
        }

        const resultBox = document.getElementById("distillResultBox");
        const resultTitle = document.getElementById("distillResultTitle");
        const resultBody = document.getElementById("distillResultBody");
        const status = document.getElementById("distillStatus");

        resultTitle.textContent = currentDistillTitle;
        resultBody.innerHTML = renderMarkdownToHtml(currentDistillMarkdown);
        resultBox.style.display = "block";
        if (status) {
          status.style.color = "var(--ink-muted)";
          status.textContent = `已回显历史蒸馏记录（共 ${currentDistillMarkdown.length} 字）`;
        }
        loadDistillHistory(activeDistillHistoryPath);
        resultBox.scrollIntoView({ behavior: "smooth", block: "start" });
      } catch (err) {
        showToast(err.message || "回显失败");
      }
    }

    async function exportDistillToObsidian() {
      if (!currentDistillMarkdown) return;
      const dir = await ensureObsidianConfigured();
      if (!dir) return;
      const res = await fetch("/api/export/markdown", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: currentDistillTitle || "分镜深度分析报告",
          markdown_content: currentDistillMarkdown,
          obsidian_dir: dir || null,
          creator_name: (document.getElementById("creatorNameInput")?.value || "").trim(),
        }),
      });
      const data = await res.json();
      if (res.ok) {
        document.getElementById("distillStatus").textContent = `已导入：${data.md_path}`;
        showToast("已一键导入 Obsidian 知识库");
        loadDistillHistory();
      } else {
        showToast(data.detail || "导入失败");
      }
    }

    async function pickObsidianFolder() {
      try {
        const res = await fetch("/api/pick-folder", { method: "POST" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "选择目录失败");
        if (data.path) {
          document.getElementById("outputDirInput").value = data.path;
          if (typeof syncObsidianHint === "function") syncObsidianHint(data.path);
          showToast("已记住 Obsidian 目录");
        }
      } catch (err) {
        showToast(err.message);
      }
    }

    async function exportToObsidian() {
      if (!currentReport) {
        showToast("请先生成或加载一份分镜报告");
        return;
      }
      const dir = await ensureObsidianConfigured();
      if (!dir) return;
      try {
        const res = await fetch("/api/export/obsidian", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ report: currentReport, obsidian_dir: dir }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "导入失败");
        document.getElementById("renderStatus").textContent = `已导入 Obsidian：${data.md_path}`;
        showToast("已一键导入 Obsidian 知识库");
      } catch (err) {
        showToast(err.message);
      }
    }

    function renderMarkdownToHtml(md) {
      const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
      const inline = (s) => esc(s)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\*([^*]+)\*/g, "<em>$1</em>");

      const lines = md.replace(/\r\n/g, "\n").split("\n");
      let html = "";
      let i = 0;

      while (i < lines.length) {
        const line = lines[i];

        // Code block
        if (line.trim().startsWith("```")) {
          i++;
          const codeLines = [];
          while (i < lines.length && !lines[i].trim().startsWith("```")) {
            codeLines.push(esc(lines[i]));
            i++;
          }
          i++;
          html += `<pre><code>${codeLines.join("\n")}</code></pre>`;
          continue;
        }

        // Table
        if (line.trim().startsWith("|") && i + 1 < lines.length && /^\s*\|[\s:-]+\|/.test(lines[i + 1])) {
          const splitRow = (r) => r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(c => c.trim());
          const headers = splitRow(line);
          i += 2;
          const rows = [];
          while (i < lines.length && lines[i].trim().startsWith("|")) {
            rows.push(splitRow(lines[i]));
            i++;
          }
          html += `<table><thead><tr>${headers.map(h => `<th>${inline(h)}</th>`).join("")}</tr></thead><tbody>` +
            rows.map(r => `<tr>${r.map(c => `<td>${inline(c)}</td>`).join("")}</tr>`).join("") +
            `</tbody></table>`;
          continue;
        }

        // Heading
        const hMatch = line.match(/^(#{1,4})\s+(.*)$/);
        if (hMatch) {
          const lvl = hMatch[1].length;
          html += `<h${lvl}>${inline(hMatch[2])}</h${lvl}>`;
          i++;
          continue;
        }

        // HR
        if (/^\s*---+\s*$/.test(line)) {
          html += "<hr />";
          i++;
          continue;
        }

        // Blockquote
        if (line.trim().startsWith(">")) {
          const bqLines = [];
          while (i < lines.length && lines[i].trim().startsWith(">")) {
            bqLines.push(inline(lines[i].replace(/^\s*>\s?/, "")));
            i++;
          }
          html += `<blockquote>${bqLines.join("<br />")}</blockquote>`;
          continue;
        }

        // Unordered list
        if (/^\s*[-*]\s+/.test(line)) {
          const items = [];
          while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
            const itemText = lines[i].replace(/^\s*[-*]\s+/, "")
              .replace(/^\[ \]\s*/, "☐ ")
              .replace(/^\[x\]\s*/i, "☑ ");
            items.push(`<li>${inline(itemText)}</li>`);
            i++;
          }
          html += `<ul>${items.join("")}</ul>`;
          continue;
        }

        // Ordered list
        if (/^\s*\d+\.\s+/.test(line)) {
          const items = [];
          while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
            items.push(`<li>${inline(lines[i].replace(/^\s*\d+\.\s+/, ""))}</li>`);
            i++;
          }
          html += `<ol>${items.join("")}</ol>`;
          continue;
        }

        // Blank line
        if (!line.trim()) {
          i++;
          continue;
        }

        // Paragraph
        const pLines = [];
        while (
          i < lines.length &&
          lines[i].trim() &&
          !/^(#{1,4}\s|```|\||>|---|\s*[-*]\s|\s*\d+\.\s)/.test(lines[i])
        ) {
          pLines.push(inline(lines[i]));
          i++;
        }
        html += `<p>${pLines.join("<br />")}</p>`;
      }
      return html;
    }

