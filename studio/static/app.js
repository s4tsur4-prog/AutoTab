"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
  const ROOTS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
  const TUNINGS = {
    standard: [64, 59, 55, 50, 45, 40],
    drop_d: [64, 59, 55, 50, 45, 38],
    d_standard: [62, 57, 53, 48, 43, 38],
    half_step_down: [63, 58, 54, 49, 44, 39],
  };
  const TUNING_LABELS = {standard: "Standard", drop_d: "Drop D", d_standard: "D standard", half_step_down: "Turun ½ nada"};
  const TECHNIQUES = {picked: "Dipetik", slap: "Slap", slide: "Slide", slide_up: "Slide naik", slide_down: "Slide turun", hammer_on: "Hammer-on", pull_off: "Pull-off", bend: "Bend", vibrato: "Vibrato", palm_mute: "Palm mute", tapping: "Tapping", harmonic: "Harmonic"};
  const GLYPHS = {picked: "", slap: "S", slide: "/", slide_up: "/", slide_down: "\\", hammer_on: "h", pull_off: "p", bend: "b", vibrato: "~", palm_mute: "PM", tapping: "T", harmonic: "◇"};
  const STATE_LABELS = {queued: "Dalam antrean", processing: "Menganalisis", running: "Menganalisis", ready: "Siap dipelajari", completed: "Siap dipelajari", error: "Perlu diperiksa", failed: "Perlu diperiksa"};
  const state = {
    projects: [], project: null, draft: null, source: "file", busy: false, dirty: false,
    undo: [], timer: null, pollErrors: 0, capabilities: {}, selectedNote: null,
    selectedChord: null, loop: {a: 0, b: 0, enabled: false}, selectedMedia: null,
    audioContext: null, synthNodes: [], synthMaster: null, synthTimer: null, toastTimer: null,
    confirmResolve: null, pollGeneration: 0, sourceGeneration: 0,
    playAttempt: 0, audioError: false,
  };
  const audio = $("audio");
  const copy = (obj) => JSON.parse(JSON.stringify(obj));
  const escapeHTML = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[ch]));
  const clamp = (value, min, max) => Math.max(min, Math.min(max, Number(value)));
  const isReady = (project) => ["ready", "completed"].includes(project?.status);
  const isFailed = (project) => ["error", "failed"].includes(project?.status);
  const midiName = (midi) => `${NOTES[((Math.round(Number(midi)) % 12) + 12) % 12]}${Math.floor(Number(midi) / 12) - 1}`;
  const duration = () => Math.max(0, Number(state.draft?.duration || state.project?.analysis?.duration || audio.duration || 0));
  const elapsed = () => Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
  function timeLabel(seconds, decimals = false) {
    const n = Math.max(0, Number(seconds) || 0);
    const minutes = Math.floor(n / 60);
    const part = decimals ? (n % 60).toFixed(1).padStart(4, "0") : Math.floor(n % 60).toString().padStart(2, "0");
    return `${minutes}:${part}`;
  }
  function pitchClass(name) {
    if (name === undefined || name === null) return null;
    if (typeof name === "number") return ((name % 12) + 12) % 12;
    const normalized = String(name).trim().replace(/♯/g, "#").replace(/♭/g, "b");
    const match = /^([A-G])([#b]?)(?:m|maj|min|minor|major|\s+(?:mayor|major|minor))?$/i.exec(normalized);
    if (!match) return null;
    return ({C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11}[match[1].toUpperCase()] + (["#", "♯"].includes(match[2]) ? 1 : ["b", "♭"].includes(match[2]) ? -1 : 0) + 12) % 12;
  }
  function setNotice(message, type = "info") {
    $("notice").textContent = message || "";
    $("notice").className = `notice${type === "error" ? " error" : ""}`;
    $("notice").hidden = !message;
  }
  function toast(message, error = false) {
    clearTimeout(state.toastTimer);
    $("toast").textContent = message;
    $("toast").className = `toast${error ? " error" : ""}`;
    $("toast").hidden = false;
    state.toastTimer = setTimeout(() => { $("toast").hidden = true; }, error ? 6000 : 3500);
  }
  function online(value) {
    $("connection-dot").className = `connection-dot ${value ? "online" : "offline"}`;
    $("connection-label").textContent = value ? "Studio terhubung" : "Koneksi terputus";
  }
  function friendlyError(data, fallback) {
    let detail = data?.detail ?? data?.message ?? data?.error ?? fallback;
    if (Array.isArray(detail)) detail = detail.map((item) => item?.msg || String(item)).join(". ");
    if (detail && typeof detail === "object") detail = detail.message || fallback;
    return String(detail || fallback);
  }
  async function api(path, options = {}) {
    const request = {...options, credentials: "same-origin", headers: {Accept: "application/json", ...(options.headers || {})}};
    if (options.body && !(options.body instanceof FormData) && typeof options.body !== "string") {
      request.headers["Content-Type"] = "application/json";
      request.body = JSON.stringify(options.body);
    }
    let response;
    try { response = await fetch(path, request); }
    catch (_) { online(false); throw new Error("Studio belum dapat dihubungi. Periksa koneksi, lalu coba lagi."); }
    online(true);
    const text = await response.text();
    let data;
    try { data = text ? JSON.parse(text) : {}; }
    catch (_) { throw new Error("Balasan studio tidak dapat dibaca. Muat ulang halaman atau coba lagi."); }
    if (!response.ok) {
      if (response.status === 401 && path !== "/api/session") {
        if (!$("auth-dialog").open) $("auth-dialog").showModal();
        const error = new Error("Masukkan kunci akses untuk membuka studio.");
        error.auth = true;
        throw error;
      }
      const error = new Error(friendlyError(data, `Permintaan belum berhasil (${response.status}).`));
      error.status = response.status;
      throw error;
    }
    return data;
  }
  function readyControls() {
    const canEdit = isReady(state.project) && !state.busy;
    ["save-edits", "undo-edit", "add-note", "transpose-down", "transpose-up", "target-key", "transpose-reset", "edit-bpm-button", "edit-key-button", "reset-project"].forEach((id) => { $(id).disabled = !canEdit; });
    $("save-edits").disabled = !canEdit || !state.dirty;
    $("undo-edit").disabled = !canEdit || (!state.undo.length && !Number(state.project?.history_count || 0));
    $("undo-edit").title = state.undo.length ? "Urungkan perubahan draf terakhir" : "Urungkan koreksi atau transpose terakhir yang sudah disimpan";
    $("dirty-label").hidden = !state.dirty;
    $("transpose-down").disabled = !canEdit || Number(state.project?.transposition || 0) <= -12;
    $("transpose-up").disabled = !canEdit || Number(state.project?.transposition || 0) >= 12;
    const key = state.draft?.key;
    const knownRoot = key ? pitchClass(typeof key === "string" ? key : key.root ?? key.label) : null;
    $("target-key").disabled = !canEdit || knownRoot == null;
    $("target-key").title = knownRoot == null ? "Nada dasar belum pasti. Tombol + dan − tetap dapat digunakan untuk transpose." : "Ubah nada dasar chord, tab, dan audio";
    $("analyze-button").disabled = state.busy || state.capabilities.ffmpeg === false;
    $("demo-button").disabled = state.busy || state.capabilities.ffmpeg === false;
  }
  function busy(value) {
    state.busy = value;
    readyControls();
  }
  function showSource(source) {
    state.source = source;
    $("file-panel").hidden = source !== "file";
    $("url-panel").hidden = source !== "url";
    $("audio-file").disabled = source !== "file";
    $("youtube-url").disabled = source !== "url";
    for (const type of ["file", "url"]) $(type + "-tab").setAttribute("aria-selected", String(type === source));
  }
  function showFile(file) {
    $("file-name").textContent = file?.name || "Pilih file audio";
    $("file-help").textContent = file ? `${(file.size / (1024 * 1024)).toFixed(1)} MB · siap dipilih` : "atau tarik file ke sini";
  }
  function confirmAction(title, text, accept = "Lanjutkan", cancel = "Batal") {
    if (state.confirmResolve) state.confirmResolve(false);
    $("confirm-title").textContent = title;
    $("confirm-description").textContent = text;
    $("confirm-yes").textContent = accept;
    $("confirm-no").textContent = cancel;
    $("confirm-dialog").showModal();
    return new Promise((resolve) => { state.confirmResolve = resolve; });
  }
  function finishConfirm(accepted) {
    $("confirm-dialog").close();
    const resolve = state.confirmResolve;
    state.confirmResolve = null;
    if (resolve) resolve(accepted);
  }
  async function mayLeave() {
    if (state.busy) { toast("Tunggu proses penyimpanan atau pengiriman audio selesai."); return false; }
    return !state.dirty || await confirmAction("Koreksi belum disimpan", "Koreksi pada draf ini akan hilang jika berpindah. Tetap di latihan untuk menyimpannya, atau lanjutkan tanpa menyimpan.", "Pindah tanpa menyimpan", "Tetap di sini");
  }
  async function showImport() {
    if (!(await mayLeave())) return;
    clearTimeout(state.timer);
    state.pollGeneration++;
    stopSynth();
    audio.pause();
    state.project = null;
    state.draft = null;
    state.dirty = false;
    state.undo = [];
    $("project-view").hidden = true;
    $("import-view").hidden = false;
    setNotice("");
    renderProjectList();
    readyControls();
    history.replaceState(null, "", location.pathname);
    $("welcome-title").scrollIntoView({block: "start", behavior: "smooth"});
  }
  async function refreshProjects() {
    const data = await api("/api/projects");
    state.projects = Array.isArray(data) ? data : (data.projects || []);
    renderProjectList();
  }
  function renderProjectList() {
    $("project-count").textContent = String(state.projects.length);
    if (!state.projects.length) {
      $("project-list").innerHTML = '<p class="sidebar-empty">Audio yang dianalisis akan tersimpan di sini.</p>';
      return;
    }
    $("project-list").innerHTML = state.projects.map((project) => `<button class="project-item${project.id === state.project?.id ? " active" : ""}" data-project="${escapeHTML(project.id)}" ${project.id === state.project?.id ? 'aria-current="page"' : ""}><span class="project-icon" aria-hidden="true">${isReady(project) ? "♫" : isFailed(project) ? "!" : "◌"}</span><span class="project-item-text"><strong>${escapeHTML(project.title || "Audio latihan")}</strong><small>${escapeHTML(STATE_LABELS[project.status] || project.status || "Tersimpan")}</small></span></button>`).join("");
  }
  function updateSummary(project) {
    const index = state.projects.findIndex((item) => item.id === project.id);
    const summary = {id: project.id, title: project.title, status: project.status, progress: project.progress, message: project.message, updated_at: project.updated_at};
    if (index < 0) state.projects.unshift(summary); else state.projects[index] = summary;
    renderProjectList();
  }
  async function selectProject(id, force = false) {
    if (!force && state.project?.id === id) return;
    if (!force && !(await mayLeave())) return;
    clearTimeout(state.timer);
    const generation = ++state.pollGeneration;
    stopSynth();
    audio.pause();
    setNotice("");
    try {
      const project = await api(`/api/projects/${encodeURIComponent(id)}`);
      if (generation !== state.pollGeneration) return;
      applyProject(project, true);
      state.pollErrors = 0;
      history.replaceState(null, "", `${location.pathname}#${encodeURIComponent(id)}`);
      if (!isReady(project) && !isFailed(project)) schedulePoll(id, generation);
    } catch (error) { if (!error.auth) setNotice(error.message, "error"); }
  }
  function schedulePoll(id, generation) {
    clearTimeout(state.timer);
    state.timer = setTimeout(async () => {
      if (generation !== state.pollGeneration || state.project?.id !== id) return;
      try {
        const project = await api(`/api/projects/${encodeURIComponent(id)}`);
        if (generation !== state.pollGeneration) return;
        const justReady = isReady(project);
        applyProject(project, justReady);
        state.pollErrors = 0;
        if (!justReady && !isFailed(project)) schedulePoll(id, generation);
        else if (justReady) toast("Audio siap dipelajari.");
      } catch (error) {
        if (!error.auth) {
          state.pollErrors++;
          setNotice(`${error.message} Status akan dicoba lagi otomatis.`, "error");
          if (state.pollErrors < 10) schedulePoll(id, generation);
        }
      }
    }, state.pollErrors ? 6000 : 2000);
  }
  function applyProject(project, replaceDraft = true) {
    const previousId = state.project?.id;
    const previousTransposition = state.project?.transposition;
    state.project = project;
    if (replaceDraft) {
      state.draft = copy(project.analysis || {});
      state.draft.notes ||= [];
      state.draft.chords ||= [];
      state.dirty = false;
      state.undo = [];
    }
    $("import-view").hidden = true;
    $("project-view").hidden = false;
    $("active-title").textContent = project.title || "Audio latihan";
    const start = Number(project.source?.start ?? project.source?.start_sec ?? project.settings?.start ?? 0);
    $("project-subtitle").textContent = `${TUNING_LABELS[project.settings?.tuning] || "Standard"} · ${project.settings?.capo ? `Capo fret ${project.settings.capo}` : "Tanpa capo"}${start ? ` · Sumber mulai ${timeLabel(start)}` : ""}`;
    $("project-status").textContent = STATE_LABELS[project.status] || project.status;
    $("project-status").className = `status-pill${isReady(project) ? " ready" : isFailed(project) ? " error" : ""}`;
    $("processing-panel").hidden = isReady(project) || isFailed(project);
    $("project-error").hidden = !isFailed(project);
    $("workspace").hidden = !isReady(project);
    if (isFailed(project)) $("project-error-message").textContent = friendlyError(project, "Analisis belum berhasil. Coba bagian lebih pendek atau unggah file audio lain.");
    else if (!isReady(project)) {
      $("processing-title").textContent = project.status === "queued" ? "Audio masuk antrean" : "Menganalisis audio";
      $("processing-message").textContent = project.message || "Memproses bagian audio yang dipilih…";
      const progress = clamp(project.progress ?? 0, 0, 100);
      $("job-progress").value = progress;
      $("job-progress").textContent = `${Math.round(progress)}%`;
    } else {
      renderAnalysis();
      configureMedia(previousId !== project.id, previousTransposition !== project.transposition);
      setNotice("");
    }
    updateSummary(project);
    readyControls();
  }
  function renderAnalysis() {
    const analysis = state.draft || {};
    const bpm = Number(analysis.bpm);
    $("tempo-label").textContent = analysis.tempo_source === "user" ? "Tempo dikoreksi" : "Tempo perkiraan";
    $("bpm-value").innerHTML = `${bpm > 0 ? escapeHTML(Number(bpm.toFixed(1))) : "—"}<small>BPM</small>`;
    const key = analysis.key || {};
    const mode = String(key.mode || "");
    const keySourceLabel = key.source === "user" ? "dikoreksi" : "perkiraan";
    $("key-label").textContent = key.source === "user" ? "Nada dasar dikoreksi" : "Nada dasar perkiraan";
    const keyText = typeof key === "string" ? key : key.label || (key.root ? `${key.root}${["minor", "min"].includes(mode) ? "m" : ""}` : "—");
    $("key-value").textContent = keyText;
    $("key-mode").textContent = ["minor", "min"].includes(mode) ? `Minor · ${keySourceLabel}` : ["major", "maj"].includes(mode) ? `Mayor · ${keySourceLabel}` : "Periksa bersama audio";
    $("duration-value").textContent = timeLabel(analysis.duration);
    $("note-count").textContent = `${analysis.notes?.length || 0} nada · ${analysis.chords?.length || 0} bagian chord`;
    const root = pitchClass(key.root ?? keyText);
    $("target-key").value = root === null ? "" : String(root);
    const transposition = Number(state.project.transposition || 0);
    $("transpose-reset").textContent = transposition === 0 ? "Nada asli" : `${transposition > 0 ? "+" : ""}${transposition} semitone · kembali ke asli`;
    const warnings = Array.isArray(analysis.warnings) ? analysis.warnings : [];
    $("analysis-warnings").hidden = !warnings.length;
    $("analysis-warnings").innerHTML = warnings.length ? `<details><summary>${warnings.length} catatan analisis</summary>${warnings.map((warning) => `<p>${escapeHTML(typeof warning === "object" ? warning.message || JSON.stringify(warning) : warning)}</p>`).join("")}</details>` : "";
    renderChords();
    renderTab();
    const techniques = [...new Set((analysis.notes || []).map((note) => note.technique).filter(Boolean))];
    $("technique-summary").innerHTML = techniques.map((technique) => `<span class="tag">${escapeHTML(TECHNIQUES[technique] || technique)}</span>`).join("");
    const tone = analysis.tone || {};
    $("tone-description").textContent = tone.description || tone.message || "Pengenalan efek otomatis belum tersedia pada versi ini. Dengarkan stem gitar untuk membandingkan karakter suara.";
    $("tone-note").textContent = "Nama merek atau perangkat asli tidak disimpulkan dari tab.";
    const id = encodeURIComponent(state.project.id);
    for (const [element, format] of [["export-txt", "txt"], ["export-midi", "mid"], ["export-json", "json"]]) $(element).href = `/api/projects/${id}/export/${format}`;
    readyControls();
  }
  function renderChords() {
    const chords = state.draft?.chords || [];
    $("chord-list").innerHTML = chords.length ? chords.map((chord, index) => {
      const unknown = !chord.label || ["N", "N.C.", "NC", "?"].includes(String(chord.label).toUpperCase());
      const label = unknown ? "Belum pasti" : chord.label;
      return `<button class="chord-chip${chord.edited ? " edited" : ""}${unknown ? " unknown" : ""}" data-chord="${index}" aria-label="${escapeHTML(label)}, ${timeLabel(chord.start)}. Klik untuk koreksi"><strong>${escapeHTML(label)}</strong><small>${timeLabel(chord.start)} – ${timeLabel(chord.end)}</small></button>`;
    }).join("") : '<p class="empty-copy">Belum ada chord yang dapat ditampilkan untuk bagian ini.</p>';
  }
  function renderTab() {
    const notes = state.draft?.notes || [];
    const total = duration();
    const tuning = TUNINGS[state.project.settings?.tuning] || TUNINGS.standard;
    const capo = Number(state.project.settings?.capo || 0);
    $("tuning-description").textContent = `${TUNING_LABELS[state.project.settings?.tuning] || "Standard"} · ${[...tuning].reverse().map((midi) => NOTES[midi % 12]).join(" ")} · ${capo ? `capo ${capo}, fret dihitung dari capo` : "fret dihitung dari nut"}`;
    if (!notes.length) {
      $("tab-content").innerHTML = '<p class="empty-copy">Belum ada nada yang dapat dibaca. Coba bagian gitar yang lebih jelas, atau tambahkan nada untuk mulai membuat koreksi.</p>';
      $("unassigned-notes").hidden = true;
      return;
    }
    const width = 850, height = 222, left = 43, right = 21, top = 32, gap = 27, windowSeconds = 8;
    const count = Math.max(1, Math.ceil(total / windowSeconds));
    const blocks = [];
    for (let block = 0; block < count; block++) {
      const start = block * windowSeconds;
      const end = Math.min(total, start + windowSeconds);
      const span = windowSeconds;
      const x = (time) => left + clamp((time - start) / span, 0, 1) * (width - left - right);
      let svg = `<svg viewBox="0 0 ${width} ${height}" role="group" aria-label="Tab ${timeLabel(start)} hingga ${timeLabel(end)}">`;
      for (let tick = 0; tick <= windowSeconds; tick++) {
        const t = start + tick;
        if (t > total) break;
        svg += `<line class="tab-tick" x1="${x(t)}" y1="${top - 11}" x2="${x(t)}" y2="${top + 5 * gap + 13}"/><text class="tab-time-label" x="${x(t)}" y="${height - 12}" text-anchor="middle">${timeLabel(t)}</text>`;
      }
      for (let string = 1; string <= 6; string++) {
        const y = top + (string - 1) * gap;
        svg += `<line class="tab-string${string > 3 ? " low-string" : ""}" x1="${left}" y1="${y}" x2="${width - right}" y2="${y}"/><text class="tab-string-label" x="19" y="${y + 4}" text-anchor="middle">${escapeHTML(NOTES[tuning[string - 1] % 12])}</text>`;
      }
      notes.forEach((note, index) => {
        if (Number(note.start) < start || Number(note.start) >= start + span || !Number.isInteger(Number(note.string)) || Number(note.string) < 1 || Number(note.string) > 6 || note.fret == null) return;
        const nx = x(Number(note.start)), ny = top + (Number(note.string) - 1) * gap;
        const edited = Boolean(note.edited || note.source === "user" || note.status === "edited");
        const noteWarnings = Array.isArray(note.warnings) ? note.warnings : [];
        const low = !edited && (noteWarnings.length > 0 || (note.confidence != null && Number.isFinite(Number(note.confidence)) && Number(note.confidence) < 0.45));
        const noteWidth = String(note.fret).length > 1 ? 25 : 21;
        const warningText = noteWarnings.map((warning) => typeof warning === "object" ? warning.message || JSON.stringify(warning) : warning).join("; ");
        const label = `${midiName(note.midi)}, senar ${note.string}, fret ${note.fret}, ${timeLabel(note.start, true)}${note.technique ? `, ${TECHNIQUES[note.technique] || note.technique}` : ""}${warningText ? `, perlu diperiksa: ${warningText}` : ""}`;
        svg += `<line class="tab-note-line" x1="${nx}" y1="${ny}" x2="${Math.max(nx, x(Math.min(Number(note.end), start + span)))}" y2="${ny}"/><g class="tab-note${edited ? " edited" : ""}${low ? " low-confidence" : ""}${noteWarnings.length ? " has-warning" : ""}" data-note="${index}" tabindex="0" role="button" aria-label="${escapeHTML(label)}"><title>${escapeHTML(label)}</title><rect x="${nx - noteWidth / 2}" y="${ny - 10}" width="${noteWidth}" height="20" rx="5"/><text x="${nx}" y="${ny + 4}" text-anchor="middle">${escapeHTML(note.fret)}</text>${note.technique ? `<text class="technique-glyph" x="${nx + noteWidth / 2 + 5}" y="${ny - 6}">${escapeHTML(GLYPHS[note.technique] || "·")}</text>` : ""}</g>`;
      });
      svg += `<line class="tab-playhead" data-start="${start}" data-span="${span}" x1="${left}" x2="${left}" y1="${top - 15}" y2="${top + 5 * gap + 17}" visibility="hidden"/></svg>`;
      blocks.push(`<div class="tab-block"><div class="tab-window-label">${timeLabel(start)} — ${timeLabel(end)}</div>${svg}</div>`);
    }
    $("tab-content").innerHTML = blocks.join("");
    const unassigned = notes.map((note, index) => ({note, index})).filter(({note}) => !note.string || note.fret == null);
    $("unassigned-notes").hidden = !unassigned.length;
    $("unassigned-notes").innerHTML = unassigned.length ? `${unassigned.length} nada belum mendapat posisi yang dapat dimainkan. Klik untuk memeriksa.<br>${unassigned.map(({note, index}) => `<button class="small-button" data-note="${index}">${midiName(note.midi)} · ${timeLabel(note.start, true)}</button>`).join("")}` : "";
    updatePlayhead();
  }
  function configureMedia(reset = false, transposed = false) {
    const media = Array.isArray(state.project.media) ? state.project.media : [];
    const current = reset ? null : state.selectedMedia;
    $("audio-source").innerHTML = media.map((item) => `<option value="${escapeHTML(item.name)}">${escapeHTML(item.label || item.name)}</option>`).join("");
    const preferred = media.find((item) => item.name === current) || media.find((item) => item.name === "original") || media[0];
    if (preferred) {
      $("audio-source").value = preferred.name;
      const oldName = state.selectedMedia;
      state.selectedMedia = preferred.name;
      if (reset || transposed || oldName !== preferred.name || !audio.getAttribute("src")) loadAudio(preferred, reset);
    } else {
      audio.removeAttribute("src");
      audio.load();
      $("audio-message").textContent = "Tidak ada audio yang tersedia untuk latihan ini.";
      $("audio-message").hidden = false;
    }
    $("play-button").disabled = !preferred;
    $("audio-source").disabled = !media.length;
    if (reset) {
      state.loop = {a: 0, b: duration(), enabled: false};
      renderLoop();
    }
  }
  function loadAudio(media, reset = false) {
    // Snapshot the old source before pause/load clears its ended state. A prior
    // source switch could leave it at duration - 0.01, so include that tiny tail.
    const oldPosition = elapsed(), oldDuration = Number(audio.duration);
    const finished = audio.ended || (Number.isFinite(oldDuration) && oldDuration > 0 && oldPosition >= oldDuration - 0.05);
    const position = reset || finished ? 0 : oldPosition;
    const resume = !reset && !finished && !audio.paused;
    audio.pause();
    const generation = ++state.sourceGeneration;
    state.playAttempt++;
    state.audioError = false;
    const url = new URL(media.url, location.href);
    if (url.origin !== location.origin) {
      $("audio-message").textContent = "Alamat audio tidak berasal dari studio ini.";
      $("audio-message").hidden = false;
      return;
    }
    url.searchParams.set("semitones", String(Number(state.project.transposition || 0)));
    audio.src = url.pathname + url.search;
    audio.addEventListener("loadedmetadata", () => {
      if (generation !== state.sourceGeneration) return;
      // A fresh source already starts at zero. Avoid seeking while its first play
      // request is pending, and never defer play() to this non-gesture event.
      if (position > 0) {
        const end = Number.isFinite(audio.duration) ? audio.duration : duration();
        try { audio.currentTime = Math.min(position, Math.max(0, end - 0.01)); }
        catch (_) { audioMessage("Audio siap. Pilih kembali posisi yang ingin didengarkan."); }
      }
    }, {once: true});
    audio.load();
    playbackSpeed();
    audioMessage(Number(state.project.transposition || 0) ? "Menyiapkan audio sesuai transpose…" : "Menyiapkan audio…");
    // Source changes from the instrument selector retain the user's gesture.
    // A paused player stays paused; no new autoplay is introduced.
    if (resume) playAudio();
  }
  function playbackSpeed() {
    const rate = Number($("playback-speed").value);
    audio.defaultPlaybackRate = rate;
    audio.playbackRate = rate;
    audio.preservesPitch = true;
    if ("webkitPreservesPitch" in audio) audio.webkitPreservesPitch = true;
  }
  function audioMessage(message, error = false, code = "") {
    $("audio-message").textContent = message;
    $("audio-message").hidden = !message;
    $("audio-message").classList.toggle("audio-error", error);
    $("audio-message").dataset.error = code;
  }
  function playbackError(error) {
    const name = error?.name || "";
    const code = Number(error?.code || audio.error?.code || 0);
    // Changing sources or pressing pause can abort an outstanding play request.
    if (name === "AbortError" || code === 1) return;
    state.audioError = true;
    let message = "Audio belum dapat diputar. Coba tombol Putar pada pemutar bawaan perangkat di bawah pilihan instrumen.";
    if (name === "NotAllowedError") message = "Peramban belum mengizinkan pemutaran. Ketuk Putar pada pemutar bawaan perangkat yang terbuka di bawah pilihan instrumen.";
    else if (name === "NotSupportedError" || code === 4) message = "Audio belum dapat dibaca oleh peramban ini. Coba Audio asli atau pemutar bawaan perangkat.";
    else if (code === 2) message = "Audio gagal dimuat dari studio. Periksa koneksi lalu coba Putar lagi pada pemutar bawaan perangkat.";
    else if (code === 3) message = "Peramban gagal membaca data audio. Coba Audio asli atau buka kembali latihan ini.";
    audioMessage(message, true, name || `MEDIA_ERROR_${code}`);
    $("native-player").open = true;
  }
  function playbackFeedback() {
    if (state.audioError) return;
    if (audio.muted || audio.volume === 0) {
      audioMessage("Pemutar sedang disenyapkan. Nyalakan suara melalui pemutar bawaan perangkat di bawah pilihan instrumen.");
      $("native-player").open = true;
    } else audioMessage("");
  }
  async function playAudio() {
    stopSynth();
    const generation = state.sourceGeneration, attempt = ++state.playAttempt;
    try {
      // Call play() before any asynchronous work so a direct tap stays valid.
      await audio.play();
      if (generation !== state.sourceGeneration || attempt !== state.playAttempt) return;
      state.audioError = false;
      playbackFeedback();
    } catch (error) {
      if (generation !== state.sourceGeneration || attempt !== state.playAttempt) return;
      playbackError(error);
    }
  }
  function seek(time, play = false) {
    const available = Number.isFinite(audio.duration) ? audio.duration : duration();
    audio.currentTime = clamp(time, 0, Math.max(0, available - 0.001));
    updatePlayhead();
    if (play) playAudio();
  }
  function updatePlayhead() {
    const t = elapsed(), total = Number.isFinite(audio.duration) ? audio.duration : duration();
    $("seek").max = String(total || 1);
    $("seek").value = String(t);
    $("current-time").textContent = timeLabel(t);
    $("audio-duration").textContent = timeLabel(total);
    document.querySelectorAll(".tab-playhead").forEach((line) => {
      const start = Number(line.dataset.start), span = Number(line.dataset.span);
      const visible = t >= start && t < start + span;
      const x = 43 + ((t - start) / span) * (850 - 43 - 21);
      line.setAttribute("visibility", visible ? "visible" : "hidden");
      if (visible) { line.setAttribute("x1", String(x)); line.setAttribute("x2", String(x)); }
    });
    document.querySelectorAll(".tab-note").forEach((element) => {
      const note = state.draft?.notes?.[Number(element.dataset.note)];
      element.classList.toggle("playing", Boolean(note && t >= Number(note.start) && t < Number(note.end) && !audio.paused));
    });
    document.querySelectorAll(".chord-chip").forEach((element) => {
      const chord = state.draft?.chords?.[Number(element.dataset.chord)];
      element.classList.toggle("active", Boolean(chord && t >= Number(chord.start) && t < Number(chord.end)));
    });
  }
  function renderLoop() {
    $("loop-a-label").textContent = timeLabel(state.loop.a, true);
    $("loop-b-label").textContent = timeLabel(state.loop.b, true);
    $("toggle-loop").setAttribute("aria-pressed", String(state.loop.enabled));
    $("toggle-loop").textContent = state.loop.enabled ? "Loop aktif" : "Loop nonaktif";
  }
  function draftSnapshot() {
    state.undo.push(copy(state.draft));
    if (state.undo.length > 40) state.undo.shift();
    state.dirty = true;
  }
  async function saveEdits() {
    if (!state.dirty || state.busy) return true;
    busy(true);
    try {
      const payload = {revision: state.project.revision, notes: state.draft.notes, chords: state.draft.chords};
      const previous = state.project.analysis || {};
      if (state.draft.bpm !== previous.bpm || state.draft.tempo_source !== previous.tempo_source) payload.bpm = Number(state.draft.bpm) > 0 ? Number(state.draft.bpm) : null;
      if (JSON.stringify(state.draft.key) !== JSON.stringify(previous.key)) payload.key = state.draft.key;
      const project = await api(`/api/projects/${encodeURIComponent(state.project.id)}`, {method: "PATCH", body: payload});
      applyProject(project, true);
      toast("Koreksi tersimpan.");
      return true;
    } catch (error) {
      setNotice(error.status === 409 ? "Latihan ini berubah di halaman lain. Draf koreksi masih ada di halaman ini. Muat ulang proyek setelah menyimpan catatan perubahan yang diperlukan." : error.message, "error");
      return false;
    } finally { busy(false); }
  }
  async function transpose(semitones) {
    if (state.busy || !isReady(state.project)) return;
    if (state.dirty) {
      const accepted = await confirmAction("Simpan koreksi sebelum transpose?", "Koreksi yang sudah dibuat akan disimpan, kemudian nada dasar diubah.", "Simpan & ubah nada");
      if (!accepted || !(await saveEdits())) { renderAnalysis(); return; }
    }
    const offset = clamp(Math.round(semitones), -12, 12);
    if (offset === Number(state.project.transposition || 0)) return;
    busy(true);
    stopSynth();
    try {
      const project = await api(`/api/projects/${encodeURIComponent(state.project.id)}/transpose`, {method: "POST", body: {semitones: offset, revision: state.project.revision}});
      applyProject(project, true);
      toast(offset ? `Chord, tab, dan audio ditranspose ${offset > 0 ? "+" : ""}${offset} semitone.` : "Kembali ke nada asli.");
    } catch (error) { setNotice(error.message, "error"); renderAnalysis(); }
    finally { busy(false); }
  }
  function positions(midi) {
    const opens = TUNINGS[state.project?.settings?.tuning] || TUNINGS.standard;
    const capo = Number(state.project?.settings?.capo || 0);
    return opens.map((open, index) => ({string: index + 1, fret: Number(midi) - open - capo})).filter((position) => position.fret >= 0 && position.fret <= 24 - capo && Number.isInteger(position.fret));
  }
  function populatePositions(midi, preferred = null) {
    const alternatives = positions(midi);
    $("edit-position").innerHTML = '<option value="">Pilih otomatis saat disimpan</option>' + alternatives.map((position) => `<option value="${position.string}:${position.fret}">Senar ${position.string} · fret ${position.fret}</option>`).join("");
    if (preferred && alternatives.some((position) => position.string === Number(preferred.string) && position.fret === Number(preferred.fret))) $("edit-position").value = `${preferred.string}:${preferred.fret}`;
    else $("edit-position").value = alternatives.length ? `${alternatives[0].string}:${alternatives[0].fret}` : "";
  }
  function openNote(index, isNew = false) {
    if (state.busy) return;
    const note = isNew ? {midi: 64, start: Math.min(elapsed(), Math.max(0, duration() - 0.3)), end: Math.min(elapsed() + 0.3, duration()), technique: null} : state.draft.notes[index];
    if (!note) return;
    state.selectedNote = isNew ? null : index;
    $("note-dialog-title").textContent = isNew ? "Tambahkan nada" : `${midiName(note.midi)} · ${timeLabel(note.start, true)}`;
    const low = Math.min(28, Number(note.midi)), high = Math.max(100, Number(note.midi));
    $("edit-pitch").innerHTML = Array.from({length: high - low + 1}, (_, i) => `<option value="${i + low}">${midiName(i + low)}</option>`).join("");
    $("edit-pitch").value = String(note.midi);
    populatePositions(note.midi, note);
    $("edit-start").value = Number(note.start).toFixed(2);
    $("edit-end").value = Math.max(Number(note.start) + 0.01, Number(note.end)).toFixed(2);
    $("edit-start").max = String(duration());
    $("edit-end").max = String(duration());
    $("edit-technique").value = note.technique || "";
    const noteWarnings = Array.isArray(note.warnings) ? note.warnings : [];
    $("note-warnings").hidden = !noteWarnings.length;
    $("note-warnings").textContent = noteWarnings.length ? `Catatan analisis: ${noteWarnings.map((warning) => typeof warning === "object" ? warning.message || JSON.stringify(warning) : warning).join("; ")}` : "";
    $("delete-note").hidden = isNew;
    $("note-edit-message").hidden = true;
    seek(Number(note.start));
    $("note-dialog").showModal();
  }
  function editNote(event) {
    event.preventDefault();
    const start = Number($("edit-start").value), end = Number($("edit-end").value);
    if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start || end > duration() + 0.001) {
      $("note-edit-message").textContent = "Waktu selesai harus setelah waktu mulai dan masih berada dalam bagian audio.";
      $("note-edit-message").hidden = false;
      return;
    }
    const midi = Number($("edit-pitch").value);
    const position = $("edit-position").value.split(":");
    draftSnapshot();
    const previous = state.selectedNote === null ? {} : state.draft.notes[state.selectedNote];
    const note = {...previous, id: previous.id || `manual-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`, midi, start, end, string: position.length === 2 ? Number(position[0]) : null, fret: position.length === 2 ? Number(position[1]) : null, technique: $("edit-technique").value || null, technique_source: "user", edited: true, status: "edited"};
    if (state.selectedNote === null) state.draft.notes.push(note); else state.draft.notes[state.selectedNote] = note;
    state.draft.notes.sort((a, b) => a.start - b.start || a.midi - b.midi);
    $("note-dialog").close();
    renderAnalysis();
    toast("Draf diperbarui. Simpan koreksi jika sudah selesai.");
  }
  function openChord(index) {
    if (state.busy) return;
    const chord = state.draft.chords[index];
    if (!chord) return;
    state.selectedChord = index;
    $("edit-chord-label").value = chord.label || "";
    $("edit-chord-start").value = Number(chord.start).toFixed(2);
    $("edit-chord-end").value = Number(chord.end).toFixed(2);
    $("chord-edit-message").hidden = true;
    seek(Number(chord.start));
    $("chord-dialog").showModal();
  }
  function editChord(event) {
    event.preventDefault();
    const start = Number($("edit-chord-start").value), end = Number($("edit-chord-end").value), label = $("edit-chord-label").value.trim();
    if (!label || !Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start || end > duration() + 0.001) {
      $("chord-edit-message").textContent = "Isi nama chord dan waktu yang masih berada dalam bagian audio.";
      $("chord-edit-message").hidden = false;
      return;
    }
    draftSnapshot();
    state.draft.chords[state.selectedChord] = {...state.draft.chords[state.selectedChord], label, start, end, edited: true, source: "user"};
    state.draft.chords.sort((a, b) => a.start - b.start);
    $("chord-dialog").close();
    renderAnalysis();
    toast("Chord diperbarui di draf.");
  }
  function stopSynth() {
    clearTimeout(state.synthTimer);
    for (const node of state.synthNodes) { try { node.stop(); } catch (_) { /* Already ended. */ } }
    state.synthNodes = [];
    if (state.synthMaster) { state.synthMaster.disconnect(); state.synthMaster = null; }
    const button = $("tab-synth");
    if (button) { button.textContent = "▶ Suara tab"; button.classList.remove("synth-playing"); }
  }
  async function playSynth() {
    if (state.synthNodes.length) { stopSynth(); return; }
    const AudioContext = window.AudioContext || window.webkitAudioContext;
    if (!AudioContext) { toast("Peramban ini belum mendukung pemutar suara tab.", true); return; }
    audio.pause();
    try {
      state.audioContext ||= new AudioContext();
      await state.audioContext.resume();
      if (state.audioContext.state !== "running") {
        toast("Pemutar suara tab belum aktif. Ketuk Suara tab lagi.", true);
        return;
      }
    } catch (_) {
      toast("Pemutar suara tab belum dapat dimulai. Ketuk Suara tab lagi atau gunakan pemutar audio asli.", true);
      return;
    }
    const start = state.loop.enabled ? state.loop.a : elapsed();
    const end = state.loop.enabled ? state.loop.b : Math.min(duration(), start + 12);
    const notes = (state.draft?.notes || []).filter((note) => Number(note.start) >= start - 0.01 && Number(note.start) < end);
    if (!notes.length) { toast("Tidak ada nada tab pada bagian ini."); return; }
    const speed = Number($("playback-speed").value), now = state.audioContext.currentTime + 0.08;
    const master = state.audioContext.createGain();
    state.synthMaster = master;
    master.gain.value = 0.09;
    master.connect(state.audioContext.destination);
    for (const note of notes) {
      const oscillator = state.audioContext.createOscillator(), gain = state.audioContext.createGain();
      const t = now + Math.max(0, Number(note.start) - start) / speed;
      const length = Math.max(0.05, Math.min(Number(note.end), end) - Number(note.start)) / speed;
      oscillator.type = "triangle";
      oscillator.frequency.value = 440 * 2 ** ((Number(note.midi) - 69) / 12);
      gain.gain.setValueAtTime(0.001, t);
      gain.gain.exponentialRampToValueAtTime(0.65, t + 0.008);
      gain.gain.exponentialRampToValueAtTime(0.001, t + length + 0.08);
      oscillator.connect(gain); gain.connect(master);
      oscillator.start(t); oscillator.stop(t + length + 0.09);
      oscillator.addEventListener("ended", () => { oscillator.disconnect(); gain.disconnect(); });
      state.synthNodes.push(oscillator);
    }
    $("tab-synth").textContent = "■ Hentikan tab";
    $("tab-synth").classList.add("synth-playing");
    toast("Suara tab sintetis · untuk membandingkan nada, bukan efek gitar.");
    state.synthTimer = setTimeout(stopSynth, ((end - start) / speed + 0.3) * 1000);
  }
  async function importAudio(event) {
    event.preventDefault();
    if (state.busy) return;
    const file = $("audio-file").files[0], url = $("youtube-url").value.trim();
    if (state.source === "file" && !file) { toast("Pilih file audio terlebih dahulu.", true); $("audio-file").click(); return; }
    if (state.source === "url" && !url) { toast("Masukkan link YouTube terlebih dahulu.", true); $("youtube-url").focus(); return; }
    const form = new FormData();
    if (state.source === "file") form.append("file", file); else form.append("url", url);
    for (const [name, id] of [["title", "project-title"], ["start", "clip-start"], ["duration", "clip-duration"], ["tuning", "tuning"], ["capo", "capo"]]) form.append(name, $(id).value);
    form.append("separate", String($("separate").checked && !$("separate").disabled));
    busy(true);
    $("analyze-button").textContent = "Mengirim audio…";
    setNotice("");
    try {
      const project = await api("/api/projects", {method: "POST", body: form});
      state.dirty = false;
      await selectProject(project.id, true);
    } catch (error) { if (!error.auth) setNotice(error.message, "error"); }
    finally { busy(false); $("analyze-button").innerHTML = 'Analisis audio <span aria-hidden="true">→</span>'; }
  }
  async function createDemo() {
    if (state.busy) return;
    busy(true);
    setNotice("");
    try {
      const project = await api("/api/demo", {method: "POST"});
      state.dirty = false;
      await selectProject(project.id, true);
    } catch (error) { if (!error.auth) setNotice(error.message, "error"); }
    finally { busy(false); }
  }
  async function initialize() {
    try {
      const status = await api("/api/status");
      state.capabilities = status.capabilities || {};
      $("version-label").textContent = status.version ? `Versi ${status.version}` : "";
      if (state.capabilities.demucs === false) {
        $("separate").checked = false;
        $("separate").disabled = true;
        $("separation-hint").textContent = "Pemisahan instrumen belum tersedia di mesin ini. Gunakan rekaman gitar tunggal untuk hasil yang lebih jelas.";
      }
      if (state.capabilities.youtube === false) {
        $("url-tab").disabled = true;
        $("url-tab").title = "Impor YouTube belum tersedia di mesin ini.";
      }
      const maxDuration = status.limits?.duration_seconds || status.limits?.max_duration || status.limits?.max_clip_seconds;
      if (Number(maxDuration) > 0) $("clip-duration").max = String(maxDuration);
      if (state.capabilities.ffmpeg === false) setNotice("Pembaca file audio belum tersedia pada mesin studio. Instalasi perlu dilengkapi sebelum audio dapat dianalisis.", "error");
      readyControls();
      await refreshProjects();
      if (location.hash.length > 1) await selectProject(decodeURIComponent(location.hash.slice(1)), true);
    } catch (error) { if (!error.auth) setNotice(error.message, "error"); }
  }

  // Input, navigation, and importing.
  $("new-project").addEventListener("click", showImport);
  $("retry-import").addEventListener("click", showImport);
  $("project-list").addEventListener("click", (event) => { const item = event.target.closest("[data-project]"); if (item) selectProject(item.dataset.project); });
  document.querySelectorAll("[data-source]").forEach((button) => button.addEventListener("click", () => showSource(button.dataset.source)));
  $("audio-file").addEventListener("change", () => showFile($("audio-file").files[0]));
  for (const type of ["dragenter", "dragover"]) $("drop-zone").addEventListener(type, (event) => { event.preventDefault(); $("drop-zone").classList.add("drag-over"); });
  for (const type of ["dragleave", "drop"]) $("drop-zone").addEventListener(type, (event) => { event.preventDefault(); $("drop-zone").classList.remove("drag-over"); });
  $("drop-zone").addEventListener("drop", (event) => {
    const file = event.dataTransfer?.files?.[0];
    if (file) {
      const transfer = new DataTransfer(); transfer.items.add(file); $("audio-file").files = transfer.files; showFile(file);
    }
  });
  for (let i = 1; i <= 12; i++) $("capo").add(new Option(`Fret ${i}`, String(i)));
  function updateSettingsSummary() { $("settings-summary").textContent = `${TUNING_LABELS[$("tuning").value]} · ${Number($("capo").value) ? `capo ${$("capo").value}` : "tanpa capo"}`; }
  $("tuning").addEventListener("change", updateSettingsSummary); $("capo").addEventListener("change", updateSettingsSummary);
  $("import-form").addEventListener("submit", importAudio);
  $("demo-button").addEventListener("click", createDemo);
  $("confirm-no").addEventListener("click", () => finishConfirm(false));
  $("confirm-yes").addEventListener("click", () => finishConfirm(true));
  $("confirm-dialog").addEventListener("cancel", () => finishConfirm(false));
  document.querySelectorAll("[data-close]").forEach((button) => button.addEventListener("click", () => $(button.dataset.close).close()));

  // Playback and looping use the source audio's unmodified timestamps.
  $("play-button").addEventListener("click", () => audio.paused ? playAudio() : audio.pause());
  audio.addEventListener("play", () => { stopSynth(); $("play-symbol").textContent = "Ⅱ"; $("play-button").setAttribute("aria-label", "Jeda audio"); });
  audio.addEventListener("pause", () => { $("play-symbol").textContent = "▶"; $("play-button").setAttribute("aria-label", "Putar audio"); updatePlayhead(); });
  audio.addEventListener("loadedmetadata", updatePlayhead);
  audio.addEventListener("canplay", () => { if (!state.audioError) { if (audio.paused) audioMessage(""); else playbackFeedback(); } });
  audio.addEventListener("waiting", () => { if (!state.audioError) audioMessage("Audio sedang dimuat…"); });
  audio.addEventListener("playing", () => { state.audioError = false; playbackFeedback(); });
  audio.addEventListener("volumechange", () => { if (!audio.paused) playbackFeedback(); });
  audio.addEventListener("timeupdate", () => { if (state.loop.enabled && audio.currentTime >= state.loop.b) audio.currentTime = state.loop.a; updatePlayhead(); });
  audio.addEventListener("ended", () => { if (state.loop.enabled) { seek(state.loop.a); playAudio(); } });
  audio.addEventListener("error", () => {
    if (!audio.getAttribute("src")) return;
    playbackError(audio.error);
  });
  $("seek").addEventListener("input", () => seek(Number($("seek").value)));
  $("back-five").addEventListener("click", () => seek(elapsed() - 5));
  $("playback-speed").addEventListener("change", () => { playbackSpeed(); stopSynth(); });
  $("audio-source").addEventListener("change", () => {
    const media = state.project.media.find((item) => item.name === $("audio-source").value);
    if (media) { state.selectedMedia = media.name; loadAudio(media); }
  });
  $("set-loop-a").addEventListener("click", () => { state.loop.a = elapsed(); if (state.loop.b <= state.loop.a + 0.1) state.loop.b = Math.min(duration(), state.loop.a + 4); renderLoop(); });
  $("set-loop-b").addEventListener("click", () => { const t = elapsed(); if (t <= state.loop.a + 0.1) { toast("Titik B harus berada setelah titik A.", true); return; } state.loop.b = t; renderLoop(); });
  $("toggle-loop").addEventListener("click", () => {
    if (state.loop.b <= state.loop.a + 0.1) { toast("Pilih rentang A dan B terlebih dahulu.", true); return; }
    state.loop.enabled = !state.loop.enabled;
    if (state.loop.enabled && (elapsed() < state.loop.a || elapsed() >= state.loop.b)) seek(state.loop.a);
    renderLoop();
  });

  // Corrections and transposition.
  const unknownKeyOption = new Option("Belum pasti", "");
  unknownKeyOption.disabled = true;
  $("target-key").add(unknownKeyOption);
  ROOTS.forEach((name, index) => $("target-key").add(new Option(name, String(index))));
  ROOTS.forEach((name) => $("edit-key-root").add(new Option(name, name)));
  $("target-key").addEventListener("change", () => {
    const key = state.draft.key || {}, current = pitchClass(key.root ?? key.label ?? key);
    if (current === null) { toast("Nada dasar belum terdeteksi. Gunakan tombol + atau − untuk transpose.", true); return; }
    const original = (current - Number(state.project.transposition || 0) + 24) % 12;
    let offset = (Number($("target-key").value) - original + 12) % 12;
    if (offset > 6) offset -= 12;
    transpose(offset);
  });
  $("transpose-down").addEventListener("click", () => transpose(Number(state.project.transposition || 0) - 1));
  $("transpose-up").addEventListener("click", () => transpose(Number(state.project.transposition || 0) + 1));
  $("transpose-reset").addEventListener("click", () => transpose(0));
  $("save-edits").addEventListener("click", saveEdits);
  $("undo-edit").addEventListener("click", async () => {
    if (state.busy) return;
    if (state.undo.length) {
      state.draft = state.undo.pop();
      state.dirty = JSON.stringify(state.draft) !== JSON.stringify(state.project.analysis || {});
      renderAnalysis(); toast("Perubahan draf terakhir diurungkan.");
      return;
    }
    if (!Number(state.project?.history_count || 0)) return;
    busy(true);
    try {
      const project = await api(`/api/projects/${encodeURIComponent(state.project.id)}/undo`, {method: "POST", body: {revision: state.project.revision}});
      applyProject(project, true); toast("Perubahan tersimpan terakhir diurungkan.");
    } catch (error) { setNotice(error.message, "error"); }
    finally { busy(false); }
  });
  $("tab-content").addEventListener("click", (event) => { const element = event.target.closest("[data-note]"); if (element) openNote(Number(element.dataset.note)); });
  $("tab-content").addEventListener("keydown", (event) => {
    const element = event.target.closest("[data-note]");
    if (element && ["Enter", " "].includes(event.key)) { event.preventDefault(); openNote(Number(element.dataset.note)); }
  });
  $("unassigned-notes").addEventListener("click", (event) => { const element = event.target.closest("[data-note]"); if (element) openNote(Number(element.dataset.note)); });
  $("add-note").addEventListener("click", () => openNote(null, true));
  $("edit-pitch").addEventListener("change", () => populatePositions(Number($("edit-pitch").value)));
  $("note-form").addEventListener("submit", editNote);
  $("delete-note").addEventListener("click", () => {
    if (state.selectedNote === null) return;
    draftSnapshot(); state.draft.notes.splice(state.selectedNote, 1); $("note-dialog").close(); renderAnalysis(); toast("Nada dihapus dari draf. Urungkan jika diperlukan.");
  });
  $("preview-note").addEventListener("click", () => seek(Math.max(0, Number($("edit-start").value) - 0.2), true));
  $("chord-list").addEventListener("click", (event) => { const element = event.target.closest("[data-chord]"); if (element) openChord(Number(element.dataset.chord)); });
  $("chord-form").addEventListener("submit", editChord);
  $("preview-chord").addEventListener("click", () => seek(Number($("edit-chord-start").value), true));
  $("edit-bpm-button").addEventListener("click", () => { $("edit-bpm").value = Number(state.draft.bpm) || 120; $("tempo-dialog").showModal(); });
  $("tempo-form").addEventListener("submit", (event) => { event.preventDefault(); draftSnapshot(); state.draft.bpm = Number($("edit-bpm").value); state.draft.tempo_source = "user"; $("tempo-dialog").close(); renderAnalysis(); toast("Tempo diperbarui di draf."); });
  $("edit-key-button").addEventListener("click", () => {
    const key = state.draft.key || {}, root = pitchClass(key.root ?? key.label ?? key);
    $("edit-key-root").value = root == null ? "" : ROOTS[root];
    $("edit-key-mode").value = ["major", "minor"].includes(key.mode) ? key.mode : "";
    $("key-dialog").showModal();
  });
  $("key-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const root = $("edit-key-root").value, mode = $("edit-key-mode").value;
    if (!root || !["major", "minor"].includes(mode)) return;
    draftSnapshot();
    state.draft.key = {root, mode, label: root + (mode === "minor" ? "m" : ""), source: "user", status: "corrected"};
    $("key-dialog").close(); renderAnalysis(); toast("Nada dasar dikoreksi di draf. Simpan jika sudah sesuai.");
  });
  $("reset-project").addEventListener("click", async () => {
    if (state.busy || !(await confirmAction("Pulihkan analisis awal?", "Koreksi dan transpose pada latihan ini akan dikembalikan ke hasil analisis pertama.", "Pulihkan"))) return;
    busy(true);
    try { const project = await api(`/api/projects/${encodeURIComponent(state.project.id)}/reset`, {method: "POST", body: {revision: state.project.revision}}); applyProject(project, true); toast("Analisis awal dipulihkan."); }
    catch (error) { setNotice(error.message, "error"); }
    finally { busy(false); }
  });
  const synth = document.createElement("button"); synth.id = "tab-synth"; synth.className = "small-button tab-synth-button"; synth.textContent = "▶ Suara tab"; synth.title = "Putar nada tab sebagai suara sintetis, hingga 12 detik dari posisi saat ini atau rentang loop."; synth.addEventListener("click", playSynth); $("tab-description").after(synth);
  for (const id of ["export-txt", "export-midi", "export-json"]) $(id).addEventListener("click", (event) => { if (state.dirty) { event.preventDefault(); toast("Simpan koreksi terlebih dahulu agar hasil unduhan mengikuti draf.", true); } });
  $("auth-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = $("auth-form").querySelector("button[type=submit]"); button.disabled = true;
    try { await api("/api/session", {method: "POST", body: {token: $("access-token").value}}); $("access-token").value = ""; $("auth-error").hidden = true; $("auth-dialog").close(); await initialize(); }
    catch (error) { $("auth-error").textContent = error.message; $("auth-error").hidden = false; }
    finally { button.disabled = false; }
  });
  window.addEventListener("beforeunload", (event) => { if (state.dirty) { event.preventDefault(); event.returnValue = ""; } });
  document.addEventListener("keydown", (event) => {
    const tag = document.activeElement?.tagName;
    if (event.code === "Space" && isReady(state.project) && !["INPUT", "SELECT", "TEXTAREA", "BUTTON"].includes(tag) && !document.querySelector("dialog[open]") && !document.activeElement?.closest("[data-note]")) { event.preventDefault(); audio.paused ? playAudio() : audio.pause(); }
  });
  initialize();
})();
