(() => {
  "use strict";

  const state = {
    platforms: [],
    media: [],
    tasks: [],
    momentsStaging: { count: 0, files: [] },
    selectedId: null,
    dirtyCopy: false,
    muted: true,
    activeTaskId: null,
    activeLoginPoll: null,
    overviewPollTimer: null,
    generatingCopy: false,
    copySeq: 0,
    batch: null,
    lastBatchRunning: false,
  };

  const els = {
    mediaListWrap: document.getElementById("mediaListWrap"),
    mediaList: document.getElementById("mediaList"),
    activeIndicator: document.getElementById("activeIndicator"),
    mediaCount: document.getElementById("mediaCount"),
    uploadBtn: document.getElementById("uploadBtn"),
    uploadInput: document.getElementById("uploadInput"),
    dynamicPill: document.getElementById("dynamicPill"),
    pillText: document.getElementById("pillText"),
    pillLink: document.getElementById("pillLink"),
    tiltCard: document.getElementById("tiltCard"),
    previewVideo: document.getElementById("previewVideo"),
    previewImage: document.getElementById("previewImage"),
    emptyStage: document.getElementById("emptyStage"),
    muteToggleBtn: document.getElementById("muteToggleBtn"),
    muteLabel: document.getElementById("muteLabel"),
    selectedFileName: document.getElementById("selectedFileName"),
    selectedFileMeta: document.getElementById("selectedFileMeta"),
    titleInput: document.getElementById("titleInput"),
    descInput: document.getElementById("descInput"),
    topicsInput: document.getElementById("topicsInput"),
    smartCopyBtn: document.getElementById("smartCopyBtn"),
    publishAllBtn: document.getElementById("publishAllBtn"),
    publishAllSub: document.getElementById("publishAllSub"),
    platformGrid: document.getElementById("platformGrid"),
    momentsBtn: document.getElementById("momentsBtn"),
    clearMomentsBtn: document.getElementById("clearMomentsBtn"),
    momentsCount: document.getElementById("momentsCount"),
    receiptList: document.getElementById("receiptList"),
    mediaLightbox: document.getElementById("mediaLightbox"),
    lightboxClose: document.getElementById("lightboxClose"),
    lightboxStage: document.getElementById("lightboxStage"),
    lightboxImage: document.getElementById("lightboxImage"),
    lightboxVideo: document.getElementById("lightboxVideo"),
    lightboxHint: document.getElementById("lightboxHint"),
  };

  const PLATFORM_SVGS = {
    twitter: `<svg class="platform-svg" viewBox="0 0 16 16" fill="currentColor"><path d="M9.52 6.77L14.48 1h-1.18L8.99 6.01 5.55 1H1.58l5.2 7.57L1.58 14.6h1.18l4.54-5.28 3.63 5.28h3.97L9.52 6.77zm-1.61 1.87l-.53-.75L3.18 1.89h1.81l3.39 4.85.53.75 4.41 6.31h-1.81L7.91 8.64z"/></svg>`,
    douyin: `<svg class="platform-svg" viewBox="0 0 16 16" fill="none"><path d="M9.6 2.2v7.6a2.6 2.6 0 1 1-2.1-2.55" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M9.6 2.2c.6 1.55 1.8 2.55 3.4 2.75" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>`,
    bilibili: `<svg class="platform-svg" viewBox="0 0 16 16" fill="none"><rect x="2.2" y="4.2" width="11.6" height="8.6" rx="2.3" stroke="currentColor" stroke-width="1.4"/><path d="M5.4 2.3l1.7 1.8M10.6 2.3L8.9 4.1M6 7.8v1.5M10 7.8v1.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
    xhs: `<svg class="platform-svg" viewBox="0 0 16 16" fill="none"><rect x="2.5" y="2.5" width="11" height="11" rx="3" stroke="currentColor" stroke-width="1.4"/><path d="M5.2 8h5.6M8 5.2v5.6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
    tiktok: `<svg class="platform-svg" viewBox="0 0 16 16" fill="none"><path d="M9.6 2.2v7.6a2.6 2.6 0 1 1-2.1-2.55" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M9.6 2.2c.7 1.6 1.9 2.6 3.5 2.8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>`,
    youtube: `<svg class="platform-svg" viewBox="0 0 16 16" fill="none"><rect x="1.8" y="3.5" width="12.4" height="9" rx="2.6" stroke="currentColor" stroke-width="1.4"/><path d="M6.8 6.1l3.6 1.9-3.6 1.9V6.1z" fill="currentColor"/></svg>`,
  };

  const PLATFORM_NAMES = {
    twitter: "X",
    douyin: "抖音",
    bilibili: "B站",
    xhs: "小红书",
    tiktok: "TikTok",
    youtube: "YouTube",
  };

  const UUID_HASH_RE = /\b[0-9a-f]{24,}\b/i;
  const FALLBACK_COPY_MARKERS = [
    "本地大模型暂未就绪",
    "请先点击「智能写文案」",
    "点击右上角「智能写文案」重试",
  ];

  function cleanDisplayName(itemOrName) {
    if (itemOrName && typeof itemOrName === "object" && itemOrName.display_name) {
      return itemOrName.display_name;
    }
    return String(itemOrName || "")
      .replace(/^(douyin|xhs|bilibili|tiktok|youtube)_/i, "")
      .replace(/\.[^.]+$/, "");
  }

  function setPill(mode, text, url) {
    els.dynamicPill.dataset.state = mode || "idle";
    els.pillText.textContent = text || "已就绪";
    if (url) {
      els.pillLink.href = url;
      els.pillLink.hidden = false;
    } else {
      els.pillLink.hidden = true;
      els.pillLink.removeAttribute("href");
    }
  }

  function selectedMedia() {
    return state.media.find((item) => item.id === state.selectedId) || null;
  }

  function updateSidebarIndicator() {
    const activeEl = els.mediaList.querySelector(".media-item.is-active");
    if (!activeEl) {
      els.activeIndicator.style.opacity = "0";
      return;
    }
    const y = activeEl.offsetTop;
    const h = activeEl.offsetHeight;
    els.activeIndicator.style.height = `${h}px`;
    els.activeIndicator.style.transform = `translateY(${y}px)`;
    els.activeIndicator.style.opacity = "1";
  }

  function renderMediaList() {
    els.mediaCount.textContent = String(state.media.length);
    els.mediaList.innerHTML = "";

    state.media.forEach((item) => {
      const li = document.createElement("li");
      li.className = `media-item${item.id === state.selectedId ? " is-active" : ""}`;
      li.dataset.id = item.id;
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", item.id === state.selectedId ? "true" : "false");

      const displayLabel = cleanDisplayName(item);

      if (item.thumb_url) {
        const img = document.createElement("img");
        img.className = "media-thumb";
        img.src = item.thumb_url;
        img.alt = displayLabel;
        img.loading = "lazy";
        li.appendChild(img);
      } else {
        const fallback = document.createElement("div");
        fallback.className = "media-thumb-fallback";
        fallback.textContent = item.media_type === "video" ? "VID" : "IMG";
        li.appendChild(fallback);
      }

      const info = document.createElement("div");
      info.className = "media-info";

      const nameDiv = document.createElement("div");
      nameDiv.className = "media-name";
      nameDiv.textContent = displayLabel;

      const metaDiv = document.createElement("div");
      metaDiv.className = "media-meta";
      metaDiv.textContent = `${item.source} · ${item.media_type === "video" ? "视频" : "图片"} · ${item.size_mb} MB`;

      info.appendChild(nameDiv);
      info.appendChild(metaDiv);
      li.appendChild(info);

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "media-remove-btn";
      removeBtn.title = "从媒体库移除";
      removeBtn.setAttribute("aria-label", "移除素材");
      removeBtn.innerHTML = `<svg width="10" height="10" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M2.5 2.5L9.5 9.5M9.5 2.5L2.5 9.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;
      removeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        handleRemoveMedia(item);
      });
      li.appendChild(removeBtn);

      li.addEventListener("click", () => selectMedia(item.id, true));
      els.mediaList.appendChild(li);
    });

    requestAnimationFrame(updateSidebarIndicator);
  }

  function renderStageMedia() {
    const item = selectedMedia();
    if (!item) {
      els.previewVideo.hidden = true;
      els.previewImage.hidden = true;
      els.emptyStage.hidden = false;
      els.muteToggleBtn.hidden = true;
      els.selectedFileName.textContent = "未选择素材";
      els.selectedFileMeta.textContent = "";
      return;
    }

    els.emptyStage.hidden = true;
    els.selectedFileName.textContent = cleanDisplayName(item);
    els.selectedFileMeta.textContent = `${item.source} · ${item.size_mb} MB`;

    if (item.media_type === "video") {
      els.previewImage.hidden = true;
      els.previewVideo.hidden = false;
      els.muteToggleBtn.hidden = false;
      els.tiltCard.classList.remove("is-portrait");

      if (item.thumb_url) {
        els.previewVideo.poster = item.thumb_url;
      } else {
        els.previewVideo.removeAttribute("poster");
      }
      if (els.previewVideo.dataset.src !== item.media_url) {
        els.previewVideo.dataset.src = item.media_url;
        els.previewVideo.src = item.media_url;
        els.previewVideo.muted = state.muted;
        els.previewVideo.play().catch(() => {});
      }
    } else {
      els.previewVideo.pause();
      els.previewVideo.hidden = true;
      els.muteToggleBtn.hidden = true;
      els.previewImage.hidden = false;
      els.tiltCard.classList.add("is-portrait");
      els.previewImage.src = item.media_url;
    }
  }

  function renderPlatforms() {
    els.platformGrid.innerHTML = "";
    state.platforms.forEach((p) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `platform-btn${p.logged_in ? " is-ready" : ""}`;

      const left = document.createElement("span");
      left.className = "platform-btn-left";
      left.innerHTML = PLATFORM_SVGS[p.key] || "";

      const textWrap = document.createElement("span");
      textWrap.className = "platform-text-wrap";

      const title = document.createElement("div");
      title.className = "platform-btn-title";
      title.textContent = p.btn;

      const sub = document.createElement("div");
      sub.className = "platform-btn-sub";
      sub.textContent = p.logged_in ? p.nickname : "未登录 · 点击扫码";

      textWrap.appendChild(title);
      textWrap.appendChild(sub);
      left.appendChild(textWrap);

      const dot = document.createElement("span");
      dot.className = "status-dot";
      dot.setAttribute("aria-hidden", "true");

      btn.appendChild(left);
      btn.appendChild(dot);

      btn.addEventListener("click", () => handlePlatformAction(p));
      els.platformGrid.appendChild(btn);
    });
  }

  function renderMomentsStaging() {
    const count = Number(state.momentsStaging?.count || 0);
    els.momentsCount.textContent = String(count);
    els.clearMomentsBtn.hidden = count <= 0;
  }

  function renderReceipts() {
    els.receiptList.innerHTML = "";
    const recent = state.tasks.slice(0, 8);
    if (!recent.length) {
      const li = document.createElement("li");
      li.className = "receipt-item";
      li.innerHTML = `<span class="receipt-title">暂无发布记录</span>`;
      els.receiptList.appendChild(li);
      return;
    }

    recent.forEach((t) => {
      const li = document.createElement("li");
      li.className = "receipt-item";

      const left = document.createElement("div");
      left.className = "receipt-left";
      const plat = document.createElement("span");
      plat.className = "receipt-platform";
      plat.textContent = PLATFORM_NAMES[t.platform] || t.platform;

      const title = document.createElement("span");
      title.className = "receipt-title";
      const rawTitle = t.title || t.desc || `任务 #${t.id}`;
      title.textContent = UUID_HASH_RE.test(rawTitle) ? "历史测试任务" : rawTitle;
      if (t.error) {
        title.title = t.error;
      }

      left.appendChild(plat);
      left.appendChild(title);

      const right = document.createElement("div");
      right.className = "receipt-right";

      const badge = document.createElement("span");
      let badgeCls = "is-running";
      let badgeText = t.live_stage || "队列中";
      if (t.status === "done") {
        badgeCls = "is-done";
        badgeText = "已发布";
      } else if (t.status === "failed" || t.status === "canceled") {
        badgeCls = "is-failed";
        badgeText = "未完成";
      } else if (t.status === "uncertain") {
        badgeCls = "is-failed";
        badgeText = "待核对";
      } else if (t.status === "publishing") {
        badgeCls = "is-running";
        badgeText = t.live_stage || "发布中";
      }
      badge.className = `receipt-badge ${badgeCls}`;
      badge.textContent = badgeText;
      right.appendChild(badge);

      if (t.result_url) {
        const a = document.createElement("a");
        a.className = "receipt-link";
        a.href = t.result_url;
        a.target = "_blank";
        a.rel = "noopener";
        a.textContent = "查看 ↗";
        right.appendChild(a);
      }

      li.appendChild(left);
      li.appendChild(right);
      els.receiptList.appendChild(li);
    });
  }

  function renderBatchButton() {
    const readyCount = state.platforms.filter((p) => p.logged_in).length;
    const totalPlatforms = state.platforms.length || 6;
    const b = state.batch;

    if (b && b.running) {
      els.publishAllBtn.disabled = true;
      const step = Math.min(b.total, (b.completed || 0) + 1);
      const curLabel = b.current_label || "准备中";
      els.publishAllSub.textContent = `正在自动发布 (${step}/${b.total}) · 当前：${curLabel}`;
      return;
    }

    els.publishAllBtn.disabled = readyCount === 0;
    if (readyCount === 0) {
      els.publishAllSub.textContent = "请先在下方点击平台完成登录";
    } else {
      els.publishAllSub.textContent = `已就绪 ${readyCount}/${totalPlatforms} 平台 · X 至 YouTube 依次自动发出`;
    }
  }

  function syncDynamicPillFromTasks() {
    if (state.activeLoginPoll || state.generatingCopy) {
      return;
    }
    const b = state.batch;
    if (b && b.running) {
      state.lastBatchRunning = true;
      const curItem = (b.items || []).find((it) => it.platform === b.current_platform) || {};
      const step = Math.min(b.total, (b.completed || 0) + 1);
      const curLabel = b.current_label || curItem.label || "准备中";
      const stage = curItem.live_stage || "正在自动上传与提交…";
      setPill("running", `一键全发 ${step}/${b.total} · ${curLabel}：${stage}`);
      return;
    }
    if (b && !b.running && state.lastBatchRunning) {
      state.lastBatchRunning = false;
      const okCount = Number(b.succeeded || 0);
      const failCount = Number(b.failed || 0);
      if (failCount === 0) {
        setPill("done", `一键全发完成：${okCount}/${b.total} 平台全部发布成功`);
      } else {
        setPill("error", `一键全发完成：${okCount} 成功，${failCount} 失败，请查看下方状态`);
      }
      return;
    }

    const tracked = state.activeTaskId
      ? state.tasks.find((t) => t.id === state.activeTaskId)
      : state.tasks.find((t) => t.status === "publishing" || t.status === "pending");

    if (!tracked) {
      return;
    }

    const pname = PLATFORM_NAMES[tracked.platform] || tracked.platform;
    if (tracked.status === "publishing" || tracked.status === "pending") {
      const stage = tracked.live_stage || "正在自动上传并填写发布信息…";
      setPill("running", `${pname} 自动发布中 · ${stage}`);
    } else if (tracked.status === "done") {
      setPill("done", `已成功发布到 ${pname}`, tracked.result_url || "");
      if (state.activeTaskId === tracked.id) {
        state.activeTaskId = null;
      }
    } else if (tracked.status === "failed" || tracked.status === "uncertain") {
      const errMsg = tracked.error ? String(tracked.error).slice(0, 72) : "发布未完成，请查看下方详情";
      setPill("error", `${pname}: ${errMsg}`, tracked.result_url || "");
      if (state.activeTaskId === tracked.id) {
        state.activeTaskId = null;
      }
    }
  }

  function setSmartCopyLoading(active) {
    state.generatingCopy = active;
    els.smartCopyBtn.disabled = active;
    els.smartCopyBtn.classList.toggle("is-thinking", active);
    els.smartCopyBtn.textContent = active ? "大模型写稿中…" : "智能写文案";
  }

  async function fillSmartCopy(force = false, refresh = false) {
    const item = selectedMedia();
    if (!item) return;
    if (!force && state.dirtyCopy) return;

    const seq = ++state.copySeq;
    setSmartCopyLoading(true);
    if (!state.dirtyCopy) {
      els.titleInput.placeholder = "本地大模型正在分析画面并撰写开头钩子…";
      els.descInput.placeholder = "正在提炼核心主题与高完播引导文案…";
    }
    setPill("running", refresh ? "本地大模型正在换个角度写新钩子…" : "本地大模型正在看视频画面并写钩子文案…");

    try {
      const res = await fetch("/api/studio/smart-copy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: item.path,
          name: item.name,
          refresh: Boolean(refresh),
        }),
      });
      if (seq !== state.copySeq) return;
      if (!res.ok) {
        setPill("error", "本地大模型生成文案失败，请稍后重试");
        return;
      }
      const data = await res.json();
      if (seq !== state.copySeq) return;

      els.titleInput.value = data.title || "";
      els.descInput.value = data.desc || "";
      els.topicsInput.value = data.topics || "";
      els.titleInput.placeholder = "一句话标题或强钩子";
      els.descInput.placeholder = "简洁正文内容…";
      state.dirtyCopy = false;

      if (data.source === "local_vlm") {
        const shortModel = String(data.model || "本地大模型").split("-")[0];
        setPill("done", `本地大模型（${shortModel}）已结合画面生成钩子文案`);
      } else {
        setPill("error", data.warning ? `已使用备用文案：${String(data.warning).slice(0, 48)}` : "本地大模型未就绪，已使用备用文案");
      }
    } catch (_) {
      if (seq === state.copySeq) {
        setPill("error", "连接本地大模型超时，请重试「智能写文案」");
      }
    } finally {
      if (seq === state.copySeq) {
        setSmartCopyLoading(false);
      }
    }
  }

  function selectMedia(id, forceCopy = false) {
    if (state.selectedId === id && !forceCopy) return;
    state.selectedId = id;
    state.dirtyCopy = false;
    renderMediaList();
    renderStageMedia();
    fillSmartCopy(true, false);
  }

  async function handleRemoveMedia(item) {
    try {
      const res = await fetch("/api/studio/media/remove", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: item.path }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        setPill("error", data.detail || "移除素材失败");
        return;
      }
      const wasSelected = state.selectedId === item.id;
      const oldIdx = state.media.findIndex((m) => m.id === item.id);
      state.media = state.media.filter((m) => m.id !== item.id);

      if (wasSelected) {
        state.dirtyCopy = false;
        const nextItem = state.media[Math.min(oldIdx, state.media.length - 1)] || null;
        state.selectedId = nextItem ? nextItem.id : null;
      }

      renderMediaList();
      renderStageMedia();
      if (wasSelected && state.selectedId) {
        fillSmartCopy(true, false);
      } else if (!state.selectedId) {
        els.titleInput.value = "";
        els.descInput.value = "";
        els.topicsInput.value = "";
      }
      setPill("done", `已从媒体库移除：${cleanDisplayName(item)}`);
      await refreshOverview();
    } catch (err) {
      setPill("error", `移除失败: ${err?.message || "网络异常"}`);
    }
  }

  async function refreshOverview() {
    try {
      const res = await fetch("/api/studio/overview", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      state.platforms = data.platforms || [];
      state.media = data.media || [];
      state.tasks = data.tasks || [];
      state.momentsStaging = data.moments_staging || { count: 0, files: [] };
      state.batch = data.batch || null;

      const needInitialCopy = !state.selectedId || !state.media.some((m) => m.id === state.selectedId);
      if (needInitialCopy) {
        const firstId = state.media[0]?.id || null;
        if (firstId) {
          state.selectedId = firstId;
        }
      }

      renderMediaList();
      renderStageMedia();
      renderPlatforms();
      renderBatchButton();
      renderMomentsStaging();
      renderReceipts();
      syncDynamicPillFromTasks();

      if (needInitialCopy && state.selectedId) {
        fillSmartCopy(true, false);
      }
    } catch (_) {}
  }

  function validateBeforePublish() {
    if (state.generatingCopy) {
      setPill("running", "本地大模型正在写文案，请稍候几秒…");
      return false;
    }
    const title = els.titleInput.value.trim();
    const desc = els.descInput.value.trim();
    if (!title && !desc) {
      setPill("error", "文案为空，请先点击「智能写文案」生成钩子文案");
      return false;
    }
    if (UUID_HASH_RE.test(title) || UUID_HASH_RE.test(desc)) {
      setPill("error", "检测到标题或正文含随机文件名乱码，请点击「智能写文案」重写");
      return false;
    }
    const combined = `${title}\n${desc}`;
    if (FALLBACK_COPY_MARKERS.some((marker) => combined.includes(marker))) {
      setPill("error", "当前为大模型未就绪提示文案，请先点击「智能写文案」成功生成后再发布");
      return false;
    }
    return true;
  }

  async function startPlatformLogin(plat) {
    setPill("running", `正在打开 ${plat.label} 登录窗口，请完成扫码或授权…`);
    try {
      const res = await fetch(plat.login_url, { method: "POST" });
      const data = await res.json();
      if (!res.ok || !data.task_id) {
        setPill("error", data.detail || data.error || `打开 ${plat.label} 登录窗口失败`);
        return;
      }
      if (data.hint) {
        setPill("running", data.hint);
      }
      const loginTaskId = data.task_id;
      if (state.activeLoginPoll) {
        clearInterval(state.activeLoginPoll);
      }
      state.activeLoginPoll = setInterval(async () => {
        try {
          const pollRes = await fetch(`/api/login/browser/poll?task_id=${encodeURIComponent(loginTaskId)}`);
          if (!pollRes.ok) return;
          const pollData = await pollRes.json();
          if (pollData.status === "confirmed") {
            clearInterval(state.activeLoginPoll);
            state.activeLoginPoll = null;
            setPill("done", `${plat.label} 账号登录成功，现在可直接一键发布`);
            await refreshOverview();
          } else if (pollData.status === "error" || pollData.status === "expired") {
            clearInterval(state.activeLoginPoll);
            state.activeLoginPoll = null;
            setPill("error", pollData.error || `${plat.label} 登录未完成`);
          }
        } catch (_) {}
      }, 1500);
    } catch (err) {
      setPill("error", `登录请求失败: ${err?.message || "网络异常"}`);
    }
  }

  async function handlePlatformAction(plat) {
    if (!plat.logged_in) {
      await startPlatformLogin(plat);
      return;
    }
    const item = selectedMedia();
    if (!item) {
      setPill("error", "请先从左侧选择一条视频或图片");
      return;
    }
    if (!validateBeforePublish()) {
      return;
    }

    setPill("running", `正在提交 ${plat.label} 全自动发布任务…`);
    try {
      const res = await fetch("/api/studio/quick-publish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          platform: plat.key,
          media_path: item.path,
          media_type: item.media_type,
          title: els.titleInput.value.trim(),
          desc: els.descInput.value.trim(),
          topics: els.topicsInput.value.trim(),
        }),
      });
      const data = await res.json();
      if (data.need_login) {
        await startPlatformLogin(plat);
        return;
      }
      if (!res.ok || !data.ok) {
        setPill("error", data.error || data.detail || data.run?.error || `${plat.label} 发布触发失败`);
        return;
      }
      state.activeTaskId = data.task_id;
      setPill("running", `${plat.label} 后台自动发布已启动 (${data.account_nickname || ""})…`);
      await refreshOverview();
    } catch (err) {
      setPill("error", `发布请求失败: ${err?.message || "网络异常"}`);
    }
  }

  async function handlePublishAll() {
    const item = selectedMedia();
    if (!item) {
      setPill("error", "请先从左侧选择一条视频或图片");
      return;
    }
    if (!validateBeforePublish()) {
      return;
    }

    setPill("running", "正在启动全部已登录平台的一键自动发布…");
    els.publishAllBtn.disabled = true;
    try {
      const res = await fetch("/api/studio/publish-all", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          media_path: item.path,
          media_type: item.media_type,
          title: els.titleInput.value.trim(),
          desc: els.descInput.value.trim(),
          topics: els.topicsInput.value.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        setPill("error", data.detail || data.error || "启动一键全平台发布失败");
        renderBatchButton();
        return;
      }
      state.batch = data.batch || null;
      state.lastBatchRunning = true;
      renderBatchButton();
      syncDynamicPillFromTasks();
      await refreshOverview();
    } catch (err) {
      setPill("error", `一键全发请求失败: ${err?.message || "网络异常"}`);
      renderBatchButton();
    }
  }

  async function handleMomentsStage() {
    const item = selectedMedia();
    if (!item) {
      setPill("error", "请先选择一条视频或图片");
      return;
    }
    if (!validateBeforePublish()) {
      return;
    }
    setPill("running", "正在复制文案并备料到桌面文件夹…");
    try {
      const res = await fetch("/api/studio/quick-publish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          platform: "wechat_moments",
          media_path: item.path,
          media_type: item.media_type,
          title: els.titleInput.value.trim(),
          desc: els.descInput.value.trim(),
          topics: els.topicsInput.value.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        setPill("error", data.detail || data.error || "备料失败");
        return;
      }
      state.momentsStaging = data.moments_staging || state.momentsStaging;
      renderMomentsStaging();
      setPill("done", data.message || "文案已复制并备料到桌面");
    } catch (err) {
      setPill("error", `备料失败: ${err?.message || "网络异常"}`);
    }
  }

  async function handleClearMoments() {
    try {
      const res = await fetch("/api/studio/clear-moments-staging", { method: "POST" });
      const data = await res.json();
      if (res.ok && data.ok) {
        state.momentsStaging = data.moments_staging || { count: 0, files: [] };
        renderMomentsStaging();
        setPill("done", `已清空桌面「待发朋友圈素材」(${data.cleared} 个文件)`);
      }
    } catch (_) {}
  }

  function openLightbox() {
    const item = selectedMedia();
    if (!item) return;

    if (item.media_type === "video") {
      els.previewVideo.pause();
      els.lightboxImage.hidden = true;
      els.lightboxImage.classList.remove("is-zoomed");
      els.lightboxVideo.hidden = false;
      els.lightboxVideo.src = item.media_url;
      els.lightboxVideo.muted = false;
      els.lightboxHint.textContent = "支持进度拖动与全屏播放 · 按 Esc 关闭";
      els.mediaLightbox.hidden = false;
      els.lightboxVideo.play().catch(() => {});
    } else {
      els.lightboxVideo.pause();
      els.lightboxVideo.hidden = true;
      els.lightboxImage.classList.remove("is-zoomed");
      els.lightboxImage.hidden = false;
      els.lightboxImage.src = item.media_url;
      els.lightboxHint.textContent = "点击图片可 1:1 放大看清细节 · 按 Esc 关闭";
      els.mediaLightbox.hidden = false;
    }
  }

  function closeLightbox() {
    if (els.mediaLightbox.hidden) return;
    els.lightboxVideo.pause();
    els.lightboxVideo.removeAttribute("src");
    els.lightboxVideo.load();
    els.lightboxImage.classList.remove("is-zoomed");
    els.mediaLightbox.hidden = true;
    const item = selectedMedia();
    if (item && item.media_type === "video") {
      els.previewVideo.play().catch(() => {});
    }
  }

  function bindInteractiveEvents() {
    [els.titleInput, els.descInput, els.topicsInput].forEach((input) => {
      input.addEventListener("input", () => {
        state.dirtyCopy = true;
      });
    });

    els.smartCopyBtn.addEventListener("click", () => fillSmartCopy(true, true));
    els.publishAllBtn.addEventListener("click", handlePublishAll);
    els.momentsBtn.addEventListener("click", handleMomentsStage);
    els.clearMomentsBtn.addEventListener("click", handleClearMoments);

    els.muteToggleBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      state.muted = !state.muted;
      els.previewVideo.muted = state.muted;
      els.muteLabel.textContent = state.muted ? "静音播放" : "声音已开";
    });

    els.tiltCard.addEventListener("click", openLightbox);
    els.lightboxClose.addEventListener("click", closeLightbox);
    els.mediaLightbox.addEventListener("click", (e) => {
      if (e.target === els.mediaLightbox || e.target === els.lightboxStage) {
        closeLightbox();
      }
    });
    els.lightboxImage.addEventListener("click", (e) => {
      e.stopPropagation();
      els.lightboxImage.classList.toggle("is-zoomed");
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeLightbox();
      }
    });

    els.uploadBtn.addEventListener("click", () => els.uploadInput.click());
    els.uploadInput.addEventListener("change", async () => {
      const file = els.uploadInput.files?.[0];
      if (!file) return;
      setPill("running", `正在保留原文件名导入 ${file.name}…`);
      try {
        const fd = new FormData();
        fd.append("files", file);
        const res = await fetch("/api/studio/upload", { method: "POST", body: fd });
        if (!res.ok) {
          setPill("error", "素材导入失败");
          return;
        }
        const upData = await res.json();
        const uploadedPath = upData?.files?.[0]?.path || "";
        await refreshOverview();
        const uploaded = state.media.find((m) => (uploadedPath && m.path === uploadedPath) || m.name === file.name);
        if (uploaded) {
          selectMedia(uploaded.id, true);
        }
      } catch (_) {
        setPill("error", "素材导入失败");
      } finally {
        els.uploadInput.value = "";
      }
    });

    // 微妙 3D 倾斜与玻璃高光跟随
    els.tiltCard.addEventListener("mousemove", (e) => {
      const rect = els.tiltCard.getBoundingClientRect();
      const px = (e.clientX - rect.left) / rect.width;
      const py = (e.clientY - rect.top) / rect.height;
      const rx = (0.5 - py) * 5.2;
      const ry = (px - 0.5) * 5.2;
      els.tiltCard.style.setProperty("--mx", `${(px * 100).toFixed(1)}%`);
      els.tiltCard.style.setProperty("--my", `${(py * 100).toFixed(1)}%`);
      els.tiltCard.style.transform = `rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg)`;
    });

    els.tiltCard.addEventListener("mouseleave", () => {
      els.tiltCard.style.transform = "rotateX(0deg) rotateY(0deg)";
    });
  }

  bindInteractiveEvents();
  refreshOverview();
  state.overviewPollTimer = setInterval(refreshOverview, 2500);
})();
