(() => {
  const MAX_RECORD_MS = 28000; // Margin under Saaras REST 30s limit.

  const statusPill = document.getElementById("status-pill");
  const loginBox = document.getElementById("login-box");
  const loginForm = document.getElementById("login-form");
  const passcodeInput = document.getElementById("passcode-input");
  const loginError = document.getElementById("login-error");
  const workspace = document.getElementById("workspace");
  const nudgeBanner = document.getElementById("nudge-banner");
  const micBtn = document.getElementById("mic-btn");
  const lotusCanvas = document.getElementById("lotus-canvas");
  const lotusSvg = micBtn ? micBtn.querySelector(".lotus-svg") : null;
  const stopTtsBtn = document.getElementById("stop-tts-btn");
  const timerLabel = document.getElementById("timer-label");
  const timerBar = document.getElementById("timer-bar");
  const micStatus = document.getElementById("mic-status");
  const textForm = document.getElementById("text-form");
  const textInput = document.getElementById("text-input");
  const textSendBtn = document.getElementById("text-send-btn");
  const replyBox = document.getElementById("reply-box");
  const transcriptText = document.getElementById("transcript-text");
  const replyText = document.getElementById("reply-text");
  const refusalsList = document.getElementById("refusals-list");
  const tasksList = document.getElementById("tasks-list");
  const notesList = document.getElementById("notes-list");

  const lotus3d = (window.KaamLotus3D && typeof window.KaamLotus3D.create === "function")
    ? window.KaamLotus3D.create({ container: micBtn, canvas: lotusCanvas, fallbackSvg: lotusSvg })
    : null;

  let activeView = "pending";
  let micStream = null;
  let mediaRecorder = null;
  let audioChunks = [];
  let isRecording = false;
  let recordStartedAt = 0;
  let timerInterval = null;
  let hardStopTimer = null;
  let lastTranscript = "";

  // Live audio level meters (mic + TTS playback) for 3D lotus reactivity.
  let audioCtx = null;
  let meterRaf = null;
  let micSource = null;
  let micAnalyser = null;
  let ttsSource = null;
  let ttsAnalyser = null;

  // Reused ARYA interruption guard: generation counter + AbortController.
  let speakGeneration = 0;
  let speakAbortCtrl = null;
  let currentAudio = null;

  function ensureAudioContext() {
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return null;
    if (!audioCtx) {
      try { audioCtx = new Ctor(); } catch (_) { return null; }
    }
    if (audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }
    return audioCtx;
  }

  function stopAudioMeter() {
    if (meterRaf !== null) {
      cancelAnimationFrame(meterRaf);
      meterRaf = null;
    }
    if (micSource) {
      try { micSource.disconnect(); } catch (_) {}
      micSource = null;
    }
    micAnalyser = null;
    if (ttsSource) {
      try { ttsSource.disconnect(); } catch (_) {}
      ttsSource = null;
    }
    ttsAnalyser = null;
    if (lotus3d) lotus3d.setLevel(0);
  }

  function startAnalyserLoop(analyser) {
    if (!lotus3d || !analyser) return;
    if (meterRaf !== null) cancelAnimationFrame(meterRaf);
    const buf = new Uint8Array(analyser.fftSize);
    const tick = () => {
      if (!analyser || (analyser !== micAnalyser && analyser !== ttsAnalyser)) {
        meterRaf = null;
        return;
      }
      analyser.getByteTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) {
        const v = (buf[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / buf.length);
      // Scale conversational volume naturally into 0..1.
      lotus3d.setLevel(Math.min(1, rms * 3.8));
      meterRaf = requestAnimationFrame(tick);
    };
    meterRaf = requestAnimationFrame(tick);
  }

  function startMicMeter(stream) {
    stopAudioMeter();
    const ctx = ensureAudioContext();
    if (!ctx || !stream) return;
    try {
      micSource = ctx.createMediaStreamSource(stream);
      micAnalyser = ctx.createAnalyser();
      micAnalyser.fftSize = 256;
      micAnalyser.smoothingTimeConstant = 0.65;
      micSource.connect(micAnalyser);
      startAnalyserLoop(micAnalyser);
    } catch (_) {
      micSource = null;
      micAnalyser = null;
    }
  }

  function startTtsMeter(audioEl) {
    stopAudioMeter();
    const ctx = ensureAudioContext();
    if (!ctx || !audioEl) return;
    try {
      ttsSource = ctx.createMediaElementSource(audioEl);
      ttsAnalyser = ctx.createAnalyser();
      ttsAnalyser.fftSize = 256;
      ttsAnalyser.smoothingTimeConstant = 0.62;
      ttsSource.connect(ttsAnalyser);
      ttsAnalyser.connect(ctx.destination);
      startAnalyserLoop(ttsAnalyser);
    } catch (_) {
      ttsSource = null;
      ttsAnalyser = null;
    }
  }

  function makeEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function makeLink(label, href, className, external) {
    const a = makeEl("a", className, label);
    a.href = href;
    if (external) {
      a.target = "_blank";
      a.rel = "noopener noreferrer";
    }
    return a;
  }

  function makeIdempotencyKey() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }

  function setStatus(label, kind) {
    statusPill.textContent = label;
    statusPill.className = `pill pill-${kind}`;
  }

  function setLotusState(state) {
    micBtn.classList.remove("recording", "thinking", "speaking");
    if (state) micBtn.classList.add(state);
    if (lotus3d) {
      const mapped = state === "recording" ? "listening" : (state || "idle");
      lotus3d.setState(mapped);
    }
    window.dispatchEvent(new CustomEvent("kaam:state", { detail: { state, status: micStatus.textContent } }));
  }

  function stopSpeaking() {
    speakGeneration++;
    stopAudioMeter();
    if (speakAbortCtrl) {
      try { speakAbortCtrl.abort(); } catch (_) {}
      speakAbortCtrl = null;
    }
    if (currentAudio) {
      try {
        currentAudio.pause();
        currentAudio.src = "";
      } catch (_) {}
      currentAudio = null;
    }
    stopTtsBtn.classList.add("hidden");
    if (!isRecording) setLotusState("");
  }

  async function speakReply(replyId) {
    if (!replyId) return;
    stopSpeaking();
    const myGen = speakGeneration;
    speakAbortCtrl = new AbortController();
    stopTtsBtn.classList.remove("hidden");
    setLotusState("speaking");

    try {
      const res = await fetch("/api/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reply_id: replyId }),
        signal: speakAbortCtrl.signal,
      });
      if (myGen !== speakGeneration) return;
      if (!res.ok) {
        micStatus.textContent = "Voice reply unavailable — text reply shown below.";
        return;
      }
      const blob = await res.blob();
      if (myGen !== speakGeneration) return;
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      currentAudio = audio;
      startTtsMeter(audio);
      await new Promise((resolve) => {
        const cleanup = () => {
          stopAudioMeter();
          URL.revokeObjectURL(url);
          resolve();
        };
        audio.onended = cleanup;
        audio.onerror = cleanup;
        audio.play().catch(cleanup);
      });
    } catch (err) {
      if (err && err.name === "AbortError") return;
      micStatus.textContent = "Voice playback failed — text reply shown below.";
    } finally {
      if (myGen === speakGeneration) {
        currentAudio = null;
        speakAbortCtrl = null;
        stopTtsBtn.classList.add("hidden");
        if (!isRecording) setLotusState("");
      }
    }
  }

  stopTtsBtn.addEventListener("click", stopSpeaking);

  function showTurnOutcome(data) {
    replyBox.classList.remove("hidden");
    if (data.transcript) lastTranscript = data.transcript;
    if (lotus3d && data.transcript) lotus3d.setWords(data.transcript);
    transcriptText.textContent = data.transcript ? `Heard: "${data.transcript}"` : "";
    replyText.textContent = data.reply_text || "";

    refusalsList.replaceChildren();
    for (const item of data.refusals || []) {
      const text = item.snippet ? `${item.reason} ("${item.snippet}")` : item.reason;
      refusalsList.appendChild(makeEl("div", "refusal-item", text));
    }
  }

  function statusBadge(status) {
    const map = {
      draft: ["Draft", "muted"],
      needs_input: ["Needs input", "warn"],
      awaiting_approval: ["Approve?", "warn"],
      running: ["Running", "muted"],
      done: ["Verified", "ok"],
      failed: ["Failed", "err"],
      cancelled: ["Cancelled", "muted"],
    };
    const [label, kind] = map[status] || [status, "muted"];
    return makeEl("span", `pill pill-${kind}`, label);
  }

  function formatIstShort(iso) {
    if (!iso || !iso.includes("T")) return "";
    const [d, rest] = iso.split("T");
    return `${d} ${rest.slice(0, 5)} IST`;
  }

  function buildEditForm(task) {
    const p = task.payload || {};
    const form = makeEl("form", task.status === "needs_input" ? "edit-form" : "edit-form hidden");
    const titleInput = makeEl("input");
    titleInput.type = "text";
    titleInput.value = task.title || "";
    titleInput.placeholder = "Title";
    form.appendChild(titleInput);

    let dateInput = null;
    let timeInput = null;
    let endInput = null;
    let phoneInput = null;
    let emailInput = null;
    let subjectInput = null;
    let bodyInput = null;

    if (task.action_type === "reminder" || task.action_type === "calendar_event") {
      const grid = makeEl("div", "edit-grid");
      const rawDt = p.due_at_ist || p.start_at_ist || "";
      dateInput = makeEl("input");
      dateInput.type = "date";
      dateInput.value = rawDt.includes("T") ? rawDt.split("T")[0] : (p.date_ist || "");
      timeInput = makeEl("input");
      timeInput.type = "time";
      timeInput.value = rawDt.includes("T") ? rawDt.split("T")[1].slice(0, 5) : (p.time_ist || "");
      grid.appendChild(dateInput);
      grid.appendChild(timeInput);
      if (task.action_type === "calendar_event") {
        endInput = makeEl("input");
        endInput.type = "time";
        endInput.value = p.end_at_ist && !p.defaulted_duration
          ? p.end_at_ist.split("T")[1].slice(0, 5)
          : (p.end_time_ist || "");
        grid.appendChild(endInput);
      }
      form.appendChild(grid);
    }
    if (task.action_type === "whatsapp_draft") {
      phoneInput = makeEl("input");
      phoneInput.type = "text";
      phoneInput.placeholder = "Phone (optional)";
      phoneInput.value = p.recipient_phone || "";
      bodyInput = makeEl("textarea");
      bodyInput.placeholder = "WhatsApp message";
      bodyInput.value = p.message || "";
      form.appendChild(phoneInput);
      form.appendChild(bodyInput);
    }
    if (task.action_type === "email_draft") {
      emailInput = makeEl("input");
      emailInput.type = "text";
      emailInput.placeholder = "To email (optional)";
      emailInput.value = p.to_email || "";
      subjectInput = makeEl("input");
      subjectInput.type = "text";
      subjectInput.placeholder = "Subject";
      subjectInput.value = p.subject || "";
      bodyInput = makeEl("textarea");
      bodyInput.placeholder = "Email body";
      bodyInput.value = p.body || "";
      form.appendChild(emailInput);
      form.appendChild(subjectInput);
      form.appendChild(bodyInput);
    }
    if (task.action_type === "note") {
      bodyInput = makeEl("textarea");
      bodyInput.placeholder = "Note body";
      bodyInput.value = p.body || "";
      form.appendChild(bodyInput);
    }

    const saveBtn = makeEl("button", "btn btn-indigo", "Save & Re-validate");
    saveBtn.type = "submit";
    form.appendChild(saveBtn);

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const patch = { title: titleInput.value.trim() };
      if (dateInput && dateInput.value) patch.date_ist = dateInput.value;
      if (timeInput && timeInput.value) patch.time_ist = timeInput.value;
      if (endInput && endInput.value) patch.end_time_ist = endInput.value;
      if (phoneInput) patch.recipient_phone = phoneInput.value.trim() || null;
      if (emailInput) patch.to_email = emailInput.value.trim() || null;
      if (subjectInput) patch.subject = subjectInput.value.trim();
      if (bodyInput) {
        if (task.action_type === "whatsapp_draft") patch.message = bodyInput.value.trim();
        else patch.body = bodyInput.value.trim();
      }
      await patchTask(task, patch);
    });
    return form;
  }

  function renderTasks(tasks) {
    tasksList.replaceChildren();
    window.dispatchEvent(new CustomEvent("kaam:tasks", { detail: { tasks } }));
    if (!tasks.length) {
      tasksList.appendChild(makeEl("p", "muted small", `No ${activeView} items.`));
      return;
    }
    for (const task of tasks) {
      const card = makeEl("article", "card");
      const head = makeEl("div", "task-head");
      head.appendChild(makeEl("p", "task-title", task.title));
      head.appendChild(statusBadge(task.status));
      card.appendChild(head);

      const metaParts = [`${task.action_type.replace("_", " ")}`];
      const when = formatIstShort(task.due_at_ist || (task.payload && task.payload.start_at_ist));
      if (when) metaParts.push(when);
      else if (task.payload && task.payload.date_ist) metaParts.push(`${task.payload.date_ist} (time needed)`);
      if (task.payload && task.payload.defaulted_duration) metaParts.push("+60 min default");
      if (task.user_state === "completed") metaParts.push("Marked done by you");
      card.appendChild(makeEl("p", "task-meta", metaParts.join(" · ")));

      const p = task.payload || {};
      if (p.location) card.appendChild(makeEl("p", "task-meta", `Location: ${p.location}`));
      if (p.recipient_name) card.appendChild(makeEl("p", "task-meta", `To: ${p.recipient_name}`));
      if (p.to_email) card.appendChild(makeEl("p", "task-meta", `To: ${p.to_email}`));
      if (p.subject) card.appendChild(makeEl("p", "task-body", `Subject: ${p.subject}`));
      if (p.message) card.appendChild(makeEl("p", "task-body", p.message));
      if (p.body) card.appendChild(makeEl("p", "task-body", p.body));
      if (Array.isArray(p.checklist) && p.checklist.length) {
        const ul = makeEl("ul", "checklist");
        for (const item of p.checklist) ul.appendChild(makeEl("li", "", item));
        card.appendChild(ul);
      }

      if (task.clarification_prompt) card.appendChild(makeEl("p", "error-text", task.clarification_prompt));
      if (task.error_detail) card.appendChild(makeEl("p", "error-text", task.error_detail));

      const links = task.links || {};
      if (task.status === "done") {
        if (task.action_type === "reminder" || task.action_type === "calendar_event") {
          card.appendChild(makeEl("p", "honesty-note", "Calendar file ready, tap to add (not auto-set)."));
        } else if (task.action_type === "whatsapp_draft") {
          card.appendChild(makeEl("p", "honesty-note", "Draft link ready — tap to send in WhatsApp (not sent yet)."));
        } else if (task.action_type === "email_draft") {
          card.appendChild(makeEl("p", "honesty-note", "Email draft ready — tap to open (never sent automatically)."));
        }
      }

      const actions = makeEl("div", "actions");
      if (task.status === "awaiting_approval") {
        const approveBtn = makeEl("button", "btn btn-primary", "Approve");
        approveBtn.type = "button";
        approveBtn.addEventListener("click", () => approveTask(task));
        actions.appendChild(approveBtn);
      }
      if (task.status === "failed") {
        const retryBtn = makeEl("button", "btn btn-primary", "Retry");
        retryBtn.type = "button";
        retryBtn.addEventListener("click", () => retryTask(task));
        actions.appendChild(retryBtn);
      }

      // Verified artifact links
      if (links.ics_download_url) actions.appendChild(makeLink("Download .ics", links.ics_download_url, "btn btn-green", false));
      if (links.calendar_url && task.status === "done") actions.appendChild(makeLink("Google Calendar", links.calendar_url, "btn", true));
      if (links.wa_url) actions.appendChild(makeLink("Open WhatsApp Draft", links.wa_url, "btn btn-green", true));
      if (links.mailto_url) actions.appendChild(makeLink("Open Mail Draft", links.mailto_url, "btn btn-green", false));
      if (links.gmail_url) actions.appendChild(makeLink("Open in Gmail", links.gmail_url, "btn", true));

      // Follow-through: separate user_state ("I did it" / Undo)
      if (task.status === "done" && task.user_state === "pending") {
        const doneBtn = makeEl("button", "btn btn-indigo", "I did it");
        doneBtn.type = "button";
        doneBtn.addEventListener("click", () => toggleComplete(task, true));
        actions.appendChild(doneBtn);
      } else if (task.user_state === "completed") {
        const undoBtn = makeEl("button", "btn btn-ghost", "Undo");
        undoBtn.type = "button";
        undoBtn.addEventListener("click", () => toggleComplete(task, false));
        actions.appendChild(undoBtn);
      }

      let editForm = null;
      if (task.status === "awaiting_approval" || task.status === "needs_input" || task.status === "failed") {
        editForm = buildEditForm(task);
        const editBtn = makeEl("button", "btn btn-ghost", task.status === "needs_input" ? "Clarify" : "Edit");
        editBtn.type = "button";
        editBtn.addEventListener("click", () => editForm.classList.toggle("hidden"));
        actions.appendChild(editBtn);

        const cancelBtn = makeEl("button", "btn btn-danger", "Cancel");
        cancelBtn.type = "button";
        cancelBtn.addEventListener("click", () => cancelTask(task));
        actions.appendChild(cancelBtn);
      }

      if (actions.children.length) card.appendChild(actions);
      if (editForm) card.appendChild(editForm);
      tasksList.appendChild(card);
    }
  }

  function renderNotes(notes) {
    notesList.replaceChildren();
    if (!notes.length) {
      notesList.appendChild(makeEl("p", "muted small", "No verified notes saved yet."));
      return;
    }
    for (const note of notes) {
      const card = makeEl("article", "card");
      card.appendChild(makeEl("p", "task-title", note.title));
      if (note.body) card.appendChild(makeEl("p", "task-body", note.body));
      if (Array.isArray(note.checklist) && note.checklist.length) {
        const ul = makeEl("ul", "checklist");
        for (const item of note.checklist) ul.appendChild(makeEl("li", "", item));
        card.appendChild(ul);
      }
      notesList.appendChild(card);
    }
  }

  function renderNudges(nudges) {
    nudgeBanner.replaceChildren();
    if (!nudges.length) {
      nudgeBanner.classList.add("hidden");
      return;
    }
    nudgeBanner.classList.remove("hidden");
    for (const n of nudges) {
      const row = makeEl("div", "nudge-row");
      row.appendChild(makeEl("span", "", `${n.message} (${n.nudge_number}/${n.max_nudges})`));
      const ackBtn = makeEl("button", "btn btn-ghost", "Got it");
      ackBtn.type = "button";
      ackBtn.addEventListener("click", async () => {
        await fetch(`/api/nudges/${encodeURIComponent(n.task_id)}/ack`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ stage: n.stage }),
        });
        await refreshNudges();
      });
      row.appendChild(ackBtn);
      nudgeBanner.appendChild(row);
    }
  }

  async function refreshNudges() {
    if (document.hidden) return;
    try {
      const res = await fetch("/api/nudges");
      if (res.ok) renderNudges((await res.json()).nudges || []);
    } catch (_) {}
  }

  async function refreshAll() {
    const [tRes, nRes] = await Promise.all([
      fetch(`/api/tasks?view=${encodeURIComponent(activeView)}`),
      fetch("/api/notes"),
    ]);
    if (tRes.status === 401 || nRes.status === 401) {
      loginBox.classList.remove("hidden");
      workspace.classList.add("hidden");
      return;
    }
    if (tRes.ok) renderTasks((await tRes.json()).tasks || []);
    if (nRes.ok) renderNotes((await nRes.json()).notes || []);
    await refreshNudges();
  }

  async function patchTask(task, patch) {
    const res = await fetch(`/api/tasks/${encodeURIComponent(task.id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_version: task.version, patch }),
    });
    const data = await res.json();
    if (!res.ok) {
      micStatus.textContent = (data.error && data.error.message) || "Update failed.";
      return;
    }
    showTurnOutcome({ transcript: "", reply_text: data.reply_text, refusals: [] });
    await refreshAll();
  }

  async function approveTask(task) {
    const res = await fetch(`/api/tasks/${encodeURIComponent(task.id)}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_version: task.version, payload_hash: task.payload_hash }),
    });
    const data = await res.json();
    if (!res.ok) {
      micStatus.textContent = (data.error && data.error.message) || "Approval failed.";
      await refreshAll();
      return;
    }
    showTurnOutcome({ transcript: "", reply_text: data.reply_text, refusals: [] });
    await refreshAll();
    speakReply(data.reply_id);
  }

  async function retryTask(task) {
    const res = await fetch(`/api/tasks/${encodeURIComponent(task.id)}/retry`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_version: task.version, payload_hash: task.payload_hash }),
    });
    const data = await res.json();
    if (res.ok) {
      showTurnOutcome({ transcript: "", reply_text: data.reply_text, refusals: [] });
      await refreshAll();
      speakReply(data.reply_id);
    }
  }

  async function cancelTask(task) {
    const res = await fetch(`/api/tasks/${encodeURIComponent(task.id)}/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_version: task.version }),
    });
    const data = await res.json();
    if (res.ok) {
      showTurnOutcome({ transcript: "", reply_text: data.reply_text, refusals: [] });
      await refreshAll();
      speakReply(data.reply_id);
    }
  }

  async function toggleComplete(task, completed) {
    const endpoint = completed ? "complete" : "uncomplete";
    const res = await fetch(`/api/tasks/${encodeURIComponent(task.id)}/${endpoint}`, { method: "POST" });
    if (res.ok) await refreshAll();
  }

  async function submitText(text) {
    textSendBtn.disabled = true;
    lastTranscript = text;
    if (lotus3d) lotus3d.setWords(text);
    setLotusState("thinking");
    micStatus.textContent = "Planning…";
    try {
      const res = await fetch("/api/turns/text", {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": makeIdempotencyKey() },
        body: JSON.stringify({ text }),
      });
      const data = await res.json();
      if (!res.ok) {
        micStatus.textContent = (data.error && data.error.message) || "Request failed.";
        return;
      }
      textInput.value = "";
      micStatus.textContent = "Tap the lotus to speak (max 28s)";
      showTurnOutcome(data);
      await refreshAll();
      speakReply(data.reply_id);
    } finally {
      textSendBtn.disabled = false;
      if (!currentAudio && !isRecording) setLotusState("");
    }
  }

  async function uploadAudio(blob) {
    if (lotus3d) lotus3d.setWords(lastTranscript || "");
    setLotusState("thinking");
    micStatus.textContent = "Transcribing & planning…";
    const form = new FormData();
    form.append("audio", blob, "note.webm");
    try {
      const res = await fetch("/api/turns/voice", {
        method: "POST",
        headers: { "Idempotency-Key": makeIdempotencyKey() },
        body: form,
      });
      const data = await res.json();
      if (!res.ok) {
        micStatus.textContent = (data.error && data.error.message) || "Voice upload failed.";
        return;
      }
      micStatus.textContent = "Tap the lotus to speak (max 28s)";
      showTurnOutcome(data);
      await refreshAll();
      speakReply(data.reply_id);
    } catch (_) {
      micStatus.textContent = "Network error while uploading audio.";
    } finally {
      if (!currentAudio && !isRecording) setLotusState("");
    }
  }

  async function getMicStream() {
    if (micStream && micStream.active) return micStream;
    micStream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
    return micStream;
  }

  function updateTimerUI() {
    const elapsed = Math.min(MAX_RECORD_MS, Date.now() - recordStartedAt);
    const secs = Math.floor(elapsed / 1000);
    const left = Math.max(0, Math.ceil((MAX_RECORD_MS - elapsed) / 1000));
    timerLabel.textContent = `${String(secs).padStart(2, "0")} / 28s (${left}s left)`;
    timerBar.style.width = `${(elapsed / MAX_RECORD_MS) * 100}%`;
  }

  function stopRecording() {
    clearInterval(timerInterval);
    clearTimeout(hardStopTimer);
    timerInterval = null;
    hardStopTimer = null;
    isRecording = false;
    stopAudioMeter();
    setLotusState("");
    if (mediaRecorder && mediaRecorder.state !== "inactive") {
      try { mediaRecorder.stop(); } catch (_) {}
    }
  }

  async function startRecording() {
    stopSpeaking();
    let stream;
    try {
      stream = await getMicStream();
    } catch (_) {
      micStatus.textContent = "Microphone blocked — use the text box below.";
      textInput.focus();
      return;
    }

    audioChunks = [];
    const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
      ? "audio/webm;codecs=opus"
      : MediaRecorder.isTypeSupported("audio/webm")
        ? "audio/webm"
        : "";

    mediaRecorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
    mediaRecorder.ondataavailable = (e) => {
      if (e.data && e.data.size > 0) audioChunks.push(e.data);
    };
    mediaRecorder.onstop = () => {
      if (!audioChunks.length) return;
      const blob = new Blob(audioChunks, { type: mediaRecorder.mimeType || "audio/webm" });
      audioChunks = [];
      timerBar.style.width = "0%";
      timerLabel.textContent = "00 / 28s";
      uploadAudio(blob);
    };

    isRecording = true;
    recordStartedAt = Date.now();
    setLotusState("recording");
    startMicMeter(stream);
    micStatus.textContent = "Listening… tap the lotus to stop";
    mediaRecorder.start(100);
    updateTimerUI();
    timerInterval = setInterval(updateTimerUI, 150);
    hardStopTimer = setTimeout(stopRecording, MAX_RECORD_MS);
  }

  function toggleRecord() {
    if (isRecording) stopRecording();
    else startRecording();
  }

  micBtn.addEventListener("click", toggleRecord);

  // Expose minimal hook for optional M6 Document Picture-in-Picture companion.
  window.KaamUI = { toggleRecord, approveTask, refreshAll };

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      activeView = btn.dataset.view;
      document.querySelectorAll(".tab-btn").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", String(active));
      });
      await refreshAll();
    });
  });

  textForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = textInput.value.trim();
    if (text) submitText(text);
  });

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    loginError.textContent = "";
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ passcode: passcodeInput.value }),
    });
    if (!res.ok) {
      loginError.textContent = "Wrong passcode.";
      return;
    }
    passcodeInput.value = "";
    loginBox.classList.add("hidden");
    workspace.classList.remove("hidden");
    await refreshAll();
  });

  async function init() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/static/sw.js").catch(() => {});
    }
    try {
      const res = await fetch("/health");
      const h = await res.json();
      if (!h.sarvam_key_configured) setStatus("Missing key", "warn");
      else if (!h.ffmpeg_available) setStatus("Missing ffmpeg", "warn");
      else setStatus("Ready", "ok");

      if (h.passcode_required) {
        const probe = await fetch("/api/tasks");
        if (probe.status === 401) {
          loginBox.classList.remove("hidden");
          return;
        }
      }
      workspace.classList.remove("hidden");
      await refreshAll();
      setInterval(refreshNudges, 60000);
    } catch (_) {
      setStatus("Offline", "err");
    }
  }

  init();
})();
