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
    genStreamText: "",
    genStageText: "",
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
    // 本地视频自动场景切镜与观察笔记状态（按视频指纹隔离，纯前端 0 Token）
    videoKey: "default",
    videoName: "",
    videoFile: null,
    videoObjectUrl: "",
    videoDuration: 0,
    videoSensitivity: "standard", // loose | standard | fine
    videoExtracting: false,
    videoExtractProgress: "",
    videoExtractToken: 0,
    videoFrames: [],
    videoStyleCard: "",
    videoReport: null,
    videoStyleLoading: false,
    videoStyleModel: "",
    videoNativeMarkdown: "",
    videoNativeLoading: false,
    videoNativeModel: "",
    videoNativeStatus: "",
    videoNativeError: "",
    videoReportTab: "native", // native | vision
    videoFramesCollapsed: false,
    shotOverviewCollapsed: false,
    shotSceneGroupsCollapsed: true,
    videoNotes: [],
    worksQuery: "",
    worksComposing: false,
    // 当前分集的内存进度缓存（服务端 + localStorage 双写）
    progressCache: {},
    // 第二阶段：三类公式化创作任务草稿与剪辑清单
    readFontSize: 18,
    knowledgeDraft: {
      audience: "",
      topic: "",
      goal: "",
      recordMode: "纸笔俯拍",
      duration: 60,
      extra: "",
    },
    enrollmentDraft: {
      audience: "",
      practice: "",
      parentFaq: "",
      contact: "",
      facts: "",
      duration: 60,
    },
    animationSubTab: "story", // story | clips
    animationDraft: {
      story: "",
      duration: 15,
      ratio: "9:16 竖屏",
      style: "3D 温暖皮克斯绘本风",
      characterSpec: "",
      propSpec: "",
      sceneSpec: "",
    },
    clipList: [
      { id: 1, fileName: "clip_01_approach.mp4", inSec: 1.2, outSec: 5.2, voiceover: "蓝色小机器人慢慢走向桌上的红盒子", subtitle: "它发现了一个神秘红盒" },
      { id: 2, fileName: "clip_02_open.mp4", inSec: 0.8, outSec: 5.8, voiceover: "它小心翼翼地用右手抬起盒盖", subtitle: "轻轻抬起盒盖" },
      { id: 3, fileName: "clip_03_star.mp4", inSec: 2.0, outSec: 8.0, voiceover: "一颗发光的金色星星从盒子里缓缓升起", subtitle: "金色星星缓缓升起" },
    ],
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
    const val = Math.max(0, Math.round((Number(sec) || 0) * 10) / 10);
    const m = Math.floor(val / 60);
    const r = Math.round((val - m * 60) * 10) / 10;
    if (Math.abs(r - Math.round(r)) < 1e-6) {
      return `${String(m).padStart(2, "0")}:${String(Math.round(r)).padStart(2, "0")}`;
    }
    const whole = Math.floor(r);
    const frac = Math.round((r - whole) * 10);
    return `${String(m).padStart(2, "0")}:${String(whole).padStart(2, "0")}.${frac}`;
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

  function videoFramesMetaStorageKey(videoKey) {
    return `fm_simple_vframes_v1_${currentUidKey()}_${videoKey || "default"}`;
  }

  function loadVideoFrameMeta(videoKey) {
    try {
      const raw = localStorage.getItem(videoFramesMetaStorageKey(videoKey));
      const obj = raw ? JSON.parse(raw) : {};
      return obj && typeof obj === "object" ? obj : {};
    } catch (_) {
      return {};
    }
  }

  function saveVideoFrameMeta() {
    try {
      const meta = {};
      SW.videoFrames.forEach((f) => {
        if (f.starred || (f.tag && f.tag.trim()) || (f.note && f.note.trim())) {
          meta[String(f.timeSec)] = {
            starred: !!f.starred,
            tag: f.tag || "",
            note: f.note || "",
          };
        }
      });
      localStorage.setItem(videoFramesMetaStorageKey(SW.videoKey), JSON.stringify(meta));
    } catch (_) {}
  }

  function videoReportStorageKey(videoKey) {
    return `fm_simple_vreport_v1_${currentUidKey()}_${videoKey || "default"}`;
  }

  function loadVideoReport(videoKey) {
    try {
      const raw = localStorage.getItem(videoReportStorageKey(videoKey));
      if (!raw) {
        SW.videoReport = null;
        SW.videoStyleModel = "";
        SW.videoNativeMarkdown = "";
        SW.videoNativeModel = "";
        return;
      }
      const parsed = JSON.parse(raw);
      SW.videoReport = parsed && parsed.report ? parsed.report : null;
      SW.videoStyleModel = (parsed && parsed.model) || "";
      SW.videoNativeMarkdown = (parsed && parsed.nativeMarkdown) || "";
      SW.videoNativeModel = (parsed && parsed.nativeModel) || "";
    } catch (_) {
      SW.videoReport = null;
      SW.videoStyleModel = "";
      SW.videoNativeMarkdown = "";
      SW.videoNativeModel = "";
    }
  }

  function saveVideoReport() {
    try {
      if (!SW.videoReport && !SW.videoNativeMarkdown) return;
      localStorage.setItem(
        videoReportStorageKey(SW.videoKey),
        JSON.stringify({
          report: SW.videoReport,
          model: SW.videoStyleModel || "",
          nativeMarkdown: SW.videoNativeMarkdown || "",
          nativeModel: SW.videoNativeModel || "",
        })
      );
    } catch (_) {}
  }

  const VIDEO_SENSITIVITY_MAP = {
    loose: { label: "宽松（大场景）", threshold: 0.25 },
    standard: { label: "标准切镜", threshold: 0.16 },
    fine: { label: "精细（抓快剪）", threshold: 0.10 },
  };

  function calcFrameDiff(prevData, currData) {
    if (!prevData || !currData || prevData.length !== currData.length) return 1;
    let sum = 0;
    const pixels = currData.length / 4;
    for (let i = 0; i < currData.length; i += 4) {
      sum +=
        Math.abs(currData[i] - prevData[i]) +
        Math.abs(currData[i + 1] - prevData[i + 1]) +
        Math.abs(currData[i + 2] - prevData[i + 2]);
    }
    return sum / (pixels * 3 * 255);
  }

  // 纯前端浏览器智能场景切换检测（0 Token，不上传服务器）
  async function extractLocalVideoFrames(objectUrl, sensitivity) {
    if (!objectUrl) return;
    const token = ++SW.videoExtractToken;
    const sensKey = VIDEO_SENSITIVITY_MAP[sensitivity] ? sensitivity : "standard";
    const threshold = VIDEO_SENSITIVITY_MAP[sensKey].threshold;
    const MAX_FRAMES = 48;

    SW.videoExtracting = true;
    SW.videoExtractProgress = "正在读取视频信息...";
    SW.videoFrames = [];
    const framesBox = document.getElementById("swVideoFramesArea");
    if (framesBox) framesBox.innerHTML = renderVideoFramesHtml();

    const probe = document.createElement("video");
    probe.muted = true;
    probe.playsInline = true;
    probe.preload = "auto";
    probe.src = objectUrl;

    const cleanup = () => {
      try {
        probe.pause();
        probe.removeAttribute("src");
        probe.load();
      } catch (_) {}
    };

    try {
      await new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error("读取视频超时")), 15000);
        probe.onloadedmetadata = () => {
          clearTimeout(timer);
          resolve();
        };
        probe.onerror = () => {
          clearTimeout(timer);
          reject(new Error("浏览器无法解码该视频格式，请尝试 MP4 / WebM"));
        };
      });

      if (token !== SW.videoExtractToken) {
        cleanup();
        return;
      }

      const duration = Number(probe.duration) || 0;
      SW.videoDuration = duration;
      if (duration <= 0 || !isFinite(duration)) {
        throw new Error("无法获取视频时长");
      }

      // 根据视频时长自适应扫描步长，兼顾短片精细度与长片速度
      let stepSec = 0.5;
      if (duration <= 30) stepSec = Math.max(0.4, duration / 55);
      else if (duration <= 120) stepSec = duration / 85;
      else stepSec = duration / 110;

      const startSec = duration > 1.5 ? Math.min(0.3, duration * 0.02) : 0.05;
      const endSec = Math.max(startSec, duration - 0.15);
      const scanTimes = [];
      for (let t = startSec; t <= endSec; t += stepSec) {
        scanTimes.push(Math.round(t * 10) / 10);
      }
      if (!scanTimes.length) scanTimes.push(0);

      // 检测用极小画布（64x36，计算极快）
      const detW = 64;
      const detH = 36;
      const detCanvas = document.createElement("canvas");
      detCanvas.width = detW;
      detCanvas.height = detH;
      const detCtx = detCanvas.getContext("2d", { willReadFrequently: true });

      // 展示用缩略图画布（最大宽 320px）
      const vw = probe.videoWidth || 640;
      const vh = probe.videoHeight || 360;
      const maxW = 320;
      const scale = vw > maxW ? maxW / vw : 1;
      const thumbCanvas = document.createElement("canvas");
      thumbCanvas.width = Math.max(120, Math.round(vw * scale));
      thumbCanvas.height = Math.max(68, Math.round(vh * scale));
      const thumbCtx = thumbCanvas.getContext("2d");

      const savedMeta = loadVideoFrameMeta(SW.videoKey);
      const captured = [];
      let prevKeptData = null;
      let lastKeptTime = -99;

      const seekTo = (t) =>
        new Promise((resolve) => {
          const timer = setTimeout(resolve, 3500);
          probe.onseeked = () => {
            clearTimeout(timer);
            resolve();
          };
          try {
            probe.currentTime = Math.min(Math.max(0, t), Math.max(0, duration - 0.05));
          } catch (_) {
            clearTimeout(timer);
            resolve();
          }
        });

      const snapThumb = () => {
        try {
          thumbCtx.drawImage(probe, 0, 0, thumbCanvas.width, thumbCanvas.height);
          return thumbCanvas.toDataURL("image/jpeg", 0.72);
        } catch (_) {
          return "";
        }
      };

      for (let i = 0; i < scanTimes.length; i++) {
        if (token !== SW.videoExtractToken) {
          cleanup();
          return;
        }
        const t = scanTimes[i];
        if (i % 3 === 0 || i === scanTimes.length - 1) {
          const pct = Math.round(((i + 1) / scanTimes.length) * 100);
          SW.videoExtractProgress = `正在智能检测场景切换 ${pct}%（已发现 ${captured.length} 个场景）...`;
          const progEl = document.getElementById("swVideoExtractProgress");
          if (progEl) progEl.textContent = SW.videoExtractProgress;
        }

        await seekTo(t);
        detCtx.drawImage(probe, 0, 0, detW, detH);
        const currData = detCtx.getImageData(0, 0, detW, detH).data;
        const diff = calcFrameDiff(prevKeptData, currData);

        const isFirst = captured.length === 0;
        const isSceneChange = diff >= threshold && t - lastKeptTime >= 0.6;
        if (isFirst || isSceneChange) {
          const meta = savedMeta[String(t)] || {};
          captured.push({
            id: captured.length,
            timeSec: t,
            dataUrl: snapThumb(),
            diffScore: isFirst ? 1 : Math.round(diff * 100) / 100,
            starred: !!meta.starred,
            tag: meta.tag || "",
            note: meta.note || "",
          });
          prevKeptData = new Uint8ClampedArray(currData);
          lastKeptTime = t;
        }
      }

      // 全片扫描完成后，若场景数超过上限，则必保首尾帧并按画面变化幅度优先精选，确保 100% 覆盖全片
      if (captured.length > MAX_FRAMES) {
        const firstItem = captured[0];
        const lastItem = captured[captured.length - 1];
        const middle = captured.slice(1, -1).sort((a, b) => (b.diffScore || 0) - (a.diffScore || 0));
        const selected = [firstItem, ...middle.slice(0, MAX_FRAMES - 2), lastItem].sort(
          (a, b) => a.timeSec - b.timeSec
        );
        captured.length = 0;
        captured.push(...selected);
      }

      // 一镜到底兜底：若检测出的场景少于 4 帧且视频超过 4 秒，补充均匀关键帧
      if (captured.length < 4 && duration >= 4) {
        const targetFill = Math.min(6, Math.max(4, Math.floor(duration / 2)));
        const fillStep = (endSec - startSec) / (targetFill - 1);
        for (let k = 0; k < targetFill; k++) {
          if (token !== SW.videoExtractToken) {
            cleanup();
            return;
          }
          const ft = Math.round((startSec + fillStep * k) * 10) / 10;
          if (captured.some((c) => Math.abs(c.timeSec - ft) < 0.8)) continue;
          await seekTo(ft);
          const meta = savedMeta[String(ft)] || {};
          captured.push({
            id: captured.length,
            timeSec: ft,
            dataUrl: snapThumb(),
            diffScore: 0,
            starred: !!meta.starred,
            tag: meta.tag || "",
            note: meta.note || "",
          });
        }
        captured.sort((a, b) => a.timeSec - b.timeSec);
      }

      if (token !== SW.videoExtractToken) {
        cleanup();
        return;
      }

      SW.videoFrames = captured.map((item, idx) => ({ ...item, id: idx }));
      SW.videoExtracting = false;
      SW.videoExtractProgress = "";
      cleanup();
      const box = document.getElementById("swVideoFramesArea");
      if (box) box.innerHTML = renderVideoFramesHtml();
      toast(`已自动检测到 ${SW.videoFrames.length} 个场景关键帧`);
    } catch (err) {
      cleanup();
      if (token !== SW.videoExtractToken) return;
      SW.videoExtracting = false;
      SW.videoExtractProgress = "";
      const box = document.getElementById("swVideoFramesArea");
      if (box) box.innerHTML = renderVideoFramesHtml();
      toast(err && err.message ? err.message : "场景检测失败，请手动播放预览");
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
            pendingSync: Boolean(p.pendingSync),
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
    } else if (["home", "script", "idea", "actor", "video", "works", "knowledge", "enrollment", "animation"].includes(hashBase)) {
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

      <section style="border-top:1px solid var(--line); padding-top:24px; margin-bottom:24px;">
        <div class="spread" style="margin-bottom:14px;">
          <div>
            <h2 style="margin:0; font-size:21px;">这次想做什么？（公式化快捷创作）</h2>
            <p class="muted" style="margin:4px 0 0; font-size:13.5px;">按任务填空即可直接生成专属结构与可复制/导出的拍摄、录制或动画素材清单</p>
          </div>
        </div>
        <div class="sw-grid">
          <div class="sw-card" style="padding:18px; display:flex; flex-direction:column; gap:8px;">
            <div class="spread"><strong>🎓 讲清一个知识点</strong><span class="micro">老师 / 知识博主</span></div>
            <p class="muted" style="margin:0; font-size:13px;">自动套用「提问→演示→解释→自测含答案」，一键复制纯口播与板书步骤。</p>
            <div class="row" style="margin-top:auto; padding-top:8px;">
              <button class="sw-btn main sm" onclick="SWApp.go('knowledge')">开始写知识讲解</button>
              <button class="sw-btn sm" onclick="SWApp.openKnowledgeDemo()">看分数课示例</button>
            </div>
          </div>
          <div class="sw-card" style="padding:18px; display:flex; flex-direction:column; gap:8px;">
            <div class="spread"><strong>📢 介绍一门课</strong><span class="micro">招生宣传</span></div>
            <p class="muted" style="margin:0; font-size:13px;">严格基于老师确认的真实课堂做法与事实，绝不凭空编造价格、限额或提分承诺。</p>
            <div class="row" style="margin-top:auto; padding-top:8px;">
              <button class="sw-btn main sm" onclick="SWApp.go('enrollment')">开始写课程介绍</button>
              <button class="sw-btn sm" onclick="SWApp.fillEnrollmentDemo(); SWApp.go('enrollment');">看试听课示例</button>
            </div>
          </div>
          <div class="sw-card" style="padding:18px; display:flex; flex-direction:column; gap:8px;">
            <div class="spread"><strong>🎨 制作 AI 动画与剪辑表</strong><span class="micro">动画 / 剪辑</span></div>
            <p class="muted" style="margin:0; font-size:13px;">固定角色外观输出独立首帧/动作提示词，或安排已有 AI 片段入出点导出 CSV 剪辑表。</p>
            <div class="row" style="margin-top:auto; padding-top:8px;">
              <button class="sw-btn main sm" onclick="SWApp.go('animation')">进入动画与剪辑</button>
              <button class="sw-btn sm" onclick="SWApp.openAnimationDemo()">看机器人示例</button>
            </div>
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

  // 将流式输出中的半成品 JSON 实时格式化为普通创作者易读的中文分镜卡片
  function formatStreamShotsHtml(rawText) {
    const src = String(rawText || "");
    if (!src.trim()) {
      return `<div class="muted" style="font-size:13px;">正在等待大模型返回首个镜头...</div>`;
    }
    // 按 shot_number 或 time_range 拆出已生成的镜头块
    const blocks = src.split(/(?="shot_number"\s*:)/g).filter((b) => /"(?:shot_number|time_range|visual_and_acting)"\s*:/.test(b));
    if (!blocks.length) {
      return `<div class="muted" style="font-size:13px;">正在规划整体结构与景别节奏（已接收 ${src.length} 字）...</div>`;
    }

    const pickStr = (block, key) => {
      const m = block.match(new RegExp(`"${key}"\\s*:\\s*"((?:\\\\.|[^"\\\\])*)"`));
      if (!m) return "";
      try {
        return JSON.parse(`"${m[1]}"`);
      } catch (_) {
        return m[1].replace(/\\n/g, " ").replace(/\\"/g, '"');
      }
    };
    const pickNum = (block, key) => {
      const m = block.match(new RegExp(`"${key}"\\s*:\\s*(\\d+(?:\\.\\d+)?)`));
      return m ? m[1] : "";
    };

    return blocks
      .map((blk, idx) => {
        const num = pickNum(blk, "shot_number") || String(idx + 1);
        const timeRange = pickStr(blk, "time_range");
        const scene = pickStr(blk, "scene_block");
        const shotSizeCode = pickStr(blk, "shot_size");
        const shotSizeLabel = SHOT_SIZE_CN[shotSizeCode] || shotSizeCode;
        const cam = pickStr(blk, "camera_angle_and_movement");
        const visual = pickStr(blk, "visual_and_acting");
        const dialogue = pickStr(blk, "dialogue");
        const audio = pickStr(blk, "audio_and_rhythm");

        return `
          <div style="padding:10px 12px; border:1px solid var(--line); border-radius:10px; background:var(--card, #fff); margin-bottom:8px;">
            <div class="spread" style="gap:8px; margin-bottom:6px; flex-wrap:wrap;">
              <strong style="font-size:13px;">第 ${esc(num)} 镜${timeRange ? ` · ${esc(timeRange)}` : ""}</strong>
              <span class="micro">${esc(shotSizeLabel || "生成中...")}${scene ? ` · ${esc(scene)}` : ""}</span>
            </div>
            ${visual ? `<div style="font-size:13px; margin-bottom:4px;"><b>画面与动作：</b>${esc(visual)}</div>` : ""}
            ${cam ? `<div style="font-size:12.5px; color:var(--muted); margin-bottom:3px;"><b>机位与运镜：</b>${esc(cam)}</div>` : ""}
            ${dialogue && !/无台词|静默/.test(dialogue) ? `<div style="font-size:12.5px; color:var(--muted); margin-bottom:3px;"><b>台词/口播：</b>${esc(dialogue)}</div>` : ""}
            ${audio ? `<div style="font-size:12px; color:var(--muted);"><b>声音与节奏：</b>${esc(audio)}</div>` : ""}
          </div>
        `;
      })
      .join("");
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
          <div class="spread" style="margin-bottom:6px; flex-wrap:wrap; gap:8px;">
            <label class="sw-label" for="swScriptText" style="margin:0;">文案内容 *</label>
            <div class="row" style="gap:8px; flex-wrap:wrap;">
              <button type="button" class="sw-btn sm" onclick="SWApp.expandFullCopyAndBgm()" ${
                SW.generating || trimmedLen < 5 ? "disabled" : ""
              } title="先根据你的简短行程/想法，流式生成全量口播文案与整体 BGM 推荐，满意后再拆逐镜">✨ 先扩写全量口播文案 + 推荐 BGM</button>
              <span class="micro" id="swScriptCharHint">${
                missing > 0 ? `还差 ${missing} 字即可开始生成（至少 10 字）` : `已输入 ${trimmedLen} 字 · 草稿已自动暂存`
              }</span>
            </div>
          </div>
          <textarea id="swScriptText" class="sw-textarea" rows="8" placeholder="例如：雨夜打烊，我刚翻过门牌，门缝里就滑进来一把旧钥匙……（也可先写几句行程大纲，点右上角让 AI 先扩写全量口播文案和 BGM 推荐）" oninput="SWApp.onScriptInput(this.value)">${esc(d.text)}</textarea>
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

        <details ${d.notes || d.title ? "open" : ""} style="border:1px solid var(--line); border-radius:11px; padding:10px 14px; background:var(--soft);">
          <summary style="cursor:pointer; font-size:13.5px; font-weight:650;">可选：自定义作品标题与额外拍摄要求${d.notes ? "（已带入拍摄参考）" : ""}</summary>
          <div class="stack" style="margin-top:12px;">
            <div>
              <label class="sw-label" for="swScriptTitle">作品标题（留空自动取文案前段）</label>
              <input id="swScriptTitle" class="sw-input" value="${esc(d.title)}" oninput="SWApp.setScriptOpt('title', this.value, true)" placeholder="如：雨夜旧钥匙" />
            </div>
            <div>
              <label class="sw-label" for="swScriptNotes">额外拍摄要求 / 参考视频要点</label>
              <textarea id="swScriptNotes" class="sw-textarea" rows="3" oninput="SWApp.setScriptOpt('notes', this.value, true)" placeholder="如：尽量固定机位、多给手部与道具特写">${esc(d.notes)}</textarea>
            </div>
          </div>
        </details>

        ${
          SW.generating || SW.genStreamText
            ? `
          <div style="border:1px solid var(--line); border-radius:12px; padding:12px 14px; background:var(--soft);">
            <div class="spread" style="margin-bottom:8px;">
              <strong style="font-size:13.5px;">${SW.generating ? "⚡ AI 正在实时流式生成拍摄清单..." : "最近一次生成流式预览"}</strong>
              <span class="micro" id="swGenCharCount">已输出 ${SW.genStreamText.length} 字</span>
            </div>
            <div id="swGenStreamBox" style="max-height:280px; overflow:auto; padding-right:4px;">${formatStreamShotsHtml(
              SW.genStreamText
            )}</div>
          </div>
        `
            : ""
        }

        <div class="sw-submit-bar spread">
          <span class="muted" id="swGenProgress">${
            SW.generating
              ? esc(SW.genStageText || "正在为你拆解逐镜机位、动作与台词，请稍候...")
              : "提交后将实时流式生成，完成后自动进入逐镜拍摄视图"
          }</span>
          <div class="row">
            ${
              SW.generating
                ? `<button class="sw-btn danger" onclick="SWApp.stopGeneration()">停止生成</button>`
                : `<button type="button" class="sw-btn sm" onclick="SWApp.clearScriptGenCache()" title="清除上次任务缓存，确保下次点击重新调用大模型生成新版本">🧹 清除生成缓存</button>
                   <button class="sw-btn main" id="swGenSubmitBtn" onclick="SWApp.submitScriptGeneration()" ${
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

  const VIDEO_FRAME_TAGS = ["开场钩子", "景别切换", "运镜/转场", "特写细节", "情绪/反转"];

  // 从已提取的场景关键帧中精选 9 帧，纯前端拼成 1 张 3x3 拼图（极省视觉 Token）
  async function buildVideoCollageDataUrl() {
    const valid = SW.videoFrames.filter((f) => f && f.dataUrl);
    if (!valid.length) return "";
    // 优先包含用户标了重点的帧，不足 9 帧则从全片均匀补齐
    const starred = valid.filter((f) => f.starred || f.tag || (f.note && f.note.trim()));
    const picked = [];
    const addUnique = (f) => {
      if (picked.length < 9 && !picked.some((x) => x.timeSec === f.timeSec)) picked.push(f);
    };
    starred.slice(0, 9).forEach(addUnique);
    if (picked.length < 9) {
      const need = 9 - picked.length;
      const step = valid.length / Math.min(valid.length, need + picked.length);
      for (let i = 0; i < valid.length && picked.length < 9; i++) {
        const idx = Math.min(valid.length - 1, Math.floor(i * step));
        addUnique(valid[idx]);
      }
      for (const f of valid) addUnique(f);
    }
    picked.sort((a, b) => a.timeSec - b.timeSec);

    const cellW = 320;
    const cellH = 180;
    const canvas = document.createElement("canvas");
    canvas.width = cellW * 3;
    canvas.height = cellH * 3;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#141715";
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    for (let i = 0; i < picked.length; i++) {
      const col = i % 3;
      const row = Math.floor(i / 3);
      const x = col * cellW;
      const y = row * cellH;
      try {
        const img = await new Promise((resolve, reject) => {
          const im = new Image();
          im.onload = () => resolve(im);
          im.onerror = reject;
          im.src = picked[i].dataUrl;
        });
        const scale = Math.min(cellW / img.width, cellH / img.height);
        const dw = img.width * scale;
        const dh = img.height * scale;
        ctx.drawImage(img, x + (cellW - dw) / 2, y + (cellH - dh) / 2, dw, dh);
        ctx.fillStyle = "rgba(0,0,0,0.74)";
        ctx.fillRect(x + 6, y + 6, 98, 22);
        ctx.fillStyle = "#ffffff";
        ctx.font = "bold 12px sans-serif";
        ctx.fillText(`#${i + 1} ${formatTimecode(picked[i].timeSec)}`, x + 10, y + 21);
      } catch (_) {}
    }
    return {
      dataUrl: canvas.toDataURL("image/jpeg", 0.78),
      frameTimes: picked.map((p) => Number(p.timeSec) || 0),
    };
  }

  function buildVideoReferenceText() {
    const lines = [];
    if (SW.videoName) {
      const durText = SW.videoDuration > 0 ? `（时长约 ${Math.round(SW.videoDuration)} 秒）` : "";
      lines.push(`参考视频：${SW.videoName}${durText}`);
    }
    // 单一数据源：优先引用原生视频+音频深度拆解报告，其次引用 9 帧报告，避免重复输出
    if (SW.videoNativeMarkdown && SW.videoNativeMarkdown.trim()) {
      lines.push(SW.videoNativeMarkdown.trim());
    } else if (SW.videoReport) {
      const r = SW.videoReport;
      const ov = r.overview || {};
      const segs = Array.isArray(r.content_segments) ? r.content_segments : [];
      const vs = r.visual_style || {};
      const es = r.editing_style || {};
      const hl = Array.isArray(r.highlights) ? r.highlights : [];
      if (ov.theme || ov.content) lines.push(`视频内容：${ov.theme ? `${ov.theme} — ` : ""}${ov.content || ""}`);
      if (segs.length) {
        lines.push("内容脉络：");
        segs.forEach((sg) => {
          lines.push(`- ${formatTimecode(sg.start_time)} · ${sg.title}：${sg.description}`);
        });
      }
      if (vs.overall) lines.push(`画面风格：${vs.overall}（色调：${vs.color || "未知"}；光线：${vs.lighting || "未知"}；构图：${vs.composition || "未知"}）`);
      if (es.pace) lines.push(`剪辑特点：${es.pace}`);
      if (es.structure) lines.push(`结构参考：${es.structure}`);
      if (hl.length) {
        lines.push("值得借鉴的 3 个技巧：");
        hl.forEach((h, i) => lines.push(`${i + 1}. ${h}`));
      }
    } else if (SW.videoFrames.length) {
      const avgSec =
        SW.videoDuration > 0
          ? Math.max(0.5, Math.round((SW.videoDuration / SW.videoFrames.length) * 10) / 10)
          : 0;
      const pts = SW.videoFrames.map((f) => formatTimecode(f.timeSec)).join(" → ");
      lines.push(
        `场景切换节奏：共检测到 ${SW.videoFrames.length} 个场景关键帧${avgSec ? `（平均约 ${avgSec} 秒切换一次画面）` : ""}，切点：${pts}`
      );
    }
    const starredOrNoted = SW.videoFrames.filter(
      (f) => f.starred || (f.tag && f.tag.trim()) || (f.note && f.note.trim())
    );
    if (starredOrNoted.length) {
      lines.push("重点场景参考说明：");
      starredOrNoted.forEach((f) => {
        const tagPart = f.tag ? `【${f.tag}】` : "";
        const notePart = f.note && f.note.trim() ? f.note.trim() : "参考该场景的画面构图与切换节奏";
        lines.push(`- [${formatTimecode(f.timeSec)}] ${tagPart}${notePart}`);
      });
    } else if (SW.videoFrames.length) {
      lines.push("拍摄参考：请参考上述场景切换节奏安排景别变化与画面推进。");
    }
    if (SW.videoNotes.length) {
      lines.push("补充时间码笔记：");
      SW.videoNotes.forEach((n) => {
        if (typeof n === "string") lines.push(`- ${n}`);
        else lines.push(`- ${n.timeSec !== null && n.timeSec !== undefined ? `[${formatTimecode(n.timeSec)}] ` : ""}${n.text}`);
      });
    }
    return lines.join("\n").trim();
  }

  function renderVideoReportHtml() {
    const r = SW.videoReport;
    if (!r) return "";
    const ov = r.overview || {};
    const segs = Array.isArray(r.content_segments) ? r.content_segments : [];
    const vs = r.visual_style || {};
    const es = r.editing_style || {};
    const as = r.audio_style || {};
    const hl = Array.isArray(r.highlights) ? r.highlights : [];
    const shots = Array.isArray(r.shots) ? r.shots : [];
    const warnings = Array.isArray(r.warnings) ? r.warnings : [];

    // 为 AI 拆解的每个镜头匹配最接近的关键帧缩略图
    const findNearestThumb = (sec) => {
      if (!SW.videoFrames.length) return "";
      let best = SW.videoFrames[0];
      let minDiff = Math.abs(best.timeSec - sec);
      for (const f of SW.videoFrames) {
        const d = Math.abs(f.timeSec - sec);
        if (d < minDiff) {
          minDiff = d;
          best = f;
        }
      }
      return best && best.dataUrl ? best.dataUrl : "";
    };

    return `
      <div class="stack" style="gap:12px; border:1px solid var(--ac); border-radius:14px; padding:16px; background:var(--soft);">
        <div class="spread" style="flex-wrap:wrap; gap:8px;">
          <strong style="font-size:16px;">✨ 视频智能拆解报告${SW.videoStyleModel ? `（${esc(SW.videoStyleModel)}）` : ""}</strong>
          <span class="micro">已自动纳入拍摄参考 · 点击下方镜头可跳转原视频播放</span>
        </div>

        ${
          warnings.length
            ? `<div class="micro" style="color:var(--muted); background:rgba(0,0,0,0.03); padding:6px 10px; border-radius:8px;">提示：${esc(
                warnings.join("；")
              )}</div>`
            : ""
        }

        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(240px, 1fr)); gap:10px;">
          <div style="padding:12px; border:1px solid var(--line); border-radius:10px; background:var(--card, #fff);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:6px;">1. 视频内容</div>
            <div style="font-size:13px; margin-bottom:4px;"><b>主题：</b>${esc(ov.theme || "未知")}</div>
            <div style="font-size:12.5px; color:var(--muted); line-height:1.55;">${esc(ov.content || "未知")}</div>
          </div>

          <div style="padding:12px; border:1px solid var(--line); border-radius:10px; background:var(--card, #fff);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:6px;">2. 画面风格</div>
            <div style="font-size:12.5px; color:var(--muted); line-height:1.55;">
              <div><b>整体：</b>${esc(vs.overall || "未知")}</div>
              <div><b>色调：</b>${esc(vs.color || "未知")}</div>
              <div><b>光线：</b>${esc(vs.lighting || "未知")}</div>
              <div><b>构图：</b>${esc(vs.composition || "未知")}</div>
            </div>
          </div>

          <div style="padding:12px; border:1px solid var(--line); border-radius:10px; background:var(--card, #fff);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:6px;">3. 剪辑风格</div>
            <div style="font-size:12.5px; color:var(--muted); line-height:1.55;">
              <div><b>节奏：</b>${esc(es.pace || "未知")}</div>
              <div><b>转场：</b>${esc(es.transition || "未知")}</div>
              <div><b>结构：</b>${esc(es.structure || "未知")}</div>
            </div>
          </div>

          <div style="padding:12px; border:1px solid var(--line); border-radius:10px; background:var(--card, #fff);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:6px;">4. 音乐与声音</div>
            <div style="font-size:12.5px; color:var(--muted); line-height:1.55;">
              <div><b>背景音乐：</b>${esc(as.music || "无法判断（未接入音轨）")}</div>
              <div><b>环境/对白：</b>${esc(as.dialogue || "无法判断（未接入音轨）")}</div>
            </div>
          </div>
        </div>

        ${
          segs.length
            ? `
          <div style="padding:12px; border:1px solid var(--line); border-radius:10px; background:var(--card, #fff);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:8px;">内容脉络（点击时间点跳转原视频）</div>
            <div class="stack" style="gap:8px;">
              ${segs
                .map((sg) => {
                  const tLabel =
                    sg.end_time !== null && sg.end_time !== undefined && sg.time_type === "exact_range"
                      ? `${formatTimecode(sg.start_time)} - ${formatTimecode(sg.end_time)}`
                      : formatTimecode(sg.start_time);
                  return `
                    <div style="display:flex; gap:10px; align-items:flex-start;">
                      <button type="button" class="sw-btn sm" style="flex-shrink:0; padding:3px 8px; font-size:12px;" onclick="SWApp.seekVideoTo(${Number(sg.start_time) || 0})" title="点击跳转到该时间点">⏱ ${esc(tLabel)}</button>
                      <div class="grow" style="font-size:12.5px; line-height:1.5;">
                        <strong>${esc(sg.title || "内容段落")}</strong>
                        <div style="color:var(--muted); margin-top:2px;">${esc(sg.description || "")}</div>
                      </div>
                    </div>
                  `;
                })
                .join("")}
            </div>
          </div>
        `
            : ""
        }

        ${
          hl.length
            ? `
          <div style="padding:12px; border:1px solid var(--line); border-radius:10px; background:var(--card, #fff);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:6px;">5. 值得学习的 3 个技巧</div>
            <ol style="margin:0; padding-left:18px; font-size:13px; line-height:1.65;">
              ${hl.map((item) => `<li>${esc(item)}</li>`).join("")}
            </ol>
          </div>
        `
            : ""
        }

        ${
          shots.length
            ? `
          <div class="stack" style="gap:8px;">
            <div style="font-weight:700; font-size:13.5px;">镜头拆解时间轴（共 ${shots.length} 镜 · 点击定位播放）</div>
            ${shots
              .map((sh) => {
                const thumb = findNearestThumb(Number(sh.start_time) || 0);
                return `
                  <div onclick="SWApp.seekVideoTo(${Number(sh.start_time) || 0})" style="cursor:pointer; display:flex; gap:12px; align-items:flex-start; padding:10px; border:1px solid var(--line); border-radius:10px; background:var(--card, #fff);">
                    ${
                      thumb
                        ? `<img src="${thumb}" alt="镜头 ${sh.shot_number}" style="width:112px; height:64px; object-fit:cover; border-radius:6px; flex-shrink:0; background:#141715;" />`
                        : ""
                    }
                    <div class="grow" style="min-width:0;">
                      <div class="spread" style="gap:8px; margin-bottom:4px; flex-wrap:wrap;">
                        <strong style="font-size:13px;">第 ${esc(sh.shot_number)} 镜 · ${esc(formatTimecode(sh.start_time))} - ${esc(formatTimecode(sh.end_time))}</strong>
                        <span class="micro">${esc(sh.shot_size || "未知")} · ${esc(sh.camera_angle || "未知")} · ${esc(sh.camera_movement || "未知")}</span>
                      </div>
                      <div style="font-size:12.5px; margin-bottom:2px;">${esc(sh.description || "")}</div>
                      ${sh.action ? `<div class="micro">动作：${esc(sh.action)}</div>` : ""}
                    </div>
                  </div>
                `;
              })
              .join("")}
          </div>
        `
            : ""
        }

      </div>
    `;
  }

  // 将四模块视听风格 Markdown 实时格式化为清爽易读的排版，并把 MM:SS 时间码变为可点击跳转徽章（文末 JSON 数据轨自动折叠）
  function renderNativeMarkdownHtml(md) {
    const raw = String(md || "").trim();
    if (!raw) {
      return `<div class="muted" style="font-size:13px;">正在等待模型流式输出...</div>`;
    }
    let displayPart = raw;
    let jsonPart = "";
    const jsonMatch = raw.match(/```json\s*([\s\S]*?)(?:```|$)/i);
    if (jsonMatch) {
      displayPart = raw.slice(0, jsonMatch.index).trim();
      jsonPart = (jsonMatch[1] || "").trim();
    }

    const formatInline = (text) => {
      let s = esc(text);
      s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      // 将 MM:SS 或 MM:SS.s 转为可点击跳转原视频的时间码按钮
      s = s.replace(/\b(\d{2}):(\d{2}(?:\.\d)?)\b/g, (full, mm, ss) => {
        const totalSec = Math.round((Number(mm) * 60 + Number(ss)) * 10) / 10;
        return `<button type="button" class="sw-btn sm" style="padding:1px 6px; font-size:11.5px; margin:0 2px; vertical-align:baseline;" onclick="SWApp.seekVideoTo(${totalSec})" title="点击跳转到 ${full} 播放">⏱ ${full}</button>`;
      });
      return s;
    };

    const lines = displayPart.split(/\r?\n/);
    const out = [];
    for (const line of lines) {
      const t = line.trim();
      if (!t) continue;
      if (/^#{1,4}\s+/.test(t)) {
        const title = t.replace(/^#{1,4}\s+/, "");
        out.push(
          `<div style="font-size:15px; font-weight:750; margin:14px 0 8px; padding-left:10px; border-left:3px solid var(--ac);">${formatInline(
            title
          )}</div>`
        );
      } else if (/^[-*•]\s+/.test(t)) {
        const body = t.replace(/^[-*•]\s+/, "");
        out.push(
          `<div style="display:flex; gap:8px; align-items:flex-start; margin:5px 0; font-size:13.5px; line-height:1.68;"><span style="color:var(--ac); font-weight:700;">•</span><div class="grow">${formatInline(
            body
          )}</div></div>`
        );
      } else {
        out.push(`<div style="margin:6px 0; font-size:13.5px; line-height:1.68;">${formatInline(t)}</div>`);
      }
    }
    if (jsonPart) {
      out.push(
        `<details style="margin-top:12px; border-top:1px solid var(--line); padding-top:8px;">
          <summary style="cursor:pointer; font-size:12px; color:var(--muted);">展开下游自动化剪辑 JSON 数据轨（pyJianYingDraft 兼容）</summary>
          <pre style="margin:8px 0 0; padding:10px; border-radius:8px; background:var(--soft); font-size:12px; overflow:auto; max-height:200px;">${esc(jsonPart)}</pre>
        </details>`
      );
    }
    return out.join("");
  }

  function renderVideoFramesHtml() {
    if (!SW.videoObjectUrl) {
      return `<p class="muted" style="margin:0;">选择本地视频后，浏览器将自动检测每次场景切换并截取关键帧（纯本地运行、0 Token、不上传服务器）。</p>`;
    }
    if (SW.videoExtracting) {
      return `
        <div class="sw-notice" style="display:flex; align-items:center; justify-content:space-between; gap:10px;">
          <span id="swVideoExtractProgress">${esc(SW.videoExtractProgress || "正在智能检测场景切换...")}</span>
          <span class="micro">纯浏览器本地检测 · 0 Token</span>
        </div>
      `;
    }
    if (!SW.videoFrames.length) {
      return `<p class="muted" style="margin:0;">暂未检测到关键帧，可点击「重新检测」重试，或直接播放下方视频。</p>`;
    }
    const starredCount = SW.videoFrames.filter(
      (f) => f.starred || (f.tag && f.tag.trim()) || (f.note && f.note.trim())
    ).length;
    const avgSec =
      SW.videoDuration > 0
        ? Math.max(0.5, Math.round((SW.videoDuration / SW.videoFrames.length) * 10) / 10)
        : 0;
    return `
      <div class="stack" style="gap:12px;">
        <div class="spread" style="flex-wrap:wrap; gap:10px;">
          <div class="row" style="gap:8px; flex-wrap:wrap;">
            <strong style="font-size:15px;">智能检测场景关键帧（${SW.videoFrames.length} 个场景${avgSec ? ` · 约 ${avgSec}s/镜` : ""}）</strong>
            <span class="micro">${starredCount > 0 ? `已标记 ${starredCount} 个重点场景` : "点选重点场景可补充说明，不写也能直接带入创作"}</span>
          </div>
          <div class="row" style="gap:6px; flex-wrap:wrap;">
            ${Object.entries(VIDEO_SENSITIVITY_MAP)
              .map(
                ([key, item]) =>
                  `<button type="button" class="sw-choice ${SW.videoSensitivity === key ? "on" : ""}" style="padding:4px 10px; font-size:12px;" onclick="SWApp.setVideoSensitivity('${key}')">${item.label}</button>`
              )
              .join("")}
            <button type="button" class="sw-btn sm" onclick="SWApp.captureCurrentVideoFrame()" title="把播放器当前画面补充进关键帧列表">+ 截取当前帧</button>
            <button type="button" class="sw-btn sm" onclick="SWApp.reExtractVideoFrames()">重新检测</button>
            <button type="button" class="sw-btn main sm" onclick="SWApp.analyzeVideoStyleByVision()" ${
              SW.videoStyleLoading || SW.videoNativeLoading ? "disabled" : ""
            } title="前端自动拼 1 张 3x3 关键帧拼图，免费快速分析画面风格">${
              SW.videoStyleLoading ? "⏳ 9帧分析中..." : "✨ 9帧快速看图"
            }</button>
            <button type="button" class="sw-btn main sm" onclick="SWApp.analyzeNativeVideoByQwen()" ${
              SW.videoNativeLoading || SW.videoStyleLoading ? "disabled" : ""
            } title="调用通义千问原生视频模型（qwen-omni-turbo），同时分析完整视频画面与音轨，输出四模块视听风格报告">${
              SW.videoNativeLoading ? "⏳ 原生视频深度拆解中..." : "🎬 原生视频深度拆解（画面+音频）"
            }</button>
          </div>
        </div>

        ${SW.videoNativeError ? `<div class="sw-notice err">${esc(SW.videoNativeError)}</div>` : ""}

        ${(() => {
          const hasNative = !!(SW.videoNativeLoading || SW.videoNativeMarkdown);
          const hasVision = !!(SW.videoStyleLoading || SW.videoReport || SW.videoStyleCard);
          if (!hasNative && !hasVision) return "";

          // 当前激活的报告 Tab（若用户未手动切到有内容的 Tab，则保持用户选择）
          const activeTab = SW.videoReportTab === "vision" ? "vision" : "native";

          const nativeBadge = SW.videoNativeLoading
            ? "分析中..."
            : SW.videoNativeMarkdown
            ? SW.videoNativeModel || "已生成"
            : "未生成";
          const visionBadge = SW.videoStyleLoading
            ? "分析中..."
            : SW.videoReport || SW.videoStyleCard
            ? SW.videoStyleModel || "已生成"
            : "未生成";

          let bodyHtml = "";
          if (activeTab === "native") {
            if (hasNative) {
              bodyHtml = `
                <div class="stack" style="gap:10px;">
                  <div class="spread" style="flex-wrap:wrap; gap:8px;">
                    <strong style="font-size:15px;">🎬 原生视频深度视听拆解报告${SW.videoNativeModel ? `（${esc(SW.videoNativeModel)}）` : ""}</strong>
                    <span class="micro" id="swVideoNativeStatus">${
                      SW.videoNativeLoading
                        ? esc(SW.videoNativeStatus || "正在流式生成中...")
                        : "画面 + 音频联合分析 · 点击时间码可跳转原视频 · 已自动纳入拍摄参考"
                    }</span>
                  </div>
                  <div id="swVideoNativeBody" style="padding:12px 16px; border:1px solid var(--line); border-radius:10px; background:var(--card, #fff);">${renderNativeMarkdownHtml(
                    SW.videoNativeMarkdown
                  )}</div>
                </div>
              `;
            } else {
              bodyHtml = `
                <div class="spread" style="flex-wrap:wrap; gap:10px; padding:12px 14px; border:1px dashed var(--line); border-radius:10px; background:var(--card, #fff);">
                  <span class="micro">尚未生成原生视频深度视听拆解报告（同时分析画面 + 音频）</span>
                  <button type="button" class="sw-btn main sm" onclick="SWApp.analyzeNativeVideoByQwen()" ${
                    SW.videoNativeLoading || SW.videoStyleLoading ? "disabled" : ""
                  }>🎬 立即生成原生视频拆解</button>
                </div>
              `;
            }
          } else {
            if (SW.videoStyleLoading) {
              bodyHtml = `
                <div style="padding:16px; border:1px solid var(--line); border-radius:10px; background:var(--card, #fff);">
                  <span class="micro">⏳ 正在拼接 3×3 关键帧并调用视觉模型分析画面风格，请稍候...</span>
                </div>
              `;
            } else if (SW.videoReport) {
              bodyHtml = renderVideoReportHtml();
            } else if (SW.videoStyleCard) {
              bodyHtml = `
                <div style="border:1px solid var(--line); border-radius:10px; padding:12px 14px; background:var(--card, #fff);">
                  <div class="spread" style="margin-bottom:6px; gap:8px;">
                    <strong style="font-size:13.5px;">✨ 参考片风格与剪辑基因卡${SW.videoStyleModel ? `（${esc(SW.videoStyleModel)}）` : ""}</strong>
                    <span class="micro">已自动纳入拍摄参考，可随时微调</span>
                  </div>
                  <textarea class="sw-textarea" rows="5" style="font-size:12.5px;" oninput="SWApp.onVideoStyleCardInput(this.value)">${esc(
                    SW.videoStyleCard
                  )}</textarea>
                </div>
              `;
            } else {
              bodyHtml = `
                <div class="spread" style="flex-wrap:wrap; gap:10px; padding:12px 14px; border:1px dashed var(--line); border-radius:10px; background:var(--card, #fff);">
                  <span class="micro">尚未生成 9帧快速看图报告（3×3 关键帧拼图快速分析画面风格）</span>
                  <button type="button" class="sw-btn main sm" onclick="SWApp.analyzeVideoStyleByVision()" ${
                    SW.videoStyleLoading || SW.videoNativeLoading ? "disabled" : ""
                  }>✨ 立即生成9帧看图报告</button>
                </div>
              `;
            }
          }

          return `
            <div class="stack" style="gap:12px; border:1px solid var(--ac); border-radius:14px; padding:14px 16px; background:var(--soft);">
              <div class="row" style="gap:8px; flex-wrap:wrap; border-bottom:1px solid var(--line); padding-bottom:10px;">
                <button type="button" class="sw-choice ${activeTab === "native" ? "on" : ""}" style="padding:6px 12px; font-size:13px;" onclick="SWApp.setVideoReportTab('native')">
                  🎬 原生视频深度拆解 <span class="micro" style="margin-left:4px; opacity:0.85;">(${esc(nativeBadge)})</span>
                </button>
                <button type="button" class="sw-choice ${activeTab === "vision" ? "on" : ""}" style="padding:6px 12px; font-size:13px;" onclick="SWApp.setVideoReportTab('vision')">
                  ✨ 9帧快速看图报告 <span class="micro" style="margin-left:4px; opacity:0.85;">(${esc(visionBadge)})</span>
                </button>
              </div>
              ${bodyHtml}
            </div>
          `;
        })()}

        <div class="stack" style="gap:10px; border:1px solid var(--line); border-radius:12px; padding:10px 12px; background:var(--card, #fff);">
          <div class="spread" style="cursor:pointer; user-select:none; gap:8px;" onclick="SWApp.toggleVideoFramesCollapse()">
            <div class="row" style="gap:8px; flex-wrap:wrap;">
              <strong style="font-size:13.5px;">🎞️ 场景关键帧列表（共 ${SW.videoFrames.length} 帧${starredCount > 0 ? ` · 已标重点 ${starredCount} 帧` : ""}）</strong>
              <span class="micro">${SW.videoFramesCollapsed ? "已折叠，点击展开查看与标注" : "点击画面可跳转播放，支持折叠隐藏以快速操作底部按钮"}</span>
            </div>
            <button type="button" class="sw-btn sm" onclick="event.stopPropagation(); SWApp.toggleVideoFramesCollapse()">
              ${SW.videoFramesCollapsed ? `▸ 展开（${SW.videoFrames.length} 帧）` : "▾ 收起关键帧"}
            </button>
          </div>
          ${
            SW.videoFramesCollapsed
              ? ""
              : `
          <div class="sw-kf-grid">
            ${SW.videoFrames
              .map((f, idx) => {
                const isStar = !!(f.starred || (f.tag && f.tag.trim()) || (f.note && f.note.trim()));
                return `
                  <div class="sw-kf-card ${isStar ? "starred" : ""}">
                    <div class="sw-kf-thumb-wrap" onclick="SWApp.seekVideoTo(${Number(f.timeSec)})" title="点击跳转到 ${esc(formatTimecode(f.timeSec))} 播放">
                      ${f.dataUrl ? `<img class="sw-kf-thumb" src="${f.dataUrl}" alt="关键帧 ${esc(formatTimecode(f.timeSec))}" />` : ""}
                      <span class="sw-kf-badge">⏱ ${esc(formatTimecode(f.timeSec))}</span>
                      <button type="button" class="sw-kf-star ${isStar ? "on" : ""}" onclick="event.stopPropagation(); SWApp.toggleFrameStar(${idx})">${isStar ? "★ 重点" : "☆ 标重点"}</button>
                    </div>
                    <div class="sw-kf-body">
                      <div class="sw-kf-tags">
                        ${VIDEO_FRAME_TAGS.map(
                          (tag) =>
                            `<button type="button" class="sw-kf-tag ${f.tag === tag ? "on" : ""}" onclick="SWApp.setFrameTag(${idx}, '${tag}')">${tag}</button>`
                        ).join("")}
                      </div>
                      <input class="sw-input" style="padding:6px 9px; font-size:12.5px;" value="${esc(f.note || "")}" placeholder="可选：给这帧写一句说明..." oninput="SWApp.onFrameNoteInput(${idx}, this.value)" />
                    </div>
                  </div>
                `;
              })
              .join("")}
          </div>
          `
          }
        </div>

        <div class="spread" style="flex-wrap:wrap; gap:10px; padding-top:4px; border-top:1px solid var(--line);">
          <span class="micro">无需逐帧记笔记：不写说明也可直接一键带入创作</span>
          <div class="row" style="gap:8px; flex-wrap:wrap;">
            <button type="button" class="sw-btn sm" onclick="SWApp.copyVideoRef()">复制参考要点</button>
            <button type="button" class="sw-btn sm" onclick="SWApp.sendVideoRefToScript('text')">作为文案草稿带入</button>
            <button type="button" class="sw-btn main sm" onclick="SWApp.sendVideoRefToScript('notes')">作为拍摄参考带入创作 →</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderVideoNotesHtml() {
    if (!SW.videoNotes.length) {
      return `<p class="muted" style="margin:0;">暂无手动补充笔记（可选）。点击时间码可跳转视频位置。</p>`;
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
      </div>
    `;
  }

  function renderVideoView() {
    return `
      <div class="row" style="margin-bottom:14px;">
        <button class="sw-btn sm" onclick="SWApp.go('home')">← 返回工作台</button>
        <span class="muted">参考视频自动解析关键帧与重点标注</span>
      </div>
      <div class="sw-card stack">
        <h2 style="margin:0; font-size:24px;">参考视频关键帧自动解析</h2>
        <div class="sw-notice">
          纯浏览器本地自动抽关键帧（<strong>不上传服务器 · 0 Token</strong>）。选完视频后自动铺开关键画面，你只需对喜欢的几帧顺手点选标签或补一句说明，即可一键作为拍摄参考带入创作。
        </div>
        <div>
          <label class="sw-label" for="swLocalVideoFile">1. 选择本地参考视频（选中后自动解析关键帧）</label>
          <input id="swLocalVideoFile" type="file" accept="video/mp4,video/quicktime,video/webm,video/x-matroska" class="sw-input" onchange="SWApp.onLocalVideoSelected(this)" />
          ${SW.videoName ? `<div class="micro" style="margin-top:6px;">当前视频：${esc(SW.videoName)}</div>` : ""}
        </div>

        <video id="swVideoPreview" controls style="${SW.videoObjectUrl ? "display:block;" : "display:none;"} width:100%; max-height:320px; border-radius:12px; background:#141715;" ${SW.videoObjectUrl ? `src="${esc(SW.videoObjectUrl)}"` : ""}></video>

        <div id="swVideoFramesArea">${renderVideoFramesHtml()}</div>

        <details ${SW.videoNotes.length ? "open" : ""} style="border:1px solid var(--line); border-radius:11px; padding:10px 14px; background:var(--soft);">
          <summary style="cursor:pointer; font-size:13.5px; font-weight:650;">可选：手动补充任意时间码笔记${SW.videoNotes.length ? `（已记 ${SW.videoNotes.length} 条）` : ""}</summary>
          <div class="stack" style="margin-top:10px;">
            <div class="row">
              <input id="swVideoNoteInput" class="sw-input grow" placeholder="记一条自由观察（自动附带当前播放时间码）" onkeydown="if(event.key==='Enter'){event.preventDefault();SWApp.addVideoNote();}" />
              <button type="button" class="sw-btn main sm" onclick="SWApp.addVideoNote()">记一条笔记</button>
            </div>
            <div id="swVideoNotesArea">${renderVideoNotesHtml()}</div>
          </div>
        </details>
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
      let lastSceneBlock = "";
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
              const sb = (s.scene_block || "").trim();
              let blockHeader = "";
              if (sb && sb !== lastSceneBlock) {
                lastSceneBlock = sb;
                blockHeader = `<div style="margin-top:8px; padding:6px 10px; border-radius:8px; background:var(--soft); font-size:12.5px; font-weight:650; color:var(--ac);">🎬 ${esc(sb)}</div>`;
              }
              return `
                ${blockHeader}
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
          <button class="sw-btn sm" onclick="SWApp.copyPureVoiceover()">复制纯口播稿</button>
          <button class="sw-btn sm" onclick="SWApp.copyFullPlanText()">复制清单文字</button>
          ${!isDemo ? `<button class="sw-btn sm" onclick="SWApp.exportDirectorXlsx()">导出完整导演分镜 Excel</button>` : ""}
        </div>
      </div>

      ${(() => {
        const plan = ep.plan || {};
        const summary = (plan.continuity && plan.continuity.episode_summary) || "";
        const coverCopy = plan.cover_copy || "";
        const directingNotes = plan.directing_notes || "";
        const setupOrder = Array.isArray(plan.camera_setup_order) ? plan.camera_setup_order.filter(Boolean) : [];
        // 按 scene_block 汇总全片段落结构
        const sceneGroups = [];
        shots.forEach((s) => {
          const name = (s.scene_block || "").trim() || "主体段落";
          const last = sceneGroups[sceneGroups.length - 1];
          const sec = Number(s.estimated_duration_sec) || 3;
          if (last && last.name === name) {
            last.endShot = s.shot_id;
            last.count += 1;
            last.sec += sec;
          } else {
            sceneGroups.push({ name, startShot: s.shot_id, endShot: s.shot_id, count: 1, sec });
          }
        });
        const hasOverview = summary || coverCopy || directingNotes || setupOrder.length || sceneGroups.length;
        if (!hasOverview) return "";
        return `
          <div class="sw-card stack" style="margin-bottom:14px; gap:10px; border:1px solid var(--ac); background:var(--soft);">
            <div class="spread" style="cursor:pointer; user-select:none; gap:8px;" onclick="SWApp.toggleShotOverview()">
              <div class="row" style="gap:8px; flex-wrap:wrap;">
                <strong style="font-size:14.5px;">📋 整体拍摄内容总览</strong>
                <span class="micro">共 ${shots.length} 镜 · 约 ${Math.round(totalSec)} 秒${sceneGroups.length > 1 ? ` · 分 ${sceneGroups.length} 个段落` : ""}</span>
              </div>
              <button type="button" class="sw-btn sm" onclick="event.stopPropagation(); SWApp.toggleShotOverview()">
                ${SW.shotOverviewCollapsed ? "▸ 展开总览" : "▾ 收起总览"}
              </button>
            </div>
            ${
              SW.shotOverviewCollapsed
                ? ""
                : `
              <div class="stack" style="gap:8px; padding:10px 12px; border-radius:10px; border:1px solid var(--line); background:var(--card, #fff); font-size:13.5px; line-height:1.6;">
                ${summary ? `<div><strong>核心看点：</strong>${esc(summary)}</div>` : ""}
                ${coverCopy ? `<div><strong>推荐封面文案：</strong><span style="color:var(--ac); font-weight:600;">${esc(coverCopy)}</span></div>` : ""}
                ${directingNotes ? `<div><strong>整体拍摄思路：</strong>${esc(directingNotes)}</div>` : ""}
                ${
                  sceneGroups.length
                    ? `
                  <div>
                    <div class="row" style="gap:8px; align-items:center; flex-wrap:wrap;">
                      <strong>全片段落结构（${sceneGroups.length} 个段落）：</strong>
                      <button type="button" class="sw-btn sm" style="padding:2px 8px; font-size:12px;" onclick="SWApp.toggleShotSceneGroups()">
                        ${SW.shotSceneGroupsCollapsed ? "▸ 展开段落" : "▾ 收起段落"}
                      </button>
                    </div>
                    ${
                      SW.shotSceneGroupsCollapsed
                        ? ""
                        : `
                      <div class="row" style="gap:6px; flex-wrap:wrap; margin-top:6px;">
                        ${sceneGroups
                          .map(
                            (g) =>
                              `<span class="sw-pill" style="font-size:12px;">${esc(g.name)}（第${g.startShot}${g.endShot !== g.startShot ? `-${g.endShot}` : ""}镜 · 约${Math.round(g.sec)}s）</span>`
                          )
                          .join("")}
                      </div>
                    `
                    }
                  </div>
                `
                    : ""
                }
                ${
                  setupOrder.length
                    ? `
                  <div>
                    <strong>推荐拍摄顺序（按场景/拍法归组）：</strong>
                    <ul style="margin:4px 0 0 18px; padding:0;">
                      ${setupOrder.map((item) => `<li>${esc(item)}</li>`).join("")}
                    </ul>
                  </div>
                `
                    : ""
                }
              </div>
            `
            }
          </div>
        `;
      })()}

      ${bodyHtml}
    `;
  }

  function renderKnowledgeView() {
    const d = SW.knowledgeDraft;
    const quota = getQuotaSummary();
    return `
      <div class="row" style="margin-bottom:14px;">
        <button class="sw-btn sm" onclick="SWApp.go('home')">← 返回工作台</button>
        <span class="muted">🎓 讲清一个知识点 · 自动套用「提问 → 演示 → 解释 → 自测含答案」</span>
      </div>
      <div class="sw-card stack">
        <div class="spread" style="flex-wrap:wrap; gap:10px;">
          <div>
            <h2 style="margin:0; font-size:24px;">讲清一个知识点</h2>
            <p class="muted" style="margin:4px 0 0;">产出可直接朗读的纯口播稿、分段板书/画面提示与自测题标准答案。</p>
          </div>
          <div class="row">
            <button class="sw-btn sm" onclick="SWApp.fillKnowledgeDemo()">填入三年级分数课示例</button>
            <button class="sw-btn sm" onclick="SWApp.openKnowledgeDemo()">直接体验示例成品</button>
          </div>
        </div>
        ${
          SW.user && !quota.isUnlimited
            ? `<div class="sw-notice">本次一步生成教学录制清单消耗 <strong>1 次</strong>额度（当前剩余 <strong>${quota.remaining} 次</strong>）。带入示例、编辑与复制全部免费。</div>`
            : ""
        }
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:12px;">
          <div>
            <label class="sw-label">教学对象 *</label>
            <input class="sw-input" value="${esc(d.audience)}" oninput="SWApp.setKnowledgeField('audience', this.value)" placeholder="如：小学三年级学生" />
          </div>
          <div>
            <label class="sw-label">核心知识点 *</label>
            <input class="sw-input" value="${esc(d.topic)}" oninput="SWApp.setKnowledgeField('topic', this.value)" placeholder="如：为什么同样大的饼，1/3 比 1/4 大" />
          </div>
          <div>
            <label class="sw-label">目标时长（秒）</label>
            <input class="sw-input" type="number" min="15" max="600" value="${Number(d.duration || 60)}" oninput="SWApp.setKnowledgeField('duration', Number(this.value) || 60)" />
          </div>
        </div>
        <div>
          <label class="sw-label">希望学生学会什么 *</label>
          <input class="sw-input" value="${esc(d.goal)}" oninput="SWApp.setKnowledgeField('goal', this.value)" placeholder="如：理解同样大小、平均分、各取一份三个条件，会比较 1/5 和 1/6" />
        </div>
        <div>
          <label class="sw-label">录制方式</label>
          <div class="choices">
            ${["纸笔俯拍", "真人讲解", "课件录屏"]
              .map(
                (m) => `<button type="button" class="sw-choice ${d.recordMode === m ? "on" : ""}" onclick="SWApp.setKnowledgeField('recordMode', '${m}', true)">${m}</button>`
              )
              .join("")}
          </div>
        </div>
        <div>
          <label class="sw-label">可选：教案要点、例题或学生常见误区</label>
          <textarea class="sw-textarea" rows="3" oninput="SWApp.setKnowledgeField('extra', this.value)" placeholder="如：学生容易只看分母数字 4 > 3，误以为 1/4 更大">${esc(d.extra)}</textarea>
        </div>
        <div class="row" style="justify-content:space-between; flex-wrap:wrap;">
          <button class="sw-btn sm" onclick="SWApp.copyKnowledgeToEnrollment()">另存为招生介绍（复用例题）→</button>
          <button class="sw-btn main" onclick="SWApp.submitKnowledgeTask()" ${SW.user && !quota.canGenerate ? "disabled" : ""}>生成教学录制清单${SW.user && !quota.isUnlimited ? "（消耗 1 次）" : ""}</button>
        </div>
      </div>
    `;
  }

  function renderEnrollmentView() {
    const d = SW.enrollmentDraft;
    const quota = getQuotaSummary();
    return `
      <div class="row" style="margin-bottom:14px;">
        <button class="sw-btn sm" onclick="SWApp.go('home')">← 返回工作台</button>
        <span class="muted">📢 介绍一门课 · 严格基于老师确认的真实事实，零虚假承诺</span>
      </div>
      <div class="sw-card stack">
        <div class="spread" style="flex-wrap:wrap; gap:10px;">
          <div>
            <h2 style="margin:0; font-size:24px;">介绍一门课（招生宣传）</h2>
            <p class="muted" style="margin:4px 0 0;">输出「家长的问题 → 课堂示范 → 适合谁 → 下一步」，未填的价格/名额绝不凭空编造。</p>
          </div>
          <button class="sw-btn sm" onclick="SWApp.fillEnrollmentDemo()">填入试听课示例</button>
        </div>
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:12px;">
          <div>
            <label class="sw-label">适用对象 *</label>
            <input class="sw-input" value="${esc(d.audience)}" oninput="SWApp.setEnrollmentField('audience', this.value)" placeholder="如：小学三年级数学基础薄弱的孩子" />
          </div>
          <div>
            <label class="sw-label">真实课堂做法 *</label>
            <input class="sw-input" value="${esc(d.practice)}" oninput="SWApp.setEnrollmentField('practice', this.value)" placeholder="如：用画圆涂色直观讲清分数大小" />
          </div>
          <div>
            <label class="sw-label">可选咨询方式（留空则正文不提及）</label>
            <input class="sw-input" value="${esc(d.contact)}" oninput="SWApp.setEnrollmentField('contact', this.value)" placeholder="如：私信咨询免费试听" />
          </div>
        </div>
        <div>
          <label class="sw-label">家长常问的问题</label>
          <input class="sw-input" value="${esc(d.parentFaq)}" oninput="SWApp.setEnrollmentField('parentFaq', this.value)" placeholder="如：孩子总记不住分数比大小，刷题也没用怎么办？" />
        </div>
        <div>
          <label class="sw-label">已确认的课程事实（仅写确认过的事实，缺项请留空）</label>
          <textarea class="sw-textarea" rows="3" oninput="SWApp.setEnrollmentField('facts', this.value)" placeholder="例如：每周六上午 9:00 直播互动小班（未确认的价格/提分案例请留空）">${esc(d.facts)}</textarea>
        </div>
        <div class="row" style="justify-content:flex-end;">
          <button class="sw-btn main" onclick="SWApp.submitEnrollmentTask()" ${SW.user && !quota.canGenerate ? "disabled" : ""}>生成招生介绍清单${SW.user && !quota.isUnlimited ? "（消耗 1 次）" : ""}</button>
        </div>
      </div>
    `;
  }

  function renderAnimationView() {
    const d = SW.animationDraft;
    const quota = getQuotaSummary();
    let totalClipSec = 0;
    const clipRows = SW.clipList.map((c, i) => {
      const dur = Math.max(0, Math.round((Number(c.outSec) - Number(c.inSec)) * 10) / 10);
      const start = Math.round(totalClipSec * 10) / 10;
      const end = Math.round((start + dur) * 10) / 10;
      totalClipSec = end;
      return { ...c, dur, start, end, idx: i };
    });

    const subHtml =
      SW.animationSubTab === "story"
        ? `<div class="stack">
            <div class="spread" style="flex-wrap:wrap; gap:8px;">
              <span class="muted">每镜独立输出完整首帧提示词（含固定角色外观，不写“同上”）、动作提示词与结束状态。</span>
              <div class="row">
                <button class="sw-btn sm" onclick="SWApp.fillAnimationDemo()">填入机器人开礼盒示例</button>
                <button class="sw-btn sm" onclick="SWApp.openAnimationDemo()">直接体验示例成品</button>
              </div>
            </div>
            <div>
              <label class="sw-label">故事内容 *</label>
              <textarea class="sw-textarea" rows="3" oninput="SWApp.setAnimationField('story', this.value)" placeholder="如：蓝色圆头机器人靠近闭合的红盒子，右手抬起盒盖，一颗金色星星从盒中缓缓升起。">${esc(d.story)}</textarea>
            </div>
            <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:12px;">
              <div>
                <label class="sw-label">总时长（秒）</label>
                <input class="sw-input" type="number" min="5" max="180" value="${Number(d.duration || 15)}" oninput="SWApp.setAnimationField('duration', Number(this.value) || 15)" />
              </div>
              <div>
                <label class="sw-label">画幅比例</label>
                <input class="sw-input" value="${esc(d.ratio)}" oninput="SWApp.setAnimationField('ratio', this.value)" />
              </div>
              <div>
                <label class="sw-label">画风</label>
                <input class="sw-input" value="${esc(d.style)}" oninput="SWApp.setAnimationField('style', this.value)" />
              </div>
            </div>
            <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:12px;">
              <div>
                <label class="sw-label">固定主角外观设定 *</label>
                <input class="sw-input" value="${esc(d.characterSpec)}" oninput="SWApp.setAnimationField('characterSpec', this.value)" placeholder="如：蓝色圆头小机器人，胸口有发光黄色圆灯" />
              </div>
              <div>
                <label class="sw-label">固定道具设定</label>
                <input class="sw-input" value="${esc(d.propSpec)}" oninput="SWApp.setAnimationField('propSpec', this.value)" placeholder="如：红色方形礼盒，盒内有发光金色星星" />
              </div>
              <div>
                <label class="sw-label">固定场景与光影</label>
                <input class="sw-input" value="${esc(d.sceneSpec)}" oninput="SWApp.setAnimationField('sceneSpec', this.value)" placeholder="如：暖光木质桌面，柔和景深" />
              </div>
            </div>
            <div class="row" style="justify-content:flex-end;">
              <button class="sw-btn main" onclick="SWApp.submitAnimationTask()" ${SW.user && !quota.canGenerate ? "disabled" : ""}>生成逐镜 AI 提示词清单${SW.user && !quota.isUnlimited ? "（消耗 1 次）" : ""}</button>
            </div>
          </div>`
        : `<div class="stack">
            <div class="spread" style="flex-wrap:wrap; gap:8px;">
              <div>
                <strong>已有 AI 片段剪辑清单（成片总长：${totalClipSec.toFixed(1)} 秒）</strong>
                <div class="muted" style="font-size:13px;">入/出点使用源片时间（0.1 秒精度），调换顺序只重算成片时间，不改源片截取点。</div>
              </div>
              <div class="row">
                <button class="sw-btn sm" onclick="SWApp.addClipRow()">+ 添加片段</button>
                <button class="sw-btn main sm" onclick="SWApp.exportClipsCsv()">导出 CSV 剪辑表</button>
              </div>
            </div>
            <div class="stack" style="gap:10px;">
              ${clipRows
                .map(
                  (c) => `
                <div class="sw-card" style="padding:12px; background:var(--soft);">
                  <div class="spread" style="margin-bottom:8px; flex-wrap:wrap; gap:6px;">
                    <strong>镜 #${c.idx + 1} · 成片 ${formatTimecode(c.start)}–${formatTimecode(c.end)}（${c.dur.toFixed(1)}s）</strong>
                    <div class="row" style="gap:6px;">
                      ${c.idx > 0 ? `<button class="sw-btn sm" onclick="SWApp.moveClip(${c.idx}, -1)">↑ 上移</button>` : ""}
                      ${c.idx < clipRows.length - 1 ? `<button class="sw-btn sm" onclick="SWApp.moveClip(${c.idx}, 1)">↓ 下移</button>` : ""}
                      <button class="sw-btn danger sm" onclick="SWApp.removeClip(${c.idx})">删除</button>
                    </div>
                  </div>
                  <div style="display:grid; grid-template-columns:2fr 1fr 1fr; gap:8px; margin-bottom:8px;">
                    <input class="sw-input" value="${esc(c.fileName)}" onchange="SWApp.updateClip(${c.idx}, 'fileName', this.value)" placeholder="本地素材文件名" />
                    <input class="sw-input" type="number" step="0.1" min="0" value="${c.inSec}" onchange="SWApp.updateClip(${c.idx}, 'inSec', Number(this.value))" placeholder="入点(秒)" />
                    <input class="sw-input" type="number" step="0.1" min="0.1" value="${c.outSec}" onchange="SWApp.updateClip(${c.idx}, 'outSec', Number(this.value))" placeholder="出点(秒)" />
                  </div>
                  <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px;">
                    <input class="sw-input" value="${esc(c.voiceover)}" onchange="SWApp.updateClip(${c.idx}, 'voiceover', this.value)" placeholder="配音/旁白" />
                    <input class="sw-input" value="${esc(c.subtitle)}" onchange="SWApp.updateClip(${c.idx}, 'subtitle', this.value)" placeholder="画面字幕" />
                  </div>
                </div>`
                )
                .join("")}
            </div>
          </div>`;

    return `
      <div class="row" style="margin-bottom:14px;">
        <button class="sw-btn sm" onclick="SWApp.go('home')">← 返回工作台</button>
        <span class="muted">🎨 AI 动画与剪辑辅助</span>
      </div>
      <div class="sw-card stack">
        <div class="spread" style="flex-wrap:wrap; gap:10px;">
          <h2 style="margin:0; font-size:24px;">AI 动画与剪辑辅助</h2>
          <div class="choices">
            <button class="sw-choice ${SW.animationSubTab === "story" ? "on" : ""}" onclick="SWApp.setAnimationSubTab('story')">1. 从故事准备生成素材</button>
            <button class="sw-choice ${SW.animationSubTab === "clips" ? "on" : ""}" onclick="SWApp.setAnimationSubTab('clips')">2. 已有片段，安排剪辑</button>
          </div>
        </div>
        ${subHtml}
      </div>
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
    else if (SW.view === "knowledge") root.innerHTML = renderKnowledgeView();
    else if (SW.view === "enrollment") root.innerHTML = renderEnrollmentView();
    else if (SW.view === "animation") root.innerHTML = renderAnimationView();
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
    SW.genStreamText = "";
    SW.genStageText = "正在连接大模型，准备拆解逐镜拍摄清单...";
    SW.lastError = "";
    SW.abortCtrl = new AbortController();
    const inputSig = JSON.stringify({
      promptVer: "simple_v7",
      text,
      duration: Number(SW.scriptDraft.duration) || 30,
      people: SW.scriptDraft.people || "",
      device: SW.scriptDraft.device || "",
      title: (SW.scriptDraft.title || "").trim(),
      notes: (SW.scriptDraft.notes || "").trim(),
      taskMode: SW.scriptDraft.taskMode || "drama",
      taskMeta: SW.scriptDraft.taskMeta || {},
    });
    // 若输入内容变化则生成新任务 ID，原样刷新重试则复用持久化的任务 ID
    if (!SW.scriptDraft.pendingClientTaskId || SW.scriptDraft.pendingInputSig !== inputSig) {
      SW.scriptDraft.pendingClientTaskId = `sw_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
      SW.scriptDraft.pendingInputSig = inputSig;
      saveLocalDraft();
    }
    SW.pendingClientTaskId = SW.scriptDraft.pendingClientTaskId;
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
      const effectiveTaskMode =
        !SW.scriptDraft.taskMode || SW.scriptDraft.taskMode === "drama"
          ? "simple_shoot"
          : SW.scriptDraft.taskMode;
      const targetDur = Number(SW.scriptDraft.duration) || 30;
      const minShots = Math.max(8, Math.min(28, Math.round(targetDur / 7)));
      const maxShots = Math.max(minShots + 6, Math.min(40, Math.round(targetDur / 3.5)));
      const simpleGuide = [
        "【本次拍摄实操约束】",
        `- 拍摄条件：${SW.scriptDraft.people}，使用设备：${SW.scriptDraft.device}，请确保所有机位和运镜都能用该设备轻松拍出。`,
        `- 镜数与节奏：目标总时长约 ${targetDur} 秒，请按参考片的快慢节奏合理安排 ${minShots}~${maxShots} 个镜头（开场黄金钩子/混剪段落用 1.5~3 秒快切，情绪/风景段落用 4~7 秒慢镜，严禁每镜都拉成 7~10 秒的平铺流水账）。`,
      ].join("\n");
      const userNotes = (SW.scriptDraft.notes || "").trim();
      const mergedExtraNotes = userNotes ? `${userNotes}\n\n${simpleGuide}` : simpleGuide;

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
          extra_notes: mergedExtraNotes,
          client_task_id: SW.pendingClientTaskId,
          task_mode: effectiveTaskMode,
          task_meta: SW.scriptDraft.taskMeta || {},
        }),
      });
      if (!genRes.ok) {
        const e = await genRes.json().catch(() => ({}));
        if (genRes.status === 409 && !String(e.detail || "").includes("正在进行中")) {
          SW.pendingClientTaskId = "";
          SW.scriptDraft.pendingClientTaskId = "";
          SW.scriptDraft.pendingInputSig = "";
          saveLocalDraft();
        }
        throw new Error(e.detail || `生成失败（HTTP ${genRes.status}）`);
      }

      const reader = genRes.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buf = "";
      let donePayload = null;
      let isReplayed = false;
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
          if (evt === "meta" && obj.replayed) isReplayed = true;
          if (evt === "chunk" && obj.text) {
            SW.genStreamText += obj.text;
            SW.genStageText = `AI 正在实时流式输出（已生成 ${SW.genStreamText.length} 字）...`;
            const nowTs = Date.now();
            if (!SW._lastStreamRenderTs || nowTs - SW._lastStreamRenderTs >= 120) {
              SW._lastStreamRenderTs = nowTs;
              const box = document.getElementById("swGenStreamBox");
              if (box) {
                box.innerHTML = formatStreamShotsHtml(SW.genStreamText);
                box.scrollTop = box.scrollHeight;
              }
            }
            const cntEl = document.getElementById("swGenCharCount");
            if (cntEl) cntEl.textContent = `已输出 ${SW.genStreamText.length} 字`;
            const progEl = document.getElementById("swGenProgress");
            if (progEl) progEl.textContent = SW.genStageText;
          } else if (evt === "status" || evt === "progress") {
            const msg = obj.message || obj.status || "";
            if (msg) {
              SW.genStageText = msg;
              const progEl = document.getElementById("swGenProgress");
              if (progEl) progEl.textContent = msg;
            }
          }
          if (evt === "error" || evt === "incomplete") throw new Error(obj.detail || obj.message || "模型生成未完成，本次未扣次");
          if (evt === "done") donePayload = obj;
        }
      }
      if (!donePayload || !donePayload.plan) {
        throw new Error("连接提前结束，未收到完整分镜结果；请刷新或前往「我的作品」核对是否已生成。");
      }

      SW.genStreamText = "";
      SW.genStageText = "";

      const epFilename = donePayload.episode_file || donePayload.filename || "";
      SW.pendingClientTaskId = "";
      SW.scriptDraft.pendingClientTaskId = "";
      SW.scriptDraft.pendingInputSig = "";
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
        version_label: parseEpisodeVersion({ filename: epFilename, version: donePayload.version }),
        task_mode: donePayload.task_mode || SW.scriptDraft.taskMode || "drama",
        task_meta: donePayload.task_meta || SW.scriptDraft.taskMeta || {},
        title: donePayload.plan.episode_title || autoTitle,
        plan: donePayload.plan,
      };
      SW.activeEpisodeList = epFilename ? [{ filename: epFilename, episode_title: SW.activeEpisode.title, episode_label: SW.activeEpisode.episode_label, version: donePayload.version || 1 }] : [];
      SW.activeShotIdx = 0;
      SW.shotTab = targetTab;
      SW.generating = false;
      SW.genStatus = "success";
      // 重放已有结果时保留原拍摄进度，绝不写入空进度覆盖！
      if (!isReplayed) {
        saveProgressState(pid, epFilename, { done_shots: {}, retake_shots: {}, current_shot_idx: 0, view_mode: targetTab }, true);
      }
      toast(isReplayed ? "已为你恢复原生成结果！" : "拍摄清单已生成！");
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

  // 先流式生成全量口播文案 + 整体 BGM 推荐，满意后再拆逐镜（极省 Token）
  async function expandFullCopyAndBgm() {
    if (SW.generating) return;
    if (SW.deployMode === "public" && !SW.user) {
      if (window.FMAuth && typeof window.FMAuth.openAuth === "function") {
        window.FMAuth.openAuth("login", window.location.pathname + window.location.hash);
      }
      return;
    }
    const rawText = (SW.scriptDraft.text || "").trim();
    if (rawText.length < 5) {
      toast("请先输入至少 5 个字的行程或想法大纲");
      return;
    }
    const dur = Number(SW.scriptDraft.duration) || 60;
    const notesPart = (SW.scriptDraft.notes || "").trim();
    const userPrompt = [
      `请把下面这段简短想法/行程，扩写成一篇适合约 ${dur} 秒（${SW.scriptDraft.people} / ${SW.scriptDraft.device}）拍摄的【全量口播/旁白文案 + 整体 BGM 推荐】。`,
      "要求：",
      "1. 第一部分先写【整体 BGM 推荐】：1~2 句话给出具体曲风、情绪、节奏及前后段切歌建议。",
      "2. 第二部分写【全量口播/旁白文案】：按段落写出自然、松弛、接地气的口语文案（每段标注大概画面/场景，方便后续直接拆逐镜）。",
      "3. 语言简练易懂、不要输出 JSON 代码块、不要写废话开场白。",
      notesPart ? `\n参考风格与节奏：\n${notesPart.slice(0, 600)}` : "",
      `\n我的想法/行程：\n${rawText}`,
    ].join("\n");

    SW.generating = true;
    SW.genStatus = "running";
    SW.genStageText = "正在流式扩写全量口播文案与 BGM 推荐...";
    SW.lastError = "";
    SW.abortCtrl = new AbortController();
    renderAll();

    let reply = "";
    try {
      const res = await fetch("/api/drama/assistant/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: SW.abortCtrl.signal,
        body: JSON.stringify({
          preset_id: "chief_writer",
          include_project_context: false,
          messages: [{ role: "user", content: userPrompt }],
        }),
      });
      if (!res.ok) {
        const e = await res.json().catch(() => ({}));
        throw new Error(e.detail || `扩写失败（HTTP ${res.status}）`);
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
          if (evt === "error" || evt === "incomplete") throw new Error(obj.message || obj.detail || "扩写未完成");
          if (evt === "delta" && obj.content) {
            reply += obj.content;
            const ta = document.getElementById("swScriptText");
            if (ta) {
              ta.value = reply;
              ta.scrollTop = ta.scrollHeight;
            }
          }
        }
      }
      const cleaned = reply.replace(/```json[\s\S]*?(```|$)/gi, "").trim();
      if (cleaned) {
        SW.scriptDraft.text = cleaned;
        SW.scriptDraft.pendingClientTaskId = "";
        SW.scriptDraft.pendingInputSig = "";
        saveLocalDraft();
        toast("已生成全量口播文案与 BGM 推荐，可直接修改后再生成拍摄清单");
      }
      SW.genStatus = "success";
    } catch (err) {
      if (err && err.name === "AbortError") {
        SW.genStatus = "aborted";
        toast("已停止扩写");
      } else {
        SW.genStatus = "error";
        SW.lastError = (err && err.message) || "扩写失败，请稍后重试";
      }
    } finally {
      SW.generating = false;
      SW.genStageText = "";
      SW.abortCtrl = null;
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
    clearScriptGenCache() {
      // 清除前端幂等任务缓存，确保下次点击「生成拍摄清单」重新调用大模型
      SW.pendingClientTaskId = "";
      SW.scriptDraft.pendingClientTaskId = "";
      SW.scriptDraft.pendingInputSig = "";
      SW.genStreamText = "";
      SW.lastError = "";
      saveLocalDraft();
      renderAll();
      toast("已清除生成缓存，再次点击「生成拍摄清单」将重新调用大模型");
    },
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
    expandFullCopyAndBgm,
    generateIdeaDraft,
    sendIdeaToScript() {
      if ((SW.scriptDraft.text || "").trim() && !window.confirm("带入剧本草稿将创建新草稿并替换「我有文案」中已有内容，是否继续？")) return;
      SW.scriptDraft.text = SW.ideaDraft.result;
      // 换题材新建草稿时，清空旧标题、旧额外要求、旧项目绑定与旧任务 ID，防止跨作品污染
      SW.scriptDraft.title = "";
      SW.scriptDraft.notes = "";
      SW.scriptDraft.projectId = "";
      SW.scriptDraft.pendingClientTaskId = "";
      SW.scriptDraft.pendingInputSig = "";
      SW.scriptDraft.taskMode = "drama";
      SW.scriptDraft.taskMeta = {};
      SW.pendingClientTaskId = "";
      saveLocalDraft();
      toast("已带入新草稿，确认参数后点击生成即可");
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
      SW.videoFile = file;
      SW.videoName = file.name || "本地视频";
      SW.videoKey = `${file.name}_${file.size}_${file.lastModified}`;
      SW.videoDuration = 0;
      SW.videoStyleCard = "";
      loadVideoReport(SW.videoKey);
      loadVideoNotes(SW.videoKey);
      video.src = SW.videoObjectUrl;
      video.style.display = "block";
      const notesBox = document.getElementById("swVideoNotesArea");
      if (notesBox) notesBox.innerHTML = renderVideoNotesHtml();
      extractLocalVideoFrames(SW.videoObjectUrl, SW.videoSensitivity);
    },
    setVideoSensitivity(sensKey) {
      if (!VIDEO_SENSITIVITY_MAP[sensKey]) return;
      SW.videoSensitivity = sensKey;
      if (SW.videoObjectUrl) {
        extractLocalVideoFrames(SW.videoObjectUrl, SW.videoSensitivity);
      }
    },
    reExtractVideoFrames() {
      if (SW.videoObjectUrl) {
        extractLocalVideoFrames(SW.videoObjectUrl, SW.videoSensitivity);
      }
    },
    onVideoStyleCardInput(val) {
      SW.videoStyleCard = val;
    },
    setVideoReportTab(tab) {
      // 切换视频拆解报告展示 Tab（native | vision）
      SW.videoReportTab = tab === "vision" ? "vision" : "native";
      const box = document.getElementById("swVideoFramesArea");
      if (box) box.innerHTML = renderVideoFramesHtml();
    },
    toggleVideoFramesCollapse() {
      // 折叠或展开关键帧图片网格，方便快速访问底部操作按钮
      SW.videoFramesCollapsed = !SW.videoFramesCollapsed;
      const box = document.getElementById("swVideoFramesArea");
      if (box) box.innerHTML = renderVideoFramesHtml();
    },
    toggleShotOverview() {
      // 折叠或展开拍摄清单顶部的整体拍摄内容总览
      SW.shotOverviewCollapsed = !SW.shotOverviewCollapsed;
      renderAll();
    },
    toggleShotSceneGroups() {
      // 折叠或展开整体总览中的全片段落结构标签（默认隐藏）
      SW.shotSceneGroupsCollapsed = !SW.shotSceneGroupsCollapsed;
      renderAll();
    },
    async analyzeVideoStyleByVision() {
      if (SW.videoStyleLoading) return;
      if (!SW.videoFrames.length) {
        toast("请先选择参考视频并完成关键帧检测");
        return;
      }
      SW.videoStyleLoading = true;
      SW.videoReportTab = "vision";
      const box = document.getElementById("swVideoFramesArea");
      if (box) box.innerHTML = renderVideoFramesHtml();

      try {
        const collage = await buildVideoCollageDataUrl();
        if (!collage || !collage.dataUrl) throw new Error("未能生成关键帧拼图");

        const highlights = SW.videoFrames
          .filter((f) => f.starred || f.tag || (f.note && f.note.trim()))
          .map((f) => `[${formatTimecode(f.timeSec)}] ${f.tag ? `【${f.tag}】` : ""}${f.note || ""}`)
          .join("；");

        const res = await fetch("/api/vision/analyze-style", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            image_data_url: collage.dataUrl,
            video_name: SW.videoName || "",
            duration_sec: Number(SW.videoDuration) || 0,
            scene_count: SW.videoFrames.length,
            frame_times: collage.frameTimes || [],
            user_highlights: highlights,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || `风格分析失败（HTTP ${res.status}）`);
        }
        SW.videoStyleCard = "";
        SW.videoReport = data.report || null;
        SW.videoStyleModel = data.model || "";
        saveVideoReport();
        toast("已完成视频智能拆解（含内容脉络），带入创作时将自动生效");
      } catch (err) {
        toast((err && err.message) || "视觉风格分析失败");
      } finally {
        SW.videoStyleLoading = false;
        const b = document.getElementById("swVideoFramesArea");
        if (b) b.innerHTML = renderVideoFramesHtml();
      }
    },
    async analyzeNativeVideoByQwen() {
      if (SW.videoNativeLoading) return;
      if (!SW.videoFile) {
        toast("请先选择本地参考视频文件");
        return;
      }
      SW.videoNativeLoading = true;
      SW.videoReportTab = "native";
      SW.videoNativeError = "";
      SW.videoNativeMarkdown = "";
      SW.videoNativeStatus = "正在上传并轻量压缩视频...";
      const box = document.getElementById("swVideoFramesArea");
      if (box) box.innerHTML = renderVideoFramesHtml();

      try {
        const fd = new FormData();
        fd.append("file", SW.videoFile, SW.videoFile.name || "video.mp4");
        fd.append("video_title", SW.videoName || "");
        fd.append("duration_sec", String(Number(SW.videoDuration) || 0));
        fd.append("scene_count", String(SW.videoFrames.length || 0));

        const res = await fetch("/api/vision/analyze-native-video", {
          method: "POST",
          body: fd,
        });
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || `原生视频深度拆解失败（HTTP ${res.status}）`);
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buf = "";
        let lastRenderTs = 0;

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
            if (evt === "error") {
              throw new Error(obj.detail || "原生视频深度拆解失败");
            }
            if (evt === "status" && obj.message) {
              SW.videoNativeStatus = obj.message;
              const stEl = document.getElementById("swVideoNativeStatus");
              if (stEl) stEl.textContent = obj.message;
            }
            if (evt === "delta" && obj.text) {
              SW.videoNativeMarkdown += obj.text;
              const nowTs = Date.now();
              if (nowTs - lastRenderTs >= 80) {
                lastRenderTs = nowTs;
                const bodyEl = document.getElementById("swVideoNativeBody");
                if (bodyEl) bodyEl.innerHTML = renderNativeMarkdownHtml(SW.videoNativeMarkdown);
                const stEl = document.getElementById("swVideoNativeStatus");
                if (stEl) stEl.textContent = `正在流式生成（已输出 ${SW.videoNativeMarkdown.length} 字）...`;
              }
            }
            if (evt === "done") {
              if (obj.markdown) SW.videoNativeMarkdown = obj.markdown.trim();
              if (obj.model) SW.videoNativeModel = obj.model;
            }
          }
        }

        if (!SW.videoNativeMarkdown.trim()) {
          throw new Error("未收到模型返回内容，请稍后重试");
        }
        saveVideoReport();
        toast("已完成原生视频深度视听拆解，已自动纳入拍摄参考");
      } catch (err) {
        SW.videoNativeError = (err && err.message) || "原生视频深度拆解失败";
        toast(SW.videoNativeError);
      } finally {
        SW.videoNativeLoading = false;
        SW.videoNativeStatus = "";
        const b = document.getElementById("swVideoFramesArea");
        if (b) b.innerHTML = renderVideoFramesHtml();
      }
    },
    captureCurrentVideoFrame() {
      const video = document.getElementById("swVideoPreview");
      if (!video || !video.src || !video.videoWidth) {
        toast("请先选择并加载参考视频");
        return;
      }
      const t = Math.round((Number(video.currentTime) || 0) * 10) / 10;
      const vw = video.videoWidth || 640;
      const vh = video.videoHeight || 360;
      const maxW = 320;
      const scale = vw > maxW ? maxW / vw : 1;
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(120, Math.round(vw * scale));
      canvas.height = Math.max(68, Math.round(vh * scale));
      let dataUrl = "";
      try {
        canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
        dataUrl = canvas.toDataURL("image/jpeg", 0.72);
      } catch (_) {}
      const existed = SW.videoFrames.find((f) => Math.abs(f.timeSec - t) < 0.3);
      if (existed) {
        existed.starred = true;
        if (dataUrl) existed.dataUrl = dataUrl;
      } else {
        SW.videoFrames.push({
          id: SW.videoFrames.length,
          timeSec: t,
          dataUrl,
          diffScore: 1,
          starred: true,
          tag: "",
          note: "",
        });
        SW.videoFrames.sort((a, b) => a.timeSec - b.timeSec);
        SW.videoFrames.forEach((item, idx) => {
          item.id = idx;
        });
      }
      saveVideoFrameMeta();
      const box = document.getElementById("swVideoFramesArea");
      if (box) box.innerHTML = renderVideoFramesHtml();
      toast(`已截取 ${formatTimecode(t)} 画面并标为重点`);
    },
    toggleFrameStar(idx) {
      const f = SW.videoFrames[idx];
      if (!f) return;
      const curStar = !!(f.starred || (f.tag && f.tag.trim()) || (f.note && f.note.trim()));
      if (curStar) {
        f.starred = false;
        f.tag = "";
        f.note = "";
      } else {
        f.starred = true;
      }
      saveVideoFrameMeta();
      const box = document.getElementById("swVideoFramesArea");
      if (box) box.innerHTML = renderVideoFramesHtml();
    },
    setFrameTag(idx, tag) {
      const f = SW.videoFrames[idx];
      if (!f) return;
      f.tag = f.tag === tag ? "" : tag;
      if (f.tag) f.starred = true;
      saveVideoFrameMeta();
      const box = document.getElementById("swVideoFramesArea");
      if (box) box.innerHTML = renderVideoFramesHtml();
    },
    onFrameNoteInput(idx, val) {
      const f = SW.videoFrames[idx];
      if (!f) return;
      f.note = val;
      if (val && val.trim()) f.starred = true;
      saveVideoFrameMeta();
    },
    copyVideoRef() {
      const txt = buildVideoReferenceText();
      if (!txt) {
        toast("请先选择参考视频");
        return;
      }
      this.copyText(txt);
    },
    sendVideoRefToScript(mode) {
      const txt = buildVideoReferenceText();
      if (!txt) {
        toast("请先选择参考视频");
        return;
      }
      if (mode === "text") {
        if ((SW.scriptDraft.text || "").trim() && !window.confirm("「文案内容」中已有文本，点击确定将替换为参考要点，点击取消保留原文。")) {
          return;
        }
        SW.scriptDraft.text = txt;
        SW.scriptDraft.title = "";
        SW.scriptDraft.projectId = "";
        SW.scriptDraft.pendingClientTaskId = "";
        SW.scriptDraft.pendingInputSig = "";
        SW.pendingClientTaskId = "";
        saveLocalDraft();
        go("script");
        toast("已作为文案草稿带入");
        return;
      }
      // 默认模式：作为「额外拍摄要求 / 参考视频要点」带入，不覆盖用户原有文案
      SW.scriptDraft.notes = txt;
      saveLocalDraft();
      go("script");
      toast("已作为拍摄参考带入「额外拍摄要求」");
    },
    addVideoNote() {
      const inp = document.getElementById("swVideoNoteInput");
      const v = (inp && inp.value || "").trim();
      if (!v) return;
      const video = document.getElementById("swVideoPreview");
      const curSec = video && !isNaN(video.currentTime) && video.src ? Math.round(video.currentTime * 10) / 10 : null;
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
      if ((SW.scriptDraft.text || "").trim() && !window.confirm("「我有文案」中已有内容，点击确定将替换为观察笔记，点击取消保留原文。")) {
        return;
      }
      SW.scriptDraft.text = txt;
      SW.scriptDraft.title = "";
      SW.scriptDraft.notes = "";
      SW.scriptDraft.projectId = "";
      SW.scriptDraft.pendingClientTaskId = "";
      SW.scriptDraft.pendingInputSig = "";
      SW.pendingClientTaskId = "";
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
    copyPureVoiceover() {
      const shots = (SW.activeEpisode && SW.activeEpisode.plan && SW.activeEpisode.plan.shots) || [];
      const lines = shots
        .map((s) => String(s.dialogue || "").trim())
        .filter((d) => d && !d.includes("无台词"));
      this.copyText(lines.join("\n\n"));
    },
    setKnowledgeField(k, v, rerender = false) {
      SW.knowledgeDraft[k] = v;
      if (rerender) renderAll();
    },
    fillKnowledgeDemo() {
      SW.knowledgeDraft = {
        audience: "小学三年级学生",
        topic: "为什么同样大的饼，1/3 比 1/4 大",
        goal: "理解同样大小、平均分、各取一份三个条件，并能独立判断 1/5 和 1/6 哪块大",
        recordMode: "纸笔俯拍",
        duration: 60,
        extra: "0-5秒提问引入，5-25秒画两个一样大的圆，25-45秒分别三等分与四等分并涂色比较，45-60秒自测：同样大的饼，1/5 和 1/6 哪块大？（答案：1/5）",
      };
      renderAll();
    },
    openKnowledgeDemo() {
      SW.activeEpisode = {
        isDemo: true,
        project_id: "official_demo",
        episode_file: "knowledge_demo",
        episode_label: "EP01",
        version_label: "v1",
        task_mode: "knowledge",
        title: "三年级分数课：为什么同样大的饼 1/3 比 1/4 大",
        plan: {
          episode_title: "三年级分数课：为什么同样大的饼 1/3 比 1/4 大",
          total_estimated_sec: 60,
          shots: [
            { shot_id: 1, shot_size: "MS", estimated_duration_sec: 5, camera_angle_and_movement: "纸笔俯拍固定，露出白纸和彩笔", visual_and_acting: "在白纸顶部写下：1/3 ○ 1/4", speaker: "老师", dialogue: "同样大的一张饼，1/3 和 1/4 哪块更大？很多同学看到 4 比 3 大就选了 1/4，其实正好相反！", acting_cue: "语速放慢，制造悬念停顿 1 秒", audio_and_rhythm: "清晰人声" },
            { shot_id: 2, shot_size: "CU", estimated_duration_sec: 20, camera_angle_and_movement: "纸笔俯拍近景，清晰展示画圆过程", visual_and_acting: "用圆规或杯盖在纸上画出两个一模一样大的圆，标上“同样大小”", speaker: "老师", dialogue: "我们先记住第一个条件：两张饼必须同样大小。现在纸上这两个圆是一模一样大的。", acting_cue: "手指点一下两个圆的边缘，强调同样大", audio_and_rhythm: "笔尖沙沙声与人声" },
            { shot_id: 3, shot_size: "CU", estimated_duration_sec: 20, camera_angle_and_movement: "纸笔俯拍特写，展示平均分与涂色", visual_and_acting: "左边圆平均分 3 份涂 1 份标 1/3；右边圆平均分 4 份涂 1 份标 1/4", speaker: "老师", dialogue: "第二个条件是平均分，第三个条件是各取一份。左边平均分给 3 个人，右边分给 4 个人。分的人越多，每人拿到的那一份就越小，所以 1/3 大于 1/4！", acting_cue: "用红笔圈出两块涂色扇形做对比", audio_and_rhythm: "重音落在“分的人越多，每份越小”" },
            { shot_id: 4, shot_size: "MS", estimated_duration_sec: 15, camera_angle_and_movement: "纸笔俯拍固定，底部写出自测题", visual_and_acting: "写出自测题：同样大的饼，1/5 和 1/6 哪块大？", speaker: "老师", dialogue: "现在考考你：同样大的饼，1/5 和 1/6 哪块更大？把答案写在评论区吧！", acting_cue: "【自测标准答案：1/5 更大。因为同样大小、平均分、各取一份，分的份数越少每份越大】", audio_and_rhythm: "留 2 秒停顿给学生思考" },
          ],
        },
      };
      SW.activeShotIdx = 0;
      SW.shotTab = "one";
      go("shot");
    },
    copyKnowledgeToEnrollment() {
      const k = SW.knowledgeDraft;
      SW.enrollmentDraft = {
        audience: k.audience || "小学三年级学生",
        practice: k.topic ? `用${k.recordMode || "画圆"}直观讲清「${k.topic}」` : "用画圆涂色直观讲清分数大小",
        parentFaq: "孩子总记不住分数比大小，刷题也没用怎么办？",
        contact: "私信咨询试听",
        facts: "",
        duration: 60,
      };
      toast("已复用例题与课堂做法到招生介绍，原讲解草稿保留");
      go("enrollment");
    },
    submitKnowledgeTask() {
      const d = SW.knowledgeDraft;
      if (!(d.topic || "").trim()) {
        toast("请先填写核心知识点");
        return;
      }
      SW.scriptDraft = {
        ...SW.scriptDraft,
        title: `知识讲解_${d.topic.slice(0, 12)}`,
        text: `教学对象：${d.audience || "学生"}\n知识点：${d.topic}\n学习目标：${d.goal || "听懂并会做自测题"}\n录制方式：${d.recordMode}\n补充要求：${d.extra || "按提问、演示、解释、自测含答案四段展开"}`,
        duration: Number(d.duration || 60),
        people: "单人自拍",
        device: d.recordMode === "课件录屏" ? "电脑录屏" : "手机竖屏",
        notes: `录制方式：${d.recordMode}；需要输出可直接朗读的纯口播稿和自测标准答案`,
        projectId: "",
        pendingClientTaskId: "",
        pendingInputSig: "",
        taskMode: "knowledge",
        taskMeta: { ...d },
      };
      saveLocalDraft();
      submitScriptGeneration();
    },
    setEnrollmentField(k, v) {
      SW.enrollmentDraft[k] = v;
    },
    fillEnrollmentDemo() {
      SW.enrollmentDraft = {
        audience: "小学三年级数学需要打牢基础的孩子",
        practice: "用画圆涂色三步法直观讲清分数大小",
        parentFaq: "孩子总是把分数和整数混在一起，刷很多题还是错怎么办？",
        contact: "私信咨询试听",
        facts: "每节课先动手画图再总结规律，不搞死记硬背。",
        duration: 60,
      };
      renderAll();
    },
    submitEnrollmentTask() {
      const d = SW.enrollmentDraft;
      if (!(d.practice || "").trim()) {
        toast("请先填写真实课堂做法");
        return;
      }
      SW.scriptDraft = {
        ...SW.scriptDraft,
        title: `课程介绍_${(d.audience || "试听课").slice(0, 10)}`,
        text: `适用对象：${d.audience}\n真实课堂做法：${d.practice}\n家长常问：${d.parentFaq}\n咨询方式：${d.contact || "（未提供，正文省略）"}\n已确认事实：${d.facts || "（仅使用以上已确认信息，严禁编造价格、名额或提分承诺）"}`,
        duration: Number(d.duration || 60),
        people: "单人自拍",
        device: "手机竖屏",
        notes: "严禁凭空编造课程价格、限额、提分承诺或未提供的联系方式",
        projectId: "",
        pendingClientTaskId: "",
        pendingInputSig: "",
        taskMode: "enrollment",
        taskMeta: { ...d },
      };
      saveLocalDraft();
      submitScriptGeneration();
    },
    setAnimationSubTab(t) {
      SW.animationSubTab = t;
      renderAll();
    },
    setAnimationField(k, v) {
      SW.animationDraft[k] = v;
    },
    fillAnimationDemo() {
      SW.animationDraft = {
        story: "0-4秒：蓝色圆头机器人靠近闭合的红色方盒；4-9秒：机器人右手抬起红盒盖；9-15秒：一颗发光的金色星星从已打开的红盒中缓缓升起。",
        duration: 15,
        ratio: "9:16 竖屏",
        style: "3D 温暖皮克斯绘本风",
        characterSpec: "蓝色圆头小机器人，光滑金属质感，胸口有发光黄色圆灯",
        propSpec: "红色方形礼盒，金色丝带，盒内藏有发光金色五角星",
        sceneSpec: "暖光木质桌面，柔和室内散景光斑",
      };
      renderAll();
    },
    openAnimationDemo() {
      SW.activeEpisode = {
        isDemo: true,
        project_id: "official_demo",
        episode_file: "animation_demo",
        episode_label: "EP01",
        version_label: "v1",
        task_mode: "animation",
        title: "AI 动画示例：蓝色圆头机器人开红色礼盒（15s 9:16）",
        plan: {
          episode_title: "AI 动画示例：蓝色圆头机器人开红色礼盒（15s 9:16）",
          total_estimated_sec: 15,
          shots: [
            { shot_id: 1, shot_size: "MS", estimated_duration_sec: 4, camera_angle_and_movement: "缓推中景，镜头从木桌边缘平缓推进至机器人", visual_and_acting: "【首帧提示词】3D 温暖皮克斯绘本风，9:16 竖屏，暖光木质桌面，一只蓝色圆头小机器人（胸口有发光黄色圆灯）站在闭合的红色方形礼盒旁，眼神好奇", speaker: "旁白", dialogue: "在温暖的木桌上，蓝色小机器人发现了一个神秘的红盒子。", acting_cue: "【结束状态】机器人停在闭合红盒前 10cm，右手微微抬起准备触碰盒盖", audio_and_rhythm: "轻快八音盒背景音" },
            { shot_id: 2, shot_size: "CU", estimated_duration_sec: 5, camera_angle_and_movement: "特写固定微摇，聚焦机器人右手抬起红盒盖的动作", visual_and_acting: "【首帧提示词】3D 温暖皮克斯绘本风，9:16 竖屏，暖光木质桌面，蓝色圆头小机器人（胸口发光黄色圆灯）正用右手扶住闭合的红色方形礼盒盖边缘", speaker: "旁白", dialogue: "它小心翼翼地用右手缓缓抬起了盒盖。", acting_cue: "【结束状态】红色方盒盖已被完全掀开，盒内透出温暖金色微光", audio_and_rhythm: "轻柔木盒开启声与微光音效" },
            { shot_id: 3, shot_size: "CU", estimated_duration_sec: 6, camera_angle_and_movement: "缓慢仰拍跟镜，跟随金色星星从已打开的红盒中升起", visual_and_acting: "【首帧提示词】3D 温暖皮克斯绘本风，9:16 竖屏，暖光木质桌面，红色方形礼盒盖已完全打开，蓝色圆头小机器人（胸口发光黄色圆灯）惊喜仰头，一颗发光金色五角星正从盒内缓缓升起", speaker: "旁白", dialogue: "一颗闪耀的金色星星，从打开的盒子里缓缓升上了半空。", acting_cue: "【结束状态】金色星星悬停在半空散发暖光，机器人微笑注视", audio_and_rhythm: "梦幻星光闪烁音效渐弱收尾" },
          ],
        },
      };
      SW.activeShotIdx = 0;
      SW.shotTab = "one";
      go("shot");
    },
    submitAnimationTask() {
      const d = SW.animationDraft;
      if (!(d.story || "").trim()) {
        toast("请先输入动画故事内容");
        return;
      }
      SW.scriptDraft = {
        ...SW.scriptDraft,
        title: `AI动画_${d.story.slice(0, 10)}`,
        text: `故事：${d.story}\n画幅：${d.ratio}\n画风：${d.style}\n主角固定外观：${d.characterSpec}\n固定道具：${d.propSpec}\n固定场景：${d.sceneSpec}`,
        duration: Number(d.duration || 15),
        people: "单人自拍",
        device: d.ratio || "9:16 竖屏",
        notes: `每镜首帧提示词必须完整包含主角外观（${d.characterSpec}）、道具（${d.propSpec}）与场景（${d.sceneSpec}），严禁写“同上”`,
        projectId: "",
        pendingClientTaskId: "",
        pendingInputSig: "",
        taskMode: "animation",
        taskMeta: { ...d },
      };
      saveLocalDraft();
      submitScriptGeneration();
    },
    addClipRow() {
      SW.clipList.push({ id: Date.now(), fileName: `clip_0${SW.clipList.length + 1}.mp4`, inSec: 0, outSec: 4.0, voiceover: "", subtitle: "" });
      renderAll();
    },
    updateClip(idx, field, val) {
      const c = SW.clipList[idx];
      if (!c) return;
      if (field === "inSec" || field === "outSec") {
        const num = Math.max(0, Math.round((Number(val) || 0) * 10) / 10);
        c[field] = num;
        if (c.outSec <= c.inSec) {
          c.outSec = Math.round((c.inSec + 0.5) * 10) / 10;
          toast("出点必须大于入点，已自动修正");
        }
      } else {
        c[field] = val;
      }
      renderAll();
    },
    moveClip(idx, delta) {
      const target = idx + delta;
      if (target < 0 || target >= SW.clipList.length) return;
      const tmp = SW.clipList[idx];
      SW.clipList[idx] = SW.clipList[target];
      SW.clipList[target] = tmp;
      renderAll();
    },
    removeClip(idx) {
      SW.clipList.splice(idx, 1);
      renderAll();
    },
    exportClipsCsv() {
      let cursor = 0;
      const rows = [["镜号", "素材文件名", "源片入点(秒)", "源片出点(秒)", "成片开始", "成片结束", "时长(秒)", "配音旁白", "画面字幕"]];
      SW.clipList.forEach((c, i) => {
        const dur = Math.max(0, Math.round((Number(c.outSec) - Number(c.inSec)) * 10) / 10);
        const start = Math.round(cursor * 10) / 10;
        const end = Math.round((start + dur) * 10) / 10;
        cursor = end;
        rows.push([
          `#${i + 1}`,
          c.fileName,
          c.inSec.toFixed(1),
          c.outSec.toFixed(1),
          formatTimecode(start),
          formatTimecode(end),
          dur.toFixed(1),
          c.voiceover || "",
          c.subtitle || "",
        ]);
      });
      const csv = "\uFEFF" + rows.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(",")).join("\n");
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "FrameMind_AI片段剪辑清单.csv";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1500);
      toast("CSV 剪辑清单已导出");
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
