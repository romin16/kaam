(() => {
  const MAX_RECORD_MS = 28000; // Margin under Saaras REST 30s limit.

  const statusPill = document.getElementById("status-pill");
  const loginBox = document.getElementById("login-box");
  const loginForm = document.getElementById("login-form");
  const passcodeInput = document.getElementById("passcode-input");
  const loginError = document.getElementById("login-error");
  const workspace = document.getElementById("workspace");
  const micBtn = document.getElementById("mic-btn");
  const stopTtsBtn = document.getElementById("stop-tts-btn");
  const timerLabel = document.getElementById("timer-label");
  const timerBar = document.getElementById("timer-bar");
  const micStatus = document.getElementById("mic-status");
  const textForm = document.getElementById("text-form");
  const textInput = document.getElementById("text-input");
  const textSendBtn = document.getElementById("text-send-btn");
  const replyBox = document.getElementById("reply-box");
  const latencyLabel = document.getElementById("latency-label");
  const transcriptText = document.getElementById("transcript-text");
  const replyText = document.getElementById("reply-text");
  const refusalsList = document.getElementById("refusals-list");
  const tasksList = document.getElementById("tasks-list");
  const notesList = document.getElementById("notes-list");

  let micStream = null;
  let mediaRecorder = null;
  let audioChunks = [];
  let isRecording = false;
  let recordStartedAt = 0;
  let timerInterval = null;
  let hardStopTimer = null;

  // Reused ARYA interruption guard: generation counter + AbortController.
  let speakGeneration = 0;
  let speakAbortCtrl = null;
  let currentAudio = null;

  function makeEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function makeIdempotencyKey() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }

  function setStatus(label, kind) {
    statusPill.textContent = label;
    statusPill.className = `pill pill-${kind}`;
  }

  function stopSpeaking() {
    speakGeneration++;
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
  }

  async function speakReply(replyId) {
    if (!replyId) return;
    stopSpeaking();
    const myGen = speakGeneration;
    speakAbortCtrl = new AbortController();
    stopTtsBtn.classList.remove("hidden");

    try {
      const res = await fetch("/api/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reply_id: replyId }),
        signal: speakAbortCtrl.signal,
      });
      if (myGen !== speakGeneration) return;
      if (!res.ok) {
        micStatus.textContent = "Voice reply unavailable right now — check text above.";
        return;
      }
      const blob = await res.blob();
      if (myGen !== speakGeneration) return;
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      currentAudio = audio;
      await new Promise((resolve) => {
        const cleanup = () => {
          URL.revokeObjectURL(url);
          resolve();
        };
        audio.onended = cleanup;
        audio.onerror = cleanup;
        audio.play().catch(cleanup);
      });
    } catch (err) {
      if (err && err.name === "AbortError") return;
      micStatus.textContent = "Voice playback failed — text reply is shown above.";
    } finally {
      if (myGen === speakGeneration) {
        currentAudio = null;
        speakAbortCtrl = null;
        stopTtsBtn.classList.add("hidden");
      }
    }
  }

  stopTtsBtn.addEventListener("click", stopSpeaking);

  function showTurnOutcome(data) {
    replyBox.classList.remove("hidden");
    transcriptText.textContent = data.transcript ? `Heard: "${data.transcript}"` : "";
    replyText.textContent = data.reply_text || "";
    const lat = data.latency_ms || {};
    const parts = [];
    if (lat.stt_ms) parts.push(`STT ${lat.stt_ms}ms`);
    if (lat.plan_ms) parts.push(`Plan ${lat.plan_ms}ms`);
    if (lat.total_ms) parts.push(`Total ${lat.total_ms}ms`);
    latencyLabel.textContent = parts.join(" · ");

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

  function renderTasks(tasks) {
    tasksList.replaceChildren();
    if (!tasks.length) {
      tasksList.appendChild(makeEl("p", "muted small", "No tasks yet."));
      return;
    }
    for (const task of tasks) {
      const card = makeEl("article", "card");
      const head = makeEl("div", "task-head");
      head.appendChild(makeEl("p", "task-title", task.title));
      head.appendChild(statusBadge(task.status));
      card.appendChild(head);

      card.appendChild(makeEl("p", "muted small", `Action: ${task.action_type} · v${task.version}`));

      const payload = task.payload || {};
      if (payload.body) card.appendChild(makeEl("p", "task-body", payload.body));
      if (Array.isArray(payload.checklist) && payload.checklist.length) {
        const ul = makeEl("ul", "checklist");
        for (const item of payload.checklist) ul.appendChild(makeEl("li", "", item));
        card.appendChild(ul);
      }
      if (task.clarification_prompt) {
        card.appendChild(makeEl("p", "error-text", task.clarification_prompt));
      }
      if (task.error_detail) {
        card.appendChild(makeEl("p", "error-text", task.error_detail));
      }

      if (task.status === "awaiting_approval" || task.status === "needs_input" || task.status === "failed") {
        const actions = makeEl("div", "actions");
        if (task.status === "awaiting_approval") {
          const approveBtn = makeEl("button", "btn btn-primary", "Approve & Save");
          approveBtn.type = "button";
          approveBtn.addEventListener("click", () => approveTask(task));
          actions.appendChild(approveBtn);
        }
        const cancelBtn = makeEl("button", "btn btn-danger", "Cancel");
        cancelBtn.type = "button";
        cancelBtn.addEventListener("click", () => cancelTask(task));
        actions.appendChild(cancelBtn);
        card.appendChild(actions);
      }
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

  async function refreshAll() {
    const [tRes, nRes] = await Promise.all([fetch("/api/tasks"), fetch("/api/notes")]);
    if (tRes.status === 401 || nRes.status === 401) {
      loginBox.classList.remove("hidden");
      workspace.classList.add("hidden");
      return;
    }
    if (tRes.ok) renderTasks((await tRes.json()).tasks || []);
    if (nRes.ok) renderNotes((await nRes.json()).notes || []);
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
    showTurnOutcome({ transcript: "", reply_text: data.reply_text, refusals: [], latency_ms: {} });
    await refreshAll();
    speakReply(data.reply_id);
  }

  async function cancelTask(task) {
    const res = await fetch(`/api/tasks/${encodeURIComponent(task.id)}/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_version: task.version }),
    });
    const data = await res.json();
    if (res.ok) {
      showTurnOutcome({ transcript: "", reply_text: data.reply_text, refusals: [], latency_ms: {} });
      await refreshAll();
      speakReply(data.reply_id);
    }
  }

  async function submitText(text) {
    textSendBtn.disabled = true;
    micStatus.textContent = "Planning…";
    try {
      const res = await fetch("/api/turns/text", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": makeIdempotencyKey(),
        },
        body: JSON.stringify({ text }),
      });
      const data = await res.json();
      if (!res.ok) {
        micStatus.textContent = (data.error && data.error.message) || "Request failed.";
        return;
      }
      textInput.value = "";
      micStatus.textContent = "Done. Review below.";
      showTurnOutcome(data);
      await refreshAll();
      speakReply(data.reply_id);
    } finally {
      textSendBtn.disabled = false;
    }
  }

  async function uploadAudio(blob) {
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
      micStatus.textContent = "Done. Review below.";
      showTurnOutcome(data);
      await refreshAll();
      speakReply(data.reply_id);
    } catch (_) {
      micStatus.textContent = "Network error while uploading audio.";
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
    micBtn.classList.remove("recording");
    micBtn.textContent = "Record (max 28s)";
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
      micStatus.textContent = "Microphone blocked or unavailable — use the text box below.";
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
    micBtn.classList.add("recording");
    micBtn.textContent = "Stop Recording";
    micStatus.textContent = "Listening…";
    mediaRecorder.start(100);
    updateTimerUI();
    timerInterval = setInterval(updateTimerUI, 150);
    hardStopTimer = setTimeout(stopRecording, MAX_RECORD_MS);
  }

  micBtn.addEventListener("click", () => {
    if (isRecording) stopRecording();
    else startRecording();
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
    try {
      const res = await fetch("/health");
      const h = await res.json();
      if (!h.sarvam_key_configured) setStatus("Missing SARVAM_API_KEY", "warn");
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
    } catch (_) {
      setStatus("Offline", "err");
    }
  }

  init();
})();
