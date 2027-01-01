/* Desktop local video importer. Uses the same authenticated API as Explorer. */
(() => {
  const launcher = document.getElementById("autoImportBtn");
  if (!launcher) return;
  let monitor = null;
  let opening = false;

  function stopMonitor() {
    if (monitor !== null) clearInterval(monitor);
    monitor = null;
  }

  launcher.addEventListener("click", async () => {
    if (opening) return;
    if (!ready() || !$('lockOverlay').hidden) {
      toast("Unlock Explorer and choose a vault first.", "error");
      return;
    }
    opening = true;
    try {
      const initial = await api("/api/auto-import/status");
      if (!ready() || !$('lockOverlay').hidden) return;
      stopMonitor();
      showImporter(initial);
    } catch (error) {
      toast(error.message || "Auto Downloader is unavailable.", "error");
    } finally {
      opening = false;
    }
  });

  function destinationFolderInput(label, current) {
    const folders = (S.nav && Array.isArray(S.nav.folders) ? S.nav.folders : [])
      .map(item => String(item.folder || "").trim()).filter(Boolean);
    const picker = h("select", { class: "select", "aria-label": "Choose an existing destination folder" },
      h("option", { value: "", text: "Choose an existing folder…" }),
      ...folders.map(folder => h("option", { value: folder, text: folder })));
    const input = inputEl({ type: "text", value: current || "", maxlength: 180,
      placeholder: "New or existing folder path", spellcheck: "false",
      "aria-label": "Destination folder path" });
    function syncPicker() {
      const path = input.value.trim();
      picker.value = folders.includes(path) ? path : "";
    }
    syncPicker();
    input.addEventListener("input", syncPicker);
    picker.addEventListener("change", () => {
      if (picker.value) {
        input.value = picker.value;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
    });
    const node = h("div", { class: "auto-import-destination" },
      field(`${label} (existing folders)`, picker),
      field(`${label} (new or exact path)`, input));
    return { input, picker, node };
  }

  function showImporter(initial) {
    const intendedVault = String(initial.vault);
    const intendedOwner = String(initial.owner);
    const maxBatch = initial.max_batch || 50;
    const local = inputEl({ type: "text", value: initial.default_folder, maxlength: 1024, spellcheck: "false" });
    const hours = h("select", { class: "select", "aria-label": "Scan period" },
      h("option", { value: "24", text: "Last 24 hours" }),
      h("option", { value: "48", text: "Last 48 hours" }),
      h("option", { value: "168", text: "Last 7 days" }));
    const destination = destinationFolderInput("Destination folder", S.folder || "Videos/Imports");
    const notice = h("p", { class: "modal-note", text: "Open a website in Explorer’s separate browser window. You control navigation and any downloads. Completed approved downloads appear here automatically. Local folder scanning remains available; originals stay unless you explicitly choose permanent deletion after verified upload." });
    const downloadStatus = h("p", { class: "auto-import-meta", role: "status" });
    const results = h("div", { class: "auto-import-list", "aria-label": "Scan results" });
    const queue = h("div", { class: "auto-import-list", "aria-label": "Import queue" });
    const summary = h("span", { class: "auto-import-meta", role: "status", text: "Choose an inbox folder and scan." });
    const message = h("div", { class: "auto-import-message", role: "status" });
    const authorized = h("input", { type: "checkbox", "aria-label": "I have permission to store these files" });
    const deleteAfter = h("input", { type: "checkbox", "aria-label": "Permanently delete Downloads copies after verified upload" });
    const deleteAfterLabel = h("label", { class: "auto-import-confirm", style: "display:none" }, deleteAfter, " Permanently delete Downloads copies after verified Telegram upload.");
    const alreadyResults = h("div", { class: "auto-import-list", "aria-label": "Already uploaded local copies" });
    const uploadedSelected = new Set();
    const selected = new Set();
    let candidates = [];
    let uploadedCandidates = [];
    let scanId = "";
    let renderedSignature = "";
    let busy = false;
    let batchRunning = Boolean(initial.running);
    let scopeChanged = false;
    let browserAutoStarted = false;
    let requestInFlight = false;
    const rowChecks = new Map();
    const browserBtn = btn("Open website browser", "btn primary", openBrowser);
    const browserStatus = h("span", { class: "auto-import-browser-status", role: "status",
      text: initial.browser_monitor_error
        ? initial.browser_monitor_error
        : (initial.monitor_active ? `Monitor ready · ${initial.browser_folder}` : "Monitor not started") });
    const scanBtn = btn("Scan folder", "btn", scan);
    const selectAll = btn("Select up to 50", "btn", () => {
      selected.clear();
      for (const item of candidates.slice(0, maxBatch)) selected.add(item.id);
      for (const [id, control] of rowChecks) control.checked = selected.has(id);
      updateControls();
    });
    const clear = btn("Clear selection", "btn", () => {
      selected.clear();
      for (const control of rowChecks.values()) control.checked = false;
      updateControls();
    });
    const startBtn = btn("Upload selected", "btn primary", start);
    const resumeBtn = btn("Resume available", "btn", () => queueAction("resume"));
    const cancelBtn = btn("Cancel remaining", "btn", () => queueAction("cancel-pending"));
    const deleteUploadedBtn = btn("Delete local copies", "btn", deleteUploaded);
    const destinationScope = h("span", { class: "auto-import-meta", role: "status" });
    const storageDetails = h("div", { class: "auto-import-storage-details", hidden: true });
    const storageBtn = btn("Review space", "btn", async () => {
      storageBtn.disabled = true;
      try {
        const data = await api("/api/auto-import/storage");
        const categories = data.categories || {};
        storageDetails.hidden = false;
        storageDetails.replaceChildren(
          h("strong", { text: `On this PC · ${fmtSize(data.free || 0)} free` }),
          h("span", { text: `Inbox ${fmtSize(categories.inbox || 0)} · staging ${fmtSize(categories.staging || 0)} · working ${fmtSize(categories.working || 0)}` }),
          h("span", { text: `Partial ${fmtSize(categories.partial || 0)} · stream ${fmtSize(categories.stream_cache || 0)} · playback ${fmtSize(categories.playback_cache || 0)}` }),
          h("span", { text: `Protected pending ${fmtSize(categories.protected_pending || 0)}` })
        );
      } catch (error) { setMessage(error.message, true); }
      finally { storageBtn.disabled = false; }
    });
    const browserSection = h("section", { class: "auto-import-tab-panel", "data-auto-tab": "browser" },
      h("div", { class: "auto-import-card-title" }, h("strong", { text: "Browser · Automatic" }),
        browserStatus),
      h("p", { class: "modal-note", text: "Completed approved browser downloads are uploaded automatically to the selected vault and folder. The browser is scoped to this unlocked vault." }),
      h("div", { class: "auto-import-actions" }, browserBtn));
    const windowsSection = h("section", { class: "auto-import-tab-panel", "data-auto-tab": "windows", hidden: true },
      h("div", { class: "auto-import-card-title" }, h("strong", { text: "Windows Downloads · Choose files" }),
        h("span", { class: "auto-import-meta", text: "Explicit scan and deletion consent" })),
      field("Local inbox folder (paste the full path)", local),
      h("div", { class: "auto-import-actions" }, hours, scanBtn),
      h("div", { class: "auto-import-actions" }, selectAll, clear, summary),
      deleteAfterLabel, results,
      h("h3", { text: "Already uploaded" }), alreadyResults,
      h("div", { class: "auto-import-actions" }, deleteUploadedBtn),
      h("label", { class: "auto-import-confirm" }, authorized, " I have permission to store the selected files in this vault."),
      h("div", { class: "auto-import-actions" }, startBtn, message),
      h("div", { class: "auto-import-queue-head" }, h("strong", { text: "Import queue" }), resumeBtn, cancelBtn),
      queue);
    const tabButtons = h("div", { class: "auto-import-tabs", role: "tablist" },
      btn("Browser · Automatic", "btn active", () => selectTab("browser")),
      btn("Windows Downloads · Choose files", "btn", () => selectTab("windows")));
    const refreshDestinationScope = () => {
      const folder = destination.input.value.trim() || "(choose or enter a folder)";
      destinationScope.textContent = `Destination: ${initial.vault_title} / ${folder}`;
    };
    destination.input.addEventListener("input", refreshDestinationScope);
    let activeTab = "browser";
    function selectTab(tab) {
      activeTab = tab;
      browserSection.hidden = tab !== "browser";
      windowsSection.hidden = tab !== "windows";
      tabButtons.querySelectorAll("button").forEach(button => button.classList.toggle("active", button.textContent.toLowerCase().startsWith(tab)));
      updateControls();
    }
    const panel = h("div", { class: "auto-import-panel" },
      notice, downloadStatus, tabButtons,
      h("div", { class: "auto-import-scope" }, h("strong", { text: initial.vault_title }), destinationScope),
      destination.node,
      browserSection, windowsSection,
      h("div", { class: "auto-import-storage" }, storageBtn, storageDetails),
      h("p", { class: "modal-note", text: "Uploads run in the background while Explorer stays open. Use Transfers to cancel an active upload. Jobs requiring review are not retried automatically." })
    );

    function setMessage(value, error = false) {
      message.textContent = value || "";
      message.classList.toggle("error", error);
    }

    function updateControls() {
      const count = selected.size;
      const bytes = candidates.filter(item => selected.has(item.id)).reduce((sum, item) => sum + item.size, 0);
      if (scanId) summary.textContent = `${count} selected · ${fmtSize(bytes)}`;
       browserBtn.disabled = busy || scopeChanged || activeTab !== "browser";
      scanBtn.disabled = busy || scopeChanged;
      selectAll.disabled = busy || !candidates.length || scopeChanged;
      clear.disabled = busy || !count;
      startBtn.disabled = busy || batchRunning || scopeChanged || !scanId || !count || !authorized.checked || !destination.input.value.trim();
      for (const control of rowChecks.values()) control.disabled = busy || scopeChanged;
      authorized.disabled = busy || scopeChanged;
      deleteAfter.disabled = busy || scopeChanged || deleteAfterLabel.style.display === "none";
      deleteUploadedBtn.disabled = busy || scopeChanged || !uploadedSelected.size || !scanId;
      destination.input.disabled = busy || scopeChanged || browserAutoStarted;
      destination.picker.disabled = busy || scopeChanged || browserAutoStarted;
    }

    function renderResults(items, thumbnails) {
      const previous = new Map(candidates.map(item => [item.id, item]));
      const signature = JSON.stringify(items.map(item => [item.id, item.size, item.mtime_ns, item.state]));
      if (signature === renderedSignature) return;
      renderedSignature = signature;
      rowChecks.clear();
      results.replaceChildren();
      if (!items.length) {
        results.append(h("p", { class: "auto-import-empty", text: "No recent supported videos found. Wait for downloads to finish or change the scan period." }));
      }
      for (const item of items) {
        const checkbox = h("input", { type: "checkbox", "aria-label": `Select ${item.name}` });
        rowChecks.set(item.id, checkbox);
        checkbox.addEventListener("change", () => {
          if (checkbox.checked && selected.size >= maxBatch) {
            checkbox.checked = false;
            setMessage(`Select at most ${maxBatch} files per batch.`, true);
          } else if (checkbox.checked) selected.add(item.id);
          else selected.delete(item.id);
          updateControls();
        });
        const dot = item.name.lastIndexOf('.');
        item.title = previous.get(item.id)?.title ?? (dot > 0 ? item.name.slice(0, dot) : item.name);
        const filename = inputEl({ type: "text", value: item.title, maxlength: 140, "aria-label": `New name for ${item.name}` });
        filename.addEventListener("input", () => { item.title = filename.value; });
        const preview = h("div", { class: "auto-import-thumb", "aria-hidden": "true" }, iconNode("play"));
        if (thumbnails) {
          const photo = h("img", { alt: "", loading: "lazy", decoding: "async", src: `/api/auto-import/thumbnail?scan_id=${encodeURIComponent(scanId)}&item_id=${encodeURIComponent(item.id)}` });
          photo.addEventListener("error", () => { photo.remove(); });
          preview.append(photo);
        }
        checkbox.checked = selected.has(item.id);
        results.append(h("div", { class: "auto-import-row" }, checkbox, preview,
          h("div", { class: "auto-import-file" },
            h("span", { class: "auto-import-name", title: item.name, text: item.name }),
            h("span", { class: "auto-import-meta", text: `${fmtSize(item.size)} · modified ${new Date(item.modified_at * 1000).toLocaleString()}` }),
            filename)));
      }
      updateControls();
    }

    function renderUploaded(items) {
      uploadedCandidates = items || [];
      alreadyResults.replaceChildren();
      if (!uploadedCandidates.length) {
        alreadyResults.append(h("p", { class: "auto-import-empty", text: "No already uploaded local copies found." }));
        updateControls();
        return;
      }
      for (const item of uploadedCandidates) {
        const checkbox = h("input", { type: "checkbox", "aria-label": `Delete local copy of ${item.name}` });
        checkbox.checked = uploadedSelected.has(item.id);
        checkbox.addEventListener("change", () => {
          if (checkbox.checked) uploadedSelected.add(item.id); else uploadedSelected.delete(item.id);
          updateControls();
        });
        alreadyResults.append(h("div", { class: "auto-import-row" }, checkbox,
          h("div", { class: "auto-import-file" },
            h("span", { class: "auto-import-name", text: item.name }),
            h("span", { class: "auto-import-meta", text: `${fmtSize(item.size)} · verified upload` }))));
      }
      updateControls();
    }

    async function deleteUploaded() {
      if (deleteUploadedBtn.disabled) return;
      busy = true; updateControls();
      try {
        const data = await api("/api/auto-import/delete-uploaded", { method: "POST", body: {
          scan_id: scanId, vault: intendedVault, owner: intendedOwner,
          items: uploadedCandidates.filter(item => uploadedSelected.has(item.id)).map(item => ({ id: item.id }))
        }});
        setMessage(`${data.deleted || 0} local copy(s) deleted.` + ((data.skipped || []).length ? ` ${data.skipped.join(" ")}` : ""), Boolean((data.skipped || []).length));
        uploadedSelected.clear(); scanId = ""; uploadedCandidates = []; alreadyResults.replaceChildren();
        renderResults([], false); updateControls();
      } catch (error) { setMessage(error.message, true); }
      finally { busy = false; updateControls(); }
    }

    async function openBrowser() {
      if (busy || scopeChanged) return;
      busy = true;
      updateControls();
      try {
        const result = await api("/api/auto-import/browser", { method: "POST", body: { owner: intendedOwner, vault: intendedVault, folder: destination.input.value.trim() } });
        browserAutoStarted = true;
        setMessage(result.already_open ? "Website browser is already open. Completed downloads upload automatically to the selected destination." : "Website browser is opening. Completed downloads upload automatically to the selected destination.");
      } catch (error) { setMessage(error.message, true); }
      finally { busy = false; updateControls(); }
    }

    async function scan() {
      if (busy || scopeChanged) return;
      busy = true;
      scanId = "";
      selected.clear(); uploadedSelected.clear(); uploadedCandidates = []; alreadyResults.replaceChildren();
      deleteAfter.checked = false;
      deleteAfterLabel.style.display = "none";
      candidates = [];
      authorized.checked = false;
      rowChecks.clear();
      results.replaceChildren(h("p", { class: "auto-import-empty", text: "Scanning local folder…" }));
      updateControls();
      setMessage("");
      summary.textContent = "Scanning…";
      try {
        const data = await api("/api/auto-import/scan", { method: "POST", body: { folder: local.value.trim(), hours: Number(hours.value) } });
        scanId = data.scan_id;
        candidates = data.items || [];
         renderUploaded(data.uploaded_items || []);
        deleteAfter.checked = false;
        deleteAfterLabel.style.display = data.delete_eligible ? "block" : "none";
        renderedSignature = "";
        renderResults(candidates, Boolean(data.thumbnail_available));
        setMessage((data.limited ? "Showing newest 500 matches. Narrow the scan if needed." : `${candidates.length} recent videos found.`) + (!data.thumbnail_available && candidates.length ? " Local previews require Explorer’s optional FFmpeg helper." : ""));
      } catch (error) {
        results.replaceChildren();
        summary.textContent = "Scan failed";
        setMessage(error.message, true);
      } finally {
        busy = false;
        updateControls();
      }
    }

    async function start() {
      if (startBtn.disabled) return;
      busy = true;
      updateControls();
      try {
        const data = await api("/api/auto-import/start", { method: "POST", body: {
          scan_id: scanId, vault: intendedVault, owner: intendedOwner, folder: destination.input.value.trim(),
          authorized: authorized.checked,
          delete_after_upload: deleteAfter.checked === true,
          items: candidates.filter(item => selected.has(item.id)).map(item => ({ id: item.id, title: item.title.trim() }))
        }});
        batchRunning = true;
        scanId = "";
        selected.clear();
        authorized.checked = false;
        deleteAfter.checked = false;
        deleteAfterLabel.style.display = "none";
        candidates = [];
        rowChecks.clear();
        results.replaceChildren();
        summary.textContent = `${data.queued} queued`;
        setMessage("Queued. You can close this window while uploads run.");
        startTransferPolling();
        await refresh();
      } catch (error) {
        setMessage(error.message, true);
      } finally {
        busy = false;
        updateControls();
      }
    }

    async function queueAction(action) {
      if (scopeChanged) return;
      try {
        await api(`/api/auto-import/${action}`, { method: "POST", body: { vault: intendedVault, owner: intendedOwner } });
        if (action === "resume") startTransferPolling();
        await refresh();
      } catch (error) { setMessage(error.message, true); }
    }

    function renderQueue(data) {
      batchRunning = Boolean(data.running);
      const jobs = data.jobs || [];
      queue.replaceChildren();
      if (!jobs.length) queue.append(h("p", { class: "auto-import-empty", text: "No imports yet." }));
      for (const job of jobs) {
        const progress = job.state === "uploading" ? ` · ${Math.min(100, Math.round((job.sent || 0) * 100 / Math.max(1, job.size)))}%` : "";
        queue.append(h("div", { class: "auto-import-row" },
          h("div", { class: "auto-import-file" },
            h("span", { class: "auto-import-name", text: job.name }),
            h("span", { class: "auto-import-meta", text: `${job.folder} · ${fmtSize(job.size)}` }),
            job.error ? h("span", { class: "auto-import-job-error", text: job.error }) : null),
          h("span", { class: "auto-import-state", text: job.state.replaceAll('_', ' ') + progress })));
      }
      resumeBtn.disabled = scopeChanged || batchRunning
        || !jobs.some(job => ["paused", "low_disk"].includes(job.state));
      cancelBtn.disabled = scopeChanged
        || !jobs.some(job => ["queued", "paused", "low_disk"].includes(job.state));
      updateControls();
    }

    async function refresh() {
      if (requestInFlight) return;
      if (!ready() || !$('lockOverlay').hidden) { stopMonitor(); return; }
      requestInFlight = true;
      try {
        const data = await api("/api/auto-import/status");
        if (String(data.vault) !== intendedVault || String(data.owner) !== intendedOwner) {
          scopeChanged = true;
          setMessage("Vault changed. Close and reopen Auto Downloader.", true);
          updateControls();
          resumeBtn.disabled = cancelBtn.disabled = true;
          stopMonitor();
          return;
        }
        const activeDownloads = (data.inbox_activity || []).filter(item => item.state !== "ready");
        browserStatus.textContent = data.browser_monitor_error
          ? `Monitor issue · ${data.browser_monitor_error}`
          : (data.browser_folder || destination.input.value.trim()
            ? `Monitor ready · ${data.browser_folder || destination.input.value.trim()}`
            : "Monitor not started");
        downloadStatus.textContent = activeDownloads.map(item => {
          const total = Number(item.total || 0);
          const received = Number(item.received || 0);
          const pct = total ? ` ${Math.min(100, Math.round(received * 100 / total))}%` : "";
          return `${item.name || "Download"}: ${String(item.state || "").replaceAll("_", " ")}${pct}`;
        }).join(" · ");
        renderQueue(data);
        if (data.running) startTransferPolling();
        else if (!panel.isConnected) { await pollTransfers(); stopMonitor(); }
      } catch (error) {
        if (error.status === 423 || error.status === 409) stopMonitor();
        else if (panel.isConnected) setMessage(error.message, true);
      } finally { requestInFlight = false; }
    }

    authorized.addEventListener("change", updateControls);
    deleteAfter.addEventListener("change", updateControls);
    local.addEventListener("input", () => { deleteAfter.checked = false; deleteAfterLabel.style.display = "none"; uploadedSelected.clear(); uploadedCandidates = []; alreadyResults.replaceChildren(); updateControls(); });
    destination.input.addEventListener("input", updateControls);
    openModal({ title: "Auto Downloader", subtitle: "Website browser and local video import", wide: true, content: panel,
      actions: [{ label: "Close", onClick: closeModal }] });
    refreshDestinationScope();
    renderResults(candidates, false);
    renderQueue(initial);
    monitor = setInterval(refresh, 1800);
  }
})();
