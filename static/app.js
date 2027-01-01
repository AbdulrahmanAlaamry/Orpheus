const TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled"]);
const POLL_INTERVAL_MS = 1500;
const TYPING_INSPECT_DEBOUNCE_MS = 550;
const TELEMETRY_UPDATE_INTERVAL_MS = 650;
const EMA_ALPHA = 0.3;

const QUALITY_LABELS = {
  4320: "4320p (8K)",
  2160: "2160p (4K Ultra HD)",
  1440: "1440p (2K QHD)",
  1080: "1080p (Full HD)",
  720: "720p (HD)",
  480: "480p (Standard)",
  360: "360p (Data Saver)",
  240: "240p",
  144: "144p",
};

const STATUS_COPY = {
  queued: "Getting ready...",
  downloading: "Downloading...",
  converting: "Finishing up your file...",
  completed: "Saved to your Downloads folder!",
  failed: "Could not finish this download",
  cancelled: "Download cancelled",
};

const els = {
  healthBanner: document.getElementById("health-banner"),
  healthBannerText: document.getElementById("health-banner-text"),

  inspectForm: document.getElementById("inspect-form"),
  urlInput: document.getElementById("url-input"),
  clearBtn: document.getElementById("clear-btn"),
  pasteBtn: document.getElementById("paste-btn"),
  inspectLoading: document.getElementById("inspect-loading"),
  inputHint: document.getElementById("input-hint"),
  inputError: document.getElementById("input-error"),
  inputErrorText: document.getElementById("input-error-text"),

  previewSection: document.getElementById("preview-section"),
  previewThumb: document.getElementById("preview-thumb"),
  previewThumbPlaceholder: document.getElementById("preview-thumb-placeholder"),
  previewDuration: document.getElementById("preview-duration"),
  previewTitle: document.getElementById("preview-title"),
  previewUploader: document.getElementById("preview-uploader"),
  liveWarning: document.getElementById("live-warning"),

  optionsPanel: document.getElementById("options-panel"),
  modeAudioBtn: document.getElementById("mode-audio"),
  modeVideoBtn: document.getElementById("mode-video"),
  audioOptions: document.getElementById("audio-options"),
  videoOptions: document.getElementById("video-options"),
  audioFormatBtns: Array.from(document.querySelectorAll("[data-audio-format]")),
  videoFormatBtns: Array.from(document.querySelectorAll("[data-video-format]")),
  qualitySelect: document.getElementById("quality-select"),
  downloadSummaryValue: document.getElementById("download-summary-value"),
  downloadBtn: document.getElementById("download-btn"),
  downloadBtnLabel: document.getElementById("download-btn-label"),

  progressSection: document.getElementById("progress-section"),
  statusIcon: document.getElementById("status-icon"),
  jobStatusText: document.getElementById("job-status-text"),
  jobFormatBadge: document.getElementById("job-format-badge"),
  progressTrack: document.getElementById("progress-track"),
  progressFill: document.getElementById("progress-fill"),
  jobMetaRow: document.getElementById("job-meta-row"),
  jobPercent: document.getElementById("job-percent"),
  jobSpeed: document.getElementById("job-speed"),
  jobTelemetrySep: document.getElementById("job-telemetry-sep"),
  jobEta: document.getElementById("job-eta"),
  jobActiveActions: document.getElementById("job-active-actions"),
  cancelBtn: document.getElementById("cancel-btn"),
  cancelBtnLabel: document.getElementById("cancel-btn-label"),
  jobErrorBox: document.getElementById("job-error-box"),
  jobErrorText: document.getElementById("job-error-text"),
  retryBtn: document.getElementById("retry-btn"),
  errorResetBtn: document.getElementById("error-reset-btn"),
  jobDoneActions: document.getElementById("job-done-actions"),
  downloadAgainLink: document.getElementById("download-again-link"),
  resetBtn: document.getElementById("reset-btn"),

  healthDot: document.getElementById("health-dot"),
  footerVersion: document.getElementById("footer-version"),
  footerYtdlp: document.getElementById("footer-ytdlp"),
  updateBtn: document.getElementById("update-btn"),
};

const state = {
  inspectedUrl: "",
  media: null,
  mode: "audio", // "audio" | "video"
  audioFormat: "mp3",
  videoFormat: "mp4",
  maxHeight: null,

  inspectController: null,
  typingDebounceTimer: null,

  submittingJob: false,
  cancellingJob: false,
  activeJobId: null,
  activeJobStatus: null,
  autoDownloadedJobId: null,
  eventSource: null,
  pollTimer: null,
  pollFailures: 0,
  smoothedSpeedBps: null,
  smoothedEtaSeconds: null,
  lastPercent: null,
  lastTelemetryRenderMs: 0,

  updatingEngine: false,
  updateResetTimer: null,
};

/* ---------- Formatting & Sanitization Helpers ---------- */

function isSafeHttpUrl(raw) {
  if (typeof raw !== "string" || !raw.trim()) return false;
  try {
    const parsed = new URL(raw);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}

function looksLikeCompleteUrl(raw) {
  if (!isSafeHttpUrl(raw)) return false;
  try {
    const parsed = new URL(raw.trim());
    return Boolean(parsed.hostname && parsed.hostname.includes("."));
  } catch {
    return false;
  }
}

function formatBytes(bytes) {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes <= 0) {
    return "";
  }
  const gb = bytes / (1024 ** 3);
  if (gb >= 1) {
    return `${gb.toFixed(gb >= 10 ? 1 : 2)} GB`;
  }
  const mb = bytes / (1024 ** 2);
  if (mb >= 1) {
    return `${mb >= 100 ? Math.round(mb) : mb.toFixed(1)} MB`;
  }
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function formatDuration(seconds) {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds <= 0) {
    return "";
  }
  const total = Math.floor(seconds);
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const paddedSecs = String(secs).padStart(2, "0");
  if (hrs > 0) {
    return `${hrs}:${String(mins).padStart(2, "0")}:${paddedSecs}`;
  }
  return `${mins}:${paddedSecs}`;
}

function formatSpeed(bps) {
  if (typeof bps !== "number" || !Number.isFinite(bps) || bps <= 0) {
    return "";
  }
  const mbps = bps / (1024 * 1024);
  if (mbps >= 0.1) {
    return `${mbps.toFixed(1)} MB/s`;
  }
  const kbps = bps / 1024;
  return `${Math.max(1, Math.round(kbps))} KB/s`;
}

function formatEta(seconds) {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds < 0) {
    return "";
  }
  const total = Math.max(0, Math.round(seconds));
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hrs > 0) {
    const hh = String(hrs).padStart(2, "0");
    const mm = String(mins).padStart(2, "0");
    return `${hh}h ${mm}m left`;
  }
  const mm = String(mins).padStart(2, "0");
  const ss = String(secs).padStart(2, "0");
  return `${mm}m ${ss}s left`;
}

function humanizeBackendError(rawMessage, statusCode) {
  if (statusCode === 504) {
    return "YouTube took too long to respond. Please try again in a moment.";
  }

  if (typeof rawMessage !== "string" || !rawMessage.trim()) {
    return "Something went wrong while talking to YouTube. Please try again.";
  }

  let cleaned = rawMessage.trim().replace(/^Value error,\s*/i, "");

  // Extract the last meaningful ERROR: line if raw yt-dlp stderr was returned
  const lines = cleaned
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("WARNING:"));
  const errorLine = [...lines].reverse().find((line) => line.startsWith("ERROR:")) || lines[lines.length - 1] || cleaned;
  cleaned = errorLine.replace(/^ERROR:\s*(\[[^\]]+\]\s*[^:]+:\s*)?/i, "").trim();

  if (/Input should be a valid URL|relative URL without a base/i.test(cleaned)) {
    return "Please enter a valid YouTube link (starting with https://).";
  }
  if (/private video/i.test(cleaned)) {
    return "This YouTube video is private and cannot be downloaded.";
  }
  if (/Video unavailable/i.test(cleaned)) {
    return "This YouTube video is unavailable or may have been removed.";
  }
  if (/Sign in to confirm your age|age-restricted/i.test(cleaned)) {
    return "This video is age-restricted on YouTube and cannot be downloaded.";
  }
  if (/HTTP Error 403|Forbidden/i.test(cleaned)) {
    return "YouTube blocked this download temporarily. Try running 'Check for updates' at the bottom, then try again.";
  }

  return cleaned.length > 220 ? `${cleaned.slice(0, 217)}...` : cleaned;
}

async function parseErrorMessage(response, fallbackMessage) {
  try {
    const body = await response.json();
    if (Array.isArray(body?.detail) && body.detail.length > 0) {
      const firstMsg = body.detail[0]?.msg || fallbackMessage;
      return humanizeBackendError(firstMsg, response.status);
    }
    if (typeof body?.detail === "string") {
      return humanizeBackendError(body.detail, response.status);
    }
  } catch {
    // Non-JSON error response
  }
  return humanizeBackendError(fallbackMessage, response.status);
}

/* ---------- UI State Helpers ---------- */

function isJobRunning() {
  return (
    state.submittingJob ||
    (state.activeJobId !== null &&
      state.activeJobStatus !== null &&
      !TERMINAL_STATUSES.has(state.activeJobStatus))
  );
}

function closeActiveStream() {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  if (state.pollTimer) {
    clearTimeout(state.pollTimer);
    state.pollTimer = null;
  }
}

function cancelPendingInspect() {
  if (state.typingDebounceTimer) {
    clearTimeout(state.typingDebounceTimer);
    state.typingDebounceTimer = null;
  }
  if (state.inspectController) {
    state.inspectController.abort();
    state.inspectController = null;
  }
  els.inspectLoading.hidden = true;
}

function setInputError(message) {
  if (!message) {
    els.inputError.hidden = true;
    els.inputErrorText.textContent = "";
    return;
  }
  els.inputErrorText.textContent = message;
  els.inputError.hidden = false;
}

function setInputHint(message) {
  if (!message) {
    els.inputHint.hidden = true;
    els.inputHint.textContent = "";
    return;
  }
  els.inputHint.textContent = message;
  els.inputHint.hidden = false;
}

function syncClearButton() {
  els.clearBtn.hidden = els.urlInput.value.length === 0;
}

function resetTelemetrySmoothing() {
  state.smoothedSpeedBps = null;
  state.smoothedEtaSeconds = null;
  state.lastPercent = null;
  state.lastTelemetryRenderMs = 0;
}

function clearTelemetryDisplay() {
  els.jobSpeed.textContent = "";
  els.jobEta.textContent = "";
  els.jobTelemetrySep.hidden = true;
}

function updateSmoothedTelemetry(progress, percent) {
  // If MP4 download switches from video stream (100%) to audio stream (0%), reset smoother
  if (state.lastPercent !== null && percent < state.lastPercent - 30) {
    resetTelemetrySmoothing();
  }
  state.lastPercent = percent;

  const rawSpeed = progress?.speed_bps;
  if (typeof rawSpeed === "number" && Number.isFinite(rawSpeed) && rawSpeed > 0) {
    state.smoothedSpeedBps =
      state.smoothedSpeedBps === null
        ? rawSpeed
        : state.smoothedSpeedBps * (1 - EMA_ALPHA) + rawSpeed * EMA_ALPHA;
  }

  const rawEta = progress?.eta_seconds;
  if (typeof rawEta === "number" && Number.isFinite(rawEta) && rawEta >= 0) {
    state.smoothedEtaSeconds =
      state.smoothedEtaSeconds === null
        ? rawEta
        : state.smoothedEtaSeconds * (1 - EMA_ALPHA) + rawEta * EMA_ALPHA;
  }

  const now = performance.now();
  if (
    state.lastTelemetryRenderMs !== 0 &&
    now - state.lastTelemetryRenderMs < TELEMETRY_UPDATE_INTERVAL_MS
  ) {
    return;
  }
  state.lastTelemetryRenderMs = now;

  const speedText = formatSpeed(state.smoothedSpeedBps);
  const etaText = formatEta(state.smoothedEtaSeconds);
  els.jobSpeed.textContent = speedText;
  els.jobEta.textContent = etaText;
  els.jobTelemetrySep.hidden = !(speedText && etaText);
}

function resetPreviewAndJob() {
  closeActiveStream();
  resetTelemetrySmoothing();
  state.media = null;
  state.inspectedUrl = "";
  state.submittingJob = false;
  state.cancellingJob = false;
  state.activeJobId = null;
  state.activeJobStatus = null;
  state.pollFailures = 0;

  els.previewSection.hidden = true;
  els.optionsPanel.hidden = false;
  els.progressSection.hidden = true;
  setControlsDisabled(false);
}

function setControlsDisabled(disabled) {
  els.urlInput.disabled = disabled;
  els.pasteBtn.disabled = disabled;
  els.clearBtn.disabled = disabled;
  els.modeAudioBtn.disabled = disabled;
  els.modeVideoBtn.disabled = disabled;
  els.qualitySelect.disabled = disabled;
  for (const btn of els.audioFormatBtns) btn.disabled = disabled;
  for (const btn of els.videoFormatBtns) btn.disabled = disabled;
  els.downloadBtn.disabled = disabled || Boolean(state.media?.is_live);
}

function getSelectedFormat() {
  return state.mode === "audio" ? state.audioFormat : state.videoFormat;
}

function getSelectedMaxHeight() {
  if (state.mode === "audio") {
    return null;
  }
  return typeof state.maxHeight === "number" ? state.maxHeight : null;
}

function getEstimatedDownloadBytes() {
  if (!state.media) return null;

  if (state.mode === "audio") {
    const duration = state.media.duration_seconds;
    if (state.audioFormat === "flac" && typeof duration === "number" && duration > 0) {
      // Lossless FLAC averages ~750 kbps (~93.75 KB/s)
      return Math.round(duration * 93750);
    }
    if (state.audioFormat === "mp3" && typeof duration === "number" && duration > 0) {
      // yt-dlp --audio-quality 0 encodes VBR MP3 at ~230 kbps (~28.75 KB/s)
      return Math.round(duration * 28750);
    }
    return typeof state.media.estimated_audio_bytes === "number"
      ? state.media.estimated_audio_bytes
      : null;
  }

  const videoMap = state.media.estimated_video_bytes;
  if (!videoMap || typeof videoMap !== "object") return null;

  if (typeof state.maxHeight === "number") {
    const exact = videoMap[String(state.maxHeight)];
    if (typeof exact === "number" && exact > 0) return exact;
  }
  return null;
}

function updateFormatUi() {
  const isAudio = state.mode === "audio";

  els.modeAudioBtn.classList.toggle("is-active", isAudio);
  els.modeAudioBtn.setAttribute("aria-pressed", String(isAudio));
  els.modeVideoBtn.classList.toggle("is-active", !isAudio);
  els.modeVideoBtn.setAttribute("aria-pressed", String(!isAudio));

  els.audioOptions.hidden = !isAudio;
  els.videoOptions.hidden = isAudio;

  for (const btn of els.audioFormatBtns) {
    const active = btn.dataset.audioFormat === state.audioFormat;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", String(active));
  }

  for (const btn of els.videoFormatBtns) {
    const active = btn.dataset.videoFormat === state.videoFormat;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", String(active));
  }

  const fmtUpper = getSelectedFormat().toUpperCase();
  const estBytes = getEstimatedDownloadBytes();
  const summaryParts = isAudio
    ? [`${fmtUpper} Audio`]
    : [fmtUpper, state.maxHeight ? `${state.maxHeight}p` : "Best quality"];
  if (estBytes) {
    summaryParts.push(`~${formatBytes(estBytes)}`);
  }
  els.downloadSummaryValue.textContent = summaryParts.join(" · ");
  els.downloadBtnLabel.textContent = "Download";

  els.downloadBtn.disabled = isJobRunning() || Boolean(state.media?.is_live);
}

function populateQualityOptions(heights) {
  els.qualitySelect.textContent = "";

  const validHeights = Array.isArray(heights)
    ? heights.filter((h) => Number.isInteger(h) && h >= 144 && h <= 4320).sort((a, b) => b - a)
    : [];

  if (validHeights.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "Best available";
    els.qualitySelect.appendChild(opt);
    state.maxHeight = null;
    return;
  }

  // Default to 1080p if available, otherwise highest available
  const defaultHeight = validHeights.includes(1080) ? 1080 : validHeights[0];

  for (const h of validHeights) {
    const opt = document.createElement("option");
    opt.value = String(h);
    opt.textContent = QUALITY_LABELS[h] || `${h}p`;
    if (h === defaultHeight) {
      opt.selected = true;
    }
    els.qualitySelect.appendChild(opt);
  }

  state.maxHeight = defaultHeight;
}

/* ---------- Step 1: Media Inspection ---------- */

async function inspectUrl(rawUrl) {
  const trimmed = rawUrl.trim();
  cancelPendingInspect();
  setInputHint("");
  setInputError("");

  if (!trimmed) {
    resetPreviewAndJob();
    return;
  }

  resetPreviewAndJob();

  const controller = new AbortController();
  state.inspectController = controller;
  els.inspectLoading.hidden = false;

  try {
    const response = await fetch("/api/v1/media/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: trimmed }),
      signal: controller.signal,
    });

    if (!response.ok) {
      const msg = await parseErrorMessage(
        response,
        "Please enter a valid YouTube link."
      );
      setInputError(msg);
      return;
    }

    const info = await response.json();
    if (controller.signal.aborted) return;

    state.inspectedUrl = trimmed;
    state.media = info;
    renderMediaPreview(info);
  } catch (err) {
    if (err?.name === "AbortError") return;
    setInputError("Could not reach Orpheus. Please check that the server is running.");
  } finally {
    if (state.inspectController === controller) {
      state.inspectController = null;
      els.inspectLoading.hidden = true;
    }
  }
}

function renderMediaPreview(info) {
  els.previewTitle.textContent = info.title || "Untitled video";
  els.previewUploader.textContent = info.uploader || "YouTube";

  const formattedDuration = formatDuration(info.duration_seconds);
  if (formattedDuration) {
    els.previewDuration.textContent = formattedDuration;
    els.previewDuration.hidden = false;
  } else {
    els.previewDuration.textContent = "";
    els.previewDuration.hidden = true;
  }

  if (isSafeHttpUrl(info.thumbnail)) {
    els.previewThumb.onload = () => {
      els.previewThumb.hidden = false;
      els.previewThumbPlaceholder.hidden = true;
    };
    els.previewThumb.onerror = () => {
      els.previewThumb.hidden = true;
      els.previewThumbPlaceholder.hidden = false;
    };
    els.previewThumb.src = info.thumbnail;
  } else {
    els.previewThumb.removeAttribute("src");
    els.previewThumb.hidden = true;
    els.previewThumbPlaceholder.hidden = false;
  }

  els.liveWarning.hidden = !info.is_live;
  populateQualityOptions(info.available_heights);
  updateFormatUi();
  els.previewSection.hidden = false;
}

/* ---------- Step 2 & 3: Job Submission, SSE & File Download ---------- */

function buildFormatBadgeText() {
  const fmt = getSelectedFormat().toUpperCase();
  if (state.mode === "video" && state.maxHeight) {
    return `${fmt} · ${state.maxHeight}p`;
  }
  return fmt;
}

async function startDownloadJob() {
  if (isJobRunning() || !state.media || state.media.is_live || !state.inspectedUrl) {
    return;
  }

  closeActiveStream();
  resetTelemetrySmoothing();
  setInputHint("");
  state.submittingJob = true;
  state.cancellingJob = false;
  state.activeJobId = null;
  state.activeJobStatus = "queued";
  state.pollFailures = 0;

  setControlsDisabled(true);
  els.optionsPanel.hidden = true;
  renderProgressState({
    status: "queued",
    format: getSelectedFormat(),
    progress: null,
    error: null,
  });
  els.progressSection.hidden = false;

  const payload = {
    url: state.inspectedUrl,
    format: getSelectedFormat(),
    max_height: getSelectedMaxHeight(),
  };

  try {
    const response = await fetch("/api/v1/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      const msg = await parseErrorMessage(response, "Could not start the download.");
      state.submittingJob = false;
      handleJobUpdate({
        job_id: null,
        status: "failed",
        format: payload.format,
        progress: null,
        error: msg,
      });
      return;
    }

    const job = await response.json();
    state.submittingJob = false;
    state.activeJobId = job.job_id;
    handleJobUpdate(job);

    if (!TERMINAL_STATUSES.has(job.status)) {
      connectJobStream(job.job_id);
    }
  } catch {
    state.submittingJob = false;
    handleJobUpdate({
      job_id: null,
      status: "failed",
      format: payload.format,
      progress: null,
      error: "Lost connection to Orpheus while starting your download.",
    });
  }
}

function connectJobStream(jobId) {
  closeActiveStream();
  const url = `/api/v1/jobs/${encodeURIComponent(jobId)}/events`;
  const es = new EventSource(url);
  state.eventSource = es;

  const onFrame = (event) => {
    if (state.activeJobId !== jobId) return;
    try {
      const job = JSON.parse(event.data);
      handleJobUpdate(job);
    } catch {
      // Ignore malformed frame
    }
  };

  // Backend emits named `event: progress` frames; also bind `message` defensively
  es.addEventListener("progress", onFrame);
  es.addEventListener("message", onFrame);

  es.onerror = () => {
    if (state.eventSource === es) {
      es.close();
      state.eventSource = null;
    }
    if (state.activeJobId !== jobId || TERMINAL_STATUSES.has(state.activeJobStatus)) {
      return;
    }
    reconcileJobViaPolling(jobId);
  };
}

async function reconcileJobViaPolling(jobId) {
  if (state.activeJobId !== jobId || TERMINAL_STATUSES.has(state.activeJobStatus)) {
    return;
  }

  try {
    const response = await fetch(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
    if (!response.ok) {
      const msg = await parseErrorMessage(response, "Could not check download progress.");
      handleJobUpdate({
        job_id: jobId,
        status: "failed",
        format: getSelectedFormat(),
        progress: null,
        error: msg,
      });
      return;
    }

    state.pollFailures = 0;
    const job = await response.json();
    if (state.activeJobId !== jobId) return;

    handleJobUpdate(job);
    if (!TERMINAL_STATUSES.has(job.status)) {
      state.pollTimer = setTimeout(() => reconcileJobViaPolling(jobId), POLL_INTERVAL_MS);
    }
  } catch {
    state.pollFailures += 1;
    if (state.pollFailures >= 4) {
      handleJobUpdate({
        job_id: jobId,
        status: "failed",
        format: getSelectedFormat(),
        progress: null,
        error: "Lost connection to Orpheus while checking your download.",
      });
      return;
    }
    state.pollTimer = setTimeout(() => reconcileJobViaPolling(jobId), POLL_INTERVAL_MS);
  }
}

async function cancelActiveJob() {
  if (state.cancellingJob || !state.activeJobId || TERMINAL_STATUSES.has(state.activeJobStatus)) {
    return;
  }

  state.cancellingJob = true;
  els.cancelBtn.disabled = true;
  els.cancelBtnLabel.textContent = "Cancelling...";

  const jobId = state.activeJobId;
  try {
    await fetch(`/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
    });
  } catch {
    // Even if the request drops, tear down local UI cleanly
  } finally {
    state.cancellingJob = false;
    closeActiveStream();
    state.activeJobStatus = "cancelled";
    els.progressSection.hidden = true;
    els.optionsPanel.hidden = false;
    setControlsDisabled(false);
    updateFormatUi();
    setInputHint("Download cancelled.");
  }
}

function triggerBrowserFileDownload(fileUrl) {
  const link = document.createElement("a");
  link.href = fileUrl;
  link.setAttribute("download", "");
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

function handleJobUpdate(job) {
  if (job.job_id && state.activeJobId && job.job_id !== state.activeJobId) {
    return;
  }

  state.activeJobStatus = job.status;
  if (job.title && state.media) {
    els.previewTitle.textContent = job.title;
  }

  if (TERMINAL_STATUSES.has(job.status)) {
    closeActiveStream();
  }

  if (job.status === "cancelled") {
    els.progressSection.hidden = true;
    els.optionsPanel.hidden = false;
    setControlsDisabled(false);
    updateFormatUi();
    setInputHint("Download cancelled.");
    return;
  }

  renderProgressState(job);

  if (job.status === "completed" && job.job_id) {
    const fileUrl = `/api/v1/jobs/${encodeURIComponent(job.job_id)}/file`;
    els.downloadAgainLink.href = fileUrl;
    setControlsDisabled(false);

    if (state.autoDownloadedJobId !== job.job_id) {
      state.autoDownloadedJobId = job.job_id;
      triggerBrowserFileDownload(fileUrl);
    }
  } else if (job.status === "failed") {
    setControlsDisabled(false);
  }
}

function renderProgressState(job) {
  const status = job.status || "queued";
  els.jobStatusText.textContent = STATUS_COPY[status] || "Working...";
  els.jobFormatBadge.textContent = buildFormatBadgeText();

  els.statusIcon.className = "status-indicator";
  els.progressTrack.className = "progress-track";

  const rawPercent = job.progress?.percent;
  const hasDeterminatePercent =
    status === "downloading" && typeof rawPercent === "number" && Number.isFinite(rawPercent);

  if (status === "completed") {
    els.statusIcon.classList.add("is-complete");
    els.progressTrack.classList.add("is-complete");
    els.progressFill.style.width = "100%";
    els.progressTrack.setAttribute("aria-valuenow", "100");
    els.jobPercent.textContent = "100%";
    clearTelemetryDisplay();
    if (typeof job.file_size_bytes === "number" && job.file_size_bytes > 0) {
      els.jobEta.textContent = formatBytes(job.file_size_bytes);
    }
    els.jobMetaRow.hidden = false;
    els.jobActiveActions.hidden = true;
    els.jobErrorBox.hidden = true;
    els.jobDoneActions.hidden = false;
    return;
  }

  if (status === "failed") {
    els.statusIcon.classList.add("is-failed");
    els.progressTrack.classList.add("is-failed");
    els.progressFill.style.width = "100%";
    els.progressTrack.removeAttribute("aria-valuenow");
    els.jobMetaRow.hidden = true;
    els.jobActiveActions.hidden = true;
    els.jobDoneActions.hidden = true;
    els.jobErrorText.textContent = humanizeBackendError(job.error, 422);
    els.jobErrorBox.hidden = false;
    return;
  }

  // Active states: queued, downloading, converting
  els.statusIcon.classList.add("is-active");
  els.jobErrorBox.hidden = true;
  els.jobDoneActions.hidden = true;
  els.jobActiveActions.hidden = false;
  els.cancelBtn.disabled = state.cancellingJob || state.submittingJob || !state.activeJobId;
  els.cancelBtnLabel.textContent = state.cancellingJob ? "Cancelling..." : "Cancel Download";
  els.jobMetaRow.hidden = false;

  if (hasDeterminatePercent) {
    const clamped = Math.max(0, Math.min(100, rawPercent));
    els.progressFill.style.width = `${clamped}%`;
    els.progressTrack.setAttribute("aria-valuenow", String(Math.round(clamped)));
    els.jobPercent.textContent = `${Math.round(clamped)}%`;
    updateSmoothedTelemetry(job.progress, clamped);
  } else {
    els.progressTrack.classList.add("is-indeterminate");
    els.progressTrack.removeAttribute("aria-valuenow");
    els.jobPercent.textContent = status === "converting" ? "Converting..." : "";
    clearTelemetryDisplay();
  }
}

/* ---------- Footer: Health & Updater ---------- */

async function loadSystemHealth() {
  try {
    const response = await fetch("/health");
    if (!response.ok) throw new Error("Health probe failed");
    const data = await response.json();

    els.footerVersion.textContent = `${data.app || "Orpheus"} v${data.version || "0.1.0"}`;

    if (data.status === "ok") {
      els.healthDot.className = "health-dot is-ok";
      els.healthBanner.hidden = true;
    } else {
      els.healthDot.className = "health-dot is-bad";
      els.healthBannerText.textContent = "Orpheus reported a degraded status. Downloads may not work properly.";
      els.healthBanner.hidden = false;
    }
  } catch {
    els.healthDot.className = "health-dot is-bad";
    els.healthBannerText.textContent =
      "Orpheus cannot reach the local server right now. Please make sure it is running.";
    els.healthBanner.hidden = false;
  }
}

function setUpdateButtonState(label, variant = "", autoResetMs = 0) {
  if (state.updateResetTimer) {
    clearTimeout(state.updateResetTimer);
    state.updateResetTimer = null;
  }
  els.updateBtn.className = "footer-update-btn";
  if (variant) {
    els.updateBtn.classList.add(variant);
  }
  els.updateBtn.textContent = label;

  if (autoResetMs > 0) {
    state.updateResetTimer = setTimeout(() => {
      state.updateResetTimer = null;
      if (!state.updatingEngine) {
        els.updateBtn.className = "footer-update-btn";
        els.updateBtn.textContent = "Check for updates";
      }
    }, autoResetMs);
  }
}

function renderUpdaterStatus(status, showResultFeedback = false) {
  els.footerYtdlp.textContent = status.current_version
    ? `yt-dlp ${status.current_version}`
    : "Engine ready";

  const busy = Boolean(status.updating) || state.updatingEngine;
  els.updateBtn.disabled = busy;

  if (busy) {
    setUpdateButtonState("Checking...");
    return;
  }

  if (!showResultFeedback) {
    return;
  }

  if (status.last_result === "updated") {
    const label = status.current_version
      ? `Updated to ${status.current_version}`
      : "Updated";
    setUpdateButtonState(label, "is-success", 5000);
  } else if (status.last_result === "up_to_date") {
    setUpdateButtonState("Up to date", "is-success", 4000);
  } else if (status.last_result === "failed") {
    setUpdateButtonState("Update failed", "is-error", 5000);
  }
}

async function loadUpdaterStatus() {
  try {
    const response = await fetch("/api/v1/system/updater");
    if (!response.ok) return;
    const status = await response.json();
    renderUpdaterStatus(status, false);
  } catch {
    // Non-blocking footer check
  }
}

async function runManualUpdate() {
  if (state.updatingEngine) return;

  state.updatingEngine = true;
  els.updateBtn.disabled = true;
  setUpdateButtonState("Checking...");

  try {
    const response = await fetch("/api/v1/system/updater/run", { method: "POST" });
    if (!response.ok) {
      const label = response.status === 409 ? "Finish download first" : "Update failed";
      setUpdateButtonState(label, "is-error", 4000);
      return;
    }
    const status = await response.json();
    state.updatingEngine = false;
    renderUpdaterStatus(status, true);
  } catch {
    setUpdateButtonState("Server unreachable", "is-error", 4000);
  } finally {
    state.updatingEngine = false;
    els.updateBtn.disabled = false;
  }
}

/* ---------- Event Listeners ---------- */

function resetAllToFreshInput() {
  cancelPendingInspect();
  setInputError("");
  setInputHint("");
  resetPreviewAndJob();
  els.urlInput.value = "";
  syncClearButton();
  els.urlInput.focus();
}

els.inspectForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (isJobRunning()) return;
  inspectUrl(els.urlInput.value);
});

els.urlInput.addEventListener("paste", () => {
  if (isJobRunning()) return;
  setTimeout(() => {
    syncClearButton();
    if (els.urlInput.value.trim()) {
      inspectUrl(els.urlInput.value);
    }
  }, 0);
});

els.urlInput.addEventListener("input", () => {
  syncClearButton();
  setInputHint("");
  setInputError("");
  cancelPendingInspect();

  const current = els.urlInput.value.trim();
  if (current !== state.inspectedUrl) {
    resetPreviewAndJob();
  }

  if (looksLikeCompleteUrl(current)) {
    state.typingDebounceTimer = setTimeout(() => {
      inspectUrl(els.urlInput.value);
    }, TYPING_INSPECT_DEBOUNCE_MS);
  }
});

els.clearBtn.addEventListener("click", () => {
  if (isJobRunning()) return;
  resetAllToFreshInput();
});

els.pasteBtn.addEventListener("click", async () => {
  if (isJobRunning()) return;
  setInputHint("");
  setInputError("");

  if (!navigator.clipboard || typeof navigator.clipboard.readText !== "function") {
    els.urlInput.focus();
    setInputHint("Click inside the box and press Ctrl+V to paste your link.");
    return;
  }

  try {
    const clipText = (await navigator.clipboard.readText()).trim();
    if (!clipText) {
      els.urlInput.focus();
      setInputHint("Your clipboard is empty. Copy a YouTube link first, then click Paste.");
      return;
    }
    els.urlInput.value = clipText;
    syncClearButton();
    inspectUrl(clipText);
  } catch {
    els.urlInput.focus();
    setInputHint("Click inside the box and press Ctrl+V to paste your link.");
  }
});

els.modeAudioBtn.addEventListener("click", () => {
  if (isJobRunning() || state.mode === "audio") return;
  state.mode = "audio";
  updateFormatUi();
});

els.modeVideoBtn.addEventListener("click", () => {
  if (isJobRunning() || state.mode === "video") return;
  state.mode = "video";
  updateFormatUi();
});

for (const btn of els.audioFormatBtns) {
  btn.addEventListener("click", () => {
    if (isJobRunning()) return;
    state.audioFormat = btn.dataset.audioFormat;
    updateFormatUi();
  });
}

for (const btn of els.videoFormatBtns) {
  btn.addEventListener("click", () => {
    if (isJobRunning()) return;
    state.videoFormat = btn.dataset.videoFormat;
    updateFormatUi();
  });
}

els.qualitySelect.addEventListener("change", () => {
  const parsed = Number.parseInt(els.qualitySelect.value, 10);
  state.maxHeight = Number.isInteger(parsed) ? parsed : null;
  updateFormatUi();
});

els.downloadBtn.addEventListener("click", () => {
  startDownloadJob();
});

els.cancelBtn.addEventListener("click", () => {
  cancelActiveJob();
});

els.retryBtn.addEventListener("click", () => {
  startDownloadJob();
});

els.errorResetBtn.addEventListener("click", () => {
  resetAllToFreshInput();
});

els.resetBtn.addEventListener("click", () => {
  resetAllToFreshInput();
});

els.updateBtn.addEventListener("click", () => {
  runManualUpdate();
});

window.addEventListener("beforeunload", () => {
  closeActiveStream();
  cancelPendingInspect();
});

/* ---------- Startup ---------- */
syncClearButton();
updateFormatUi();
loadSystemHealth();
loadUpdaterStatus();
