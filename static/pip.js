(() => {
  const pipBtn = document.getElementById("pip-btn");
  if (!pipBtn || !("documentPictureInPicture" in window)) {
    // Graceful fallback: keep button hidden when Document PiP is unsupported.
    return;
  }

  pipBtn.classList.remove("hidden");

  let pipWin = null;
  let latestPendingTask = null;
  let pipOrb = null;
  let pipStatus = null;
  let pipApproveBtn = null;
  let pipTaskLabel = null;

  function makePipEl(doc, tag, className, text) {
    const el = doc.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function syncState(state, statusText) {
    if (!pipWin || !pipOrb || !pipStatus) return;
    pipOrb.classList.remove("recording", "thinking", "speaking");
    if (state) pipOrb.classList.add(state);
    if (statusText) pipStatus.textContent = statusText;
  }

  function syncTasks(tasks) {
    latestPendingTask = (tasks || []).find((t) => t.status === "awaiting_approval") || null;
    if (!pipWin || !pipApproveBtn || !pipTaskLabel) return;
    if (latestPendingTask) {
      pipTaskLabel.textContent = latestPendingTask.title;
      pipApproveBtn.classList.remove("hidden");
    } else {
      pipTaskLabel.textContent = "No task waiting for approval";
      pipApproveBtn.classList.add("hidden");
    }
  }

  window.addEventListener("kaam:state", (e) => {
    const d = e.detail || {};
    syncState(d.state || "", d.status || "");
  });

  window.addEventListener("kaam:tasks", (e) => {
    const d = e.detail || {};
    syncTasks(d.tasks || []);
  });

  async function openCompanion() {
    if (pipWin) {
      pipWin.focus();
      return;
    }
    try {
      pipWin = await window.documentPictureInPicture.requestWindow({ width: 280, height: 270 });
    } catch (_) {
      return;
    }

    const doc = pipWin.document;
    doc.body.className = "pip-mode";
    const link = doc.createElement("link");
    link.rel = "stylesheet";
    link.href = `${window.location.origin}/static/styles.css`;
    doc.head.appendChild(link);

    const shell = makePipEl(doc, "main", "shell");
    const card = makePipEl(doc, "section", "card lotus-stage");

    pipOrb = makePipEl(doc, "button", "lotus-btn lotus-no-webgl");
    pipOrb.type = "button";
    pipOrb.setAttribute("aria-label", "Tap to talk");
    const svg = document.querySelector(".lotus-svg");
    if (svg) pipOrb.appendChild(doc.importNode(svg, true));
    // Trigger mic capture through the opener window context (avoids PiP document permission quirks).
    pipOrb.addEventListener("click", () => {
      if (window.KaamUI && typeof window.KaamUI.toggleRecord === "function") {
        window.KaamUI.toggleRecord();
      }
    });

    pipStatus = makePipEl(doc, "p", "mic-status", "Tap lotus to talk");
    pipTaskLabel = makePipEl(doc, "p", "task-meta", "No task waiting for approval");
    pipApproveBtn = makePipEl(doc, "button", "btn btn-primary hidden", "Approve");
    pipApproveBtn.type = "button";
    pipApproveBtn.addEventListener("click", async () => {
      if (latestPendingTask && window.KaamUI && typeof window.KaamUI.approveTask === "function") {
        await window.KaamUI.approveTask(latestPendingTask);
      }
    });

    card.appendChild(pipOrb);
    card.appendChild(pipStatus);
    card.appendChild(pipTaskLabel);
    card.appendChild(pipApproveBtn);
    shell.appendChild(card);
    doc.body.appendChild(shell);

    pipWin.addEventListener("pagehide", () => {
      pipWin = null;
      pipOrb = null;
      pipStatus = null;
      pipApproveBtn = null;
      pipTaskLabel = null;
    });

    if (latestPendingTask) syncTasks([latestPendingTask]);
  }

  pipBtn.addEventListener("click", openCompanion);
})();
