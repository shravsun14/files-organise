// AI File Organizer - Frontend Application Logic (100% Offline Compatible)

document.addEventListener("DOMContentLoaded", () => {
  // State
  let items = [];
  let currentIndex = -1;
  let macroStructure = {};
  let currentItemAnalysis = null;

  // DOM Elements - Header & Status
  const ollamaDot = document.getElementById("ollama-dot");
  const ollamaText = document.getElementById("ollama-text");
  const btnOpenMacro = document.getElementById("btn-open-macro");
  const btnTriggerRollback = document.getElementById("btn-trigger-rollback");
  const btnTriggerExecute = document.getElementById("btn-trigger-execute");

  // DOM Elements - Scan Bar
  const inputSourcePath = document.getElementById("input-source-path");
  const inputTargetPath = document.getElementById("input-target-path");
  const btnStartScan = document.getElementById("btn-start-scan");

  // DOM Elements - Virtual Tree
  const virtualTreeContainer = document.getElementById("virtual-tree-container");
  const virtualTreeCount = document.getElementById("virtual-tree-count");

  // DOM Elements - Inspector
  const queuePosition = document.getElementById("queue-position");
  const btnPrevItem = document.getElementById("btn-prev-item");
  const btnNextItem = document.getElementById("btn-next-item");
  const itemTypeBadge = document.getElementById("item-type-badge");
  const inspectorFilename = document.getElementById("inspector-filename");
  const inspectorPath = document.getElementById("inspector-path");
  const inspectorSize = document.getElementById("inspector-size");
  const inspectorMtime = document.getElementById("inspector-mtime");
  const inspectorClassification = document.getElementById("inspector-classification");
  const btnQuicklook = document.getElementById("btn-quicklook");
  const inspectorContentPreview = document.getElementById("inspector-content-preview");
  const inlinePreviewContainer = document.getElementById("inline-preview-container");
  const duplicateBadge = document.getElementById("duplicate-badge");

  // DOM Elements - Editor
  const btnReanalyze = document.getElementById("btn-reanalyze");
  const editorReasoning = document.getElementById("editor-reasoning");
  const editorNameInput = document.getElementById("editor-name-input");
  const editorFolderInput = document.getElementById("editor-folder-input");
  const folderDatalist = document.getElementById("folder-datalist");
  const btnKeepOriginal = document.getElementById("btn-keep-original");
  const btnApproveNext = document.getElementById("btn-approve-next");
  const btnSkipItem = document.getElementById("btn-skip-item");
  const itemStagedStatus = document.getElementById("item-staged-status");

  // DOM Elements - Macro Modal
  const modalMacro = document.getElementById("modal-macro");
  const btnCloseMacro = document.getElementById("btn-close-macro");
  const btnAiSuggestMacro = document.getElementById("btn-ai-suggest-macro");
  const inputNewCategory = document.getElementById("input-new-category");
  const btnAddCategory = document.getElementById("btn-add-category");
  const macroCategoriesList = document.getElementById("macro-categories-list");
  const btnSaveMacro = document.getElementById("btn-save-macro");

  // DOM Elements - Execute Modal
  const modalExecute = document.getElementById("modal-execute");
  const btnCloseExecute = document.getElementById("btn-close-execute");
  const btnCancelExecute = document.getElementById("btn-cancel-execute");
  const btnConfirmExecute = document.getElementById("btn-confirm-execute");
  const executeSummary = document.getElementById("execute-summary");

  // ================= 1. Initialization =================
  async function init() {
    await checkOllamaStatus();
    await loadStructure();
    await loadExistingState();
    await refreshVirtualTree();

    // Event Listeners
    btnStartScan.addEventListener("click", handleStartScan);
    btnOpenMacro.addEventListener("click", () => showMacroModal(true));
    btnCloseMacro.addEventListener("click", () => showMacroModal(false));
    btnAiSuggestMacro.addEventListener("click", handleAiSuggestMacro);
    btnAddCategory.addEventListener("click", handleAddCategory);
    btnSaveMacro.addEventListener("click", handleSaveMacro);

    btnPrevItem.addEventListener("click", () => navigateQueue(-1));
    btnNextItem.addEventListener("click", () => navigateQueue(1));
    btnQuicklook.addEventListener("click", handleQuickLook);
    btnReanalyze.addEventListener("click", () => analyzeCurrentItem(true));

    btnKeepOriginal.addEventListener("click", handleKeepOriginal);
    btnApproveNext.addEventListener("click", handleApproveNext);
    btnSkipItem.addEventListener("click", handleSkipItem);

    btnTriggerExecute.addEventListener("click", showExecuteModal);
    btnCloseExecute.addEventListener("click", () => modalExecute.style.display = "none");
    btnCancelExecute.addEventListener("click", () => modalExecute.style.display = "none");
    btnConfirmExecute.addEventListener("click", handleConfirmExecute);

    btnTriggerRollback.addEventListener("click", handleRollback);

    // Keep sub-folder checkbox dynamic sync
    const chkSub = document.getElementById("chk-keep-subfolder");
    if (chkSub) {
      chkSub.addEventListener("change", () => {
        if (chkSub.checked && currentIndex >= 0 && items[currentIndex]) {
          editorFolderInput.value = items[currentIndex].parent_rel || "";
        }
      });
    }

    const btnResetVirtual = document.getElementById("btn-reset-virtual");
    if (btnResetVirtual) {
      btnResetVirtual.addEventListener("click", handleResetVirtualState);
    }
  }

  async function handleResetVirtualState() {
    if (!confirm("Reset all staged approvals back to empty? No files on disk will be affected.")) return;
    try {
      const res = await fetch("/api/state/reset", { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Reset failed");
      items.forEach(it => { it.staged = null; });
      await refreshVirtualTree();
      if (currentIndex >= 0 && items[currentIndex]) {
        selectItem(currentIndex);
      }
    } catch (e) {
      alert("Error resetting state: " + e.message);
    }
  }

  // ================= 2. Ollama Status Check =================
  async function checkOllamaStatus() {
    try {
      const res = await fetch("/api/ollama/status");
      const data = await res.json();
      if (data.online) {
        ollamaDot.className = "dot online";
        ollamaText.textContent = `Ollama: ${data.selected_model}`;
        ollamaText.title = `Available models: ${data.models.join(", ")}`;
      } else {
        ollamaDot.className = "dot offline";
        ollamaText.textContent = "Ollama: Offline";
        ollamaText.title = data.error || "Ollama server is not running on localhost:11434";
      }
    } catch (e) {
      ollamaDot.className = "dot offline";
      ollamaText.textContent = "Ollama: Unreachable";
    }
  }

  // ================= 3. Drive Scan (Step 1) =================
  async function handleStartScan() {
    const rootDir = inputSourcePath.value.trim();
    const targetDir = inputTargetPath.value.trim();

    if (!rootDir) {
      alert("Please provide a Source Folder directory path to scan.");
      return;
    }

    btnStartScan.disabled = true;
    btnStartScan.textContent = "Scanning...";

    try {
      const res = await fetch("/api/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ root_dir: rootDir, target_dir: targetDir || null })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Scan failed");

      alert(`Scan complete!\nFound ${data.total_items} items to organize (${data.stats.total_projects} projects protected, ${data.stats.quarantined_count} macOS hidden/system files quarantined).`);

      await loadItems();

      // If macro structure is empty, prompt user to review macro categories
      if (Object.keys(macroStructure).length === 0) {
        showMacroModal(true);
      }
    } catch (err) {
      alert("Scan error: " + err.message);
    } finally {
      btnStartScan.disabled = false;
      btnStartScan.textContent = "🔍 Scan & Index";
    }
  }

  async function loadItems() {
    try {
      const res = await fetch("/api/items");
      const data = await res.json();
      items = data.items || [];
      if (data.source_root && !inputSourcePath.value) inputSourcePath.value = data.source_root;
      if (data.target_root && !inputTargetPath.value) inputTargetPath.value = data.target_root;

      if (items.length > 0) {
        currentIndex = 0;
        selectItem(0);
      } else {
        currentIndex = -1;
        updateInspectorEmpty();
      }
      await refreshVirtualTree();
    } catch (e) {
      console.error("Failed to load items:", e);
    }
  }

  async function loadExistingState() {
    try {
      const res = await fetch("/api/state");
      const state = await res.json();
      if (state.source_root) inputSourcePath.value = state.source_root;
      if (state.target_root) inputTargetPath.value = state.target_root;
      if (state.categories) {
        macroStructure = state.categories;
        updateFolderDatalist();
      }
      await loadItems();
    } catch (e) {
      console.error("Failed to load state:", e);
    }
  }

  // ================= 4. Macro & Micro Structure (Step 2) =================
  async function loadStructure() {
    try {
      const res = await fetch("/api/structure");
      const data = await res.json();
      if (data.structure) {
        macroStructure = data.structure;
        updateFolderDatalist();
      }
    } catch (e) {
      console.error("Failed to load structure:", e);
    }
  }

  function showMacroModal(show) {
    modalMacro.style.display = show ? "flex" : "none";
    if (show) renderMacroList();
  }

  async function handleAiSuggestMacro() {
    btnAiSuggestMacro.disabled = true;
    btnAiSuggestMacro.textContent = "Asking AI...";
    try {
      const res = await fetch("/api/macro/suggest", { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to get suggestions");

      const cats = data.categories || [];
      cats.forEach(cat => {
        if (!macroStructure[cat]) {
          macroStructure[cat] = [];
        }
      });
      renderMacroList();
    } catch (e) {
      alert("AI suggestion error: " + e.message);
    } finally {
      btnAiSuggestMacro.disabled = false;
      btnAiSuggestMacro.textContent = "✨ Ask AI for Top Categories";
    }
  }

  function handleAddCategory() {
    const val = inputNewCategory.value.trim();
    if (!val) return;
    if (!macroStructure[val]) {
      macroStructure[val] = [];
    }
    inputNewCategory.value = "";
    renderMacroList();
  }

  function renderMacroList() {
    macroCategoriesList.innerHTML = "";
    const categories = Object.keys(macroStructure);
    if (categories.length === 0) {
      macroCategoriesList.innerHTML = `<div style="text-align: center; color: var(--text-muted); padding: 1.5rem;">No categories defined yet. Click 'Ask AI' or add your own above.</div>`;
      return;
    }

    categories.forEach(cat => {
      const card = document.createElement("div");
      card.className = "category-card";

      const subfolders = macroStructure[cat] || [];
      const subTags = subfolders.map(sub => `<span class="tag-badge">${sub} <span style="cursor:pointer;" onclick="window.removeSubfolder('${cat}', '${sub}')">✕</span></span>`).join(" ");

      card.innerHTML = `
        <div class="category-card-header">
          <strong style="color: var(--accent-blue); font-size: 0.95rem;">${cat}</strong>
          <div>
            <button class="btn btn-outline" style="font-size: 0.75rem; padding: 0.2rem 0.5rem;" onclick="window.aiSuggestSubfolders('${cat}')">✨ AI Subfolders</button>
            <button class="btn btn-outline" style="font-size: 0.75rem; padding: 0.2rem 0.4rem; color: var(--accent-red);" onclick="window.removeCategory('${cat}')">🗑️</button>
          </div>
        </div>
        <div class="subfolders-tag-list">${subTags}</div>
        <div style="display: flex; gap: 0.4rem; margin-top: 0.5rem;">
          <input type="text" id="input-sub-${cat}" placeholder="Add subfolder..." style="font-size: 0.8rem; padding: 0.25rem 0.5rem;">
          <button class="btn btn-secondary" style="font-size: 0.75rem; padding: 0.25rem 0.6rem;" onclick="window.addSubfolder('${cat}')">+ Add</button>
        </div>
      `;
      macroCategoriesList.appendChild(card);
    });
  }

  window.removeCategory = (cat) => {
    delete macroStructure[cat];
    renderMacroList();
  };

  window.addSubfolder = (cat) => {
    const input = document.getElementById(`input-sub-${cat}`);
    const val = input ? input.value.trim() : "";
    if (!val) return;
    if (!macroStructure[cat]) macroStructure[cat] = [];
    if (!macroStructure[cat].includes(val)) {
      macroStructure[cat].push(val);
    }
    renderMacroList();
  };

  window.removeSubfolder = (cat, sub) => {
    if (macroStructure[cat]) {
      macroStructure[cat] = macroStructure[cat].filter(s => s !== sub);
      renderMacroList();
    }
  };

  window.aiSuggestSubfolders = async (cat) => {
    try {
      const res = await fetch("/api/macro/subfolders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ category: cat })
      });
      const data = await res.json();
      const subs = data.subfolders || [];
      subs.forEach(s => {
        if (!macroStructure[cat].includes(s)) {
          macroStructure[cat].push(s);
        }
      });
      renderMacroList();
    } catch (e) {
      alert("Error getting subfolders: " + e.message);
    }
  };

  async function handleSaveMacro() {
    try {
      const res = await fetch("/api/macro/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ structure: macroStructure })
      });
      if (res.ok) {
        showMacroModal(false);
        updateFolderDatalist();
      }
    } catch (e) {
      alert("Failed to save structure: " + e.message);
    }
  }

  function updateFolderDatalist() {
    folderDatalist.innerHTML = "";
    for (const [cat, subs] of Object.entries(macroStructure)) {
      const optCat = document.createElement("option");
      optCat.value = cat;
      folderDatalist.appendChild(optCat);

      for (const sub of (subs || [])) {
        if (sub && sub.toLowerCase() !== "general") {
          const optSub = document.createElement("option");
          optSub.value = `${cat}/${sub}`;
          folderDatalist.appendChild(optSub);
        }
      }
    }
  }

  // ================= 5. Inspector & Queue Navigation =================
  function navigateQueue(delta) {
    if (items.length === 0) return;
    let nextIdx = currentIndex + delta;
    if (nextIdx < 0) nextIdx = 0;
    if (nextIdx >= items.length) nextIdx = items.length - 1;
    selectItem(nextIdx);
  }

  async function selectItem(index) {
    if (index < 0 || index >= items.length) return;
    currentIndex = index;
    const item = items[index];

    queuePosition.textContent = `${currentIndex + 1} / ${items.length}`;
    inspectorFilename.textContent = item.name;
    inspectorPath.textContent = item.path;
    inspectorSize.textContent = item.size_human;
    inspectorMtime.textContent = item.modified_time;

    if (item.is_project) {
      itemTypeBadge.textContent = "PROJECT (Protected)";
      itemTypeBadge.style.color = "var(--accent-purple)";
      inspectorClassification.textContent = `Top-Level Project: ${item.project_reason} (${item.file_count} files inside)`;
    } else {
      itemTypeBadge.textContent = item.extension || "File";
      itemTypeBadge.style.color = "var(--accent-blue)";
      inspectorClassification.textContent = item.oversized ? "Oversized File (>50MB Failsafe)" : "Standalone File";
    }

    // Load inline preview and check duplicates in parallel (non-blocking)
    loadInlinePreview(item);
    checkItemDuplicates(item);

    // Check if item was already staged in virtual_state.json
    if (item.staged && item.staged.status === "approved") {
      itemStagedStatus.textContent = `✓ Staged: will move to ${item.staged.clean_folder}/${item.staged.final_name}`;
      editorNameInput.value = item.staged.final_name;
      editorFolderInput.value = item.staged.clean_folder;
      editorReasoning.textContent = item.staged.reason || "Previously approved";
    } else {
      itemStagedStatus.textContent = "";
      editorNameInput.value = item.name;
      const chkSub = document.getElementById("chk-keep-subfolder");
      editorFolderInput.value = (chkSub && chkSub.checked) ? (item.parent_rel || "") : "";
      editorReasoning.textContent = "Extracting content & querying local AI...";
      // Automatically analyze with AI
      await analyzeCurrentItem(false);
    }
  }

  function updateInspectorEmpty() {
    queuePosition.textContent = "0 / 0";
    inspectorFilename.textContent = "No items in queue";
    inspectorPath.textContent = "-";
    inspectorSize.textContent = "-";
    inspectorMtime.textContent = "-";
    inspectorClassification.textContent = "-";
    inspectorContentPreview.textContent = "Scan a folder to begin.";
    editorNameInput.value = "";
    editorFolderInput.value = "";
    editorReasoning.textContent = "";
  }

  // Quick Look Preview Call (qlmanage -p)
  async function handleQuickLook() {
    if (currentIndex < 0 || !items[currentIndex]) return;
    const item = items[currentIndex];
    try {
      const res = await fetch("/api/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: item.path })
      });
      const data = await res.json();
      if (!res.ok) alert(data.detail || "Quick Look failed");
    } catch (e) {
      alert("Error invoking Quick Look: " + e.message);
    }
  }

  // ========== Inline Preview (embedded in browser) ==========
  async function loadInlinePreview(item) {
    const container = document.getElementById("inline-preview-container");
    if (!container) return;
    container.innerHTML = `<div style="color:var(--text-muted);font-size:0.8rem;padding:0.5rem;">Loading preview...</div>`;
    try {
      const res = await fetch("/api/preview/inline", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: item.path })
      });
      const data = await res.json();
      if (!res.ok || data.type === "unsupported") {
        container.innerHTML = `<div style="color:var(--text-muted);font-size:0.8rem;padding:0.5rem;">${data.message || "No inline preview available. Use Quick Look."}</div>`;
        return;
      }
      if (data.type === "image") {
        container.innerHTML = `<img src="${data.data_url}" style="max-width:100%;max-height:260px;border-radius:6px;object-fit:contain;" alt="Preview"/>`;
      } else if (data.type === "pdf") {
        container.innerHTML = `<embed src="${data.data_url}" type="application/pdf" style="width:100%;height:260px;border-radius:6px;border:none;"/>`;
      } else if (data.type === "text") {
        const truncNote = data.truncated ? `\n\n... (truncated to 32 KB)` : "";
        const escaped = (data.content + truncNote).replace(/</g, "&lt;").replace(/>/g, "&gt;");
        container.innerHTML = `<pre style="font-size:0.75rem;line-height:1.5;white-space:pre-wrap;word-break:break-all;margin:0;max-height:260px;overflow-y:auto;color:var(--text-secondary);">${escaped}</pre>`;
      }
    } catch (e) {
      container.innerHTML = `<div style="color:var(--text-muted);font-size:0.8rem;padding:0.5rem;">Preview error: ${e.message}</div>`;
    }
  }

  // ========== Duplicate Badge ==========
  async function checkItemDuplicates(item) {
    const badge = document.getElementById("duplicate-badge");
    if (!badge) return;
    badge.style.display = "none";
    try {
      const res = await fetch(`/api/item/${encodeURIComponent(item.id)}/duplicates`);
      const data = await res.json();
      if (data.has_duplicates) {
        badge.style.display = "inline-block";
        badge.textContent = `⚠️ ${data.duplicate_paths.length} duplicate${data.duplicate_paths.length > 1 ? "s" : ""} found`;
        badge.title = "Duplicate files (same content):\n" + data.duplicate_paths.join("\n");
      }
    } catch (e) {
      // silently ignore if duplicates not ready yet
    }
  }

  // ================= 6. The Editor & AI Pipeline (Step 3 & 4) =================
  async function analyzeCurrentItem(force) {
    if (currentIndex < 0 || !items[currentIndex]) return;
    const item = items[currentIndex];

    btnReanalyze.disabled = true;
    btnReanalyze.textContent = "Analyzing...";

    try {
      const res = await fetch("/api/item/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item_id: item.id })
      });

      let data;
      const contentType = res.headers.get("content-type") || "";
      if (contentType.includes("application/json")) {
        data = await res.json();
      } else {
        const rawText = await res.text();
        throw new Error(rawText || `Server returned HTTP ${res.status}`);
      }

      if (!res.ok) {
        throw new Error(data.detail || "Analysis request failed.");
      }

      currentItemAnalysis = data;
      const snippet = data.extraction ? (data.extraction.content_snippet || `[${data.extraction.summary || "No text available"}]`) : "";
      inspectorContentPreview.textContent = snippet || "No textual excerpt available for this file type.";

      if (data.suggestion) {
        editorNameInput.value = data.suggestion.suggested_name || item.name;
        const chkSub = document.getElementById("chk-keep-subfolder");
        if (chkSub && chkSub.checked) {
          editorFolderInput.value = item.parent_rel || "";
        } else {
          editorFolderInput.value = data.suggestion.suggested_folder || item.parent_rel || "";
        }
        editorReasoning.textContent = data.suggestion.reasoning || "Suggested by local AI.";
      }
    } catch (e) {
      editorReasoning.textContent = "AI Analysis note: " + e.message;
      inspectorContentPreview.textContent = "Preview snippet unavailable.";
    } finally {
      btnReanalyze.disabled = false;
      btnReanalyze.textContent = "⚡ AI Analyze";
    }
  }

  // Handle "Keep Original Name & Move"
  async function handleKeepOriginal() {
    if (currentIndex < 0 || !items[currentIndex]) return;
    const item = items[currentIndex];
    let folder = editorFolderInput.value.trim();

    const chk = document.getElementById("chk-keep-subfolder");
    const origSub = (item.parent_rel || "").replace(/^\.\//, "").replace(/\/$/, "");

    if (chk && chk.checked) {
      // User requested keeping the original subfolder path from the root:
      // If folder is empty, equals the original subfolder, or is 'General', use the original subfolder directly.
      if (!folder || folder === origSub || folder.toLowerCase() === "general") {
        folder = origSub;
      } else {
        // Prevent duplicate nesting like "11 Plus Music/11 Plus Music"
        if (!folder.endsWith(origSub) && !folder.startsWith(origSub)) {
          folder = origSub ? `${folder}/${origSub}` : folder;
        }
      }
    }

    if (folder.toLowerCase() === "general") {
      folder = "";
    }

    await stageCurrentItem({
      keep_original_name: true,
      suggested_name: item.name,
      suggested_folder: folder
    });
  }

  // Handle "Approve & Next"
  async function handleApproveNext() {
    if (currentIndex < 0 || !items[currentIndex]) return;
    const name = editorNameInput.value.trim();
    let folder = editorFolderInput.value.trim();
    if (folder.toLowerCase() === "general") folder = "";

    if (!name) {
      alert("Please provide a valid name.");
      return;
    }

    await stageCurrentItem({
      keep_original_name: false,
      suggested_name: name,
      suggested_folder: folder
    });
  }

  async function stageCurrentItem({ keep_original_name, suggested_name, suggested_folder }) {
    const item = items[currentIndex];
    try {
      const res = await fetch("/api/item/stage", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          item_id: item.id,
          suggested_name: suggested_name,
          suggested_folder: suggested_folder,
          keep_original_name: keep_original_name
        })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Staging failed");

      item.staged = data.staged;
      await refreshVirtualTree();
      navigateQueue(1);
    } catch (e) {
      alert("Failed to stage item: " + e.message);
    }
  }

  // Handle Skip
  async function handleSkipItem() {
    if (currentIndex < 0 || !items[currentIndex]) return;
    const item = items[currentIndex];
    try {
      await fetch("/api/item/skip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item_id: item.id })
      });
      item.staged = { status: "skipped" };
      navigateQueue(1);
    } catch (e) {
      alert("Error skipping item: " + e.message);
    }
  }

  // ================= 7. Live Virtual File Explorer (Left Pane) =================
  async function refreshVirtualTree() {
    try {
      const res = await fetch("/api/virtual-tree");
      const tree = await res.json();
      renderVirtualTree(tree);
    } catch (e) {
      console.error("Failed to load virtual tree:", e);
    }
  }

  function renderVirtualTree(node) {
    virtualTreeContainer.innerHTML = "";
    const approvedCount = items.filter(i => i.staged && i.staged.status === "approved").length;
    virtualTreeCount.textContent = `${approvedCount} Approved`;

    if (!node.children || node.children.length === 0) {
      virtualTreeContainer.innerHTML = `
        <div style="color: var(--text-muted); font-size: 0.85rem; text-align: center; margin-top: 2rem;">
          No approved changes yet.<br>Approve items in the Editor to preview the final file structure live.
        </div>`;
      return;
    }

    const rootElem = createTreeNode(node, true);
    virtualTreeContainer.appendChild(rootElem);
  }

  function createTreeNode(node, isRoot = false) {
    const container = document.createElement("div");
    if (!isRoot) container.className = "tree-node";

    if (node.type === "folder") {
      const folderItem = document.createElement("div");
      folderItem.className = "tree-item folder";
      folderItem.innerHTML = `<span>📁 ${node.name}</span>`;

      const childContainer = document.createElement("div");
      folderItem.addEventListener("click", () => {
        childContainer.style.display = childContainer.style.display === "none" ? "block" : "none";
      });

      container.appendChild(folderItem);
      (node.children || []).forEach(child => {
        childContainer.appendChild(createTreeNode(child, false));
      });
      container.appendChild(childContainer);
    } else {
      const fileItem = document.createElement("div");
      const isProj = node.type === "project";
      fileItem.className = `tree-item ${isProj ? "project" : "file"}`;
      fileItem.style.cssText = "display:flex; align-items:center; justify-content:space-between; gap:0.3rem;";

      // Left side: icon + name + size (clickable to jump to inspector)
      const leftSpan = document.createElement("span");
      leftSpan.style.cssText = "display:flex; align-items:center; gap:0.3rem; overflow:hidden; flex:1; cursor:pointer;";
      leftSpan.innerHTML = `${isProj ? "📦" : "📄"} <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${node.name}</span>`;
      leftSpan.addEventListener("click", () => {
        const idx = items.findIndex(i => i.id === node.id);
        if (idx !== -1) selectItem(idx);
      });

      // Size badge
      const sizeBadge = document.createElement("span");
      sizeBadge.className = "tree-badge";
      sizeBadge.textContent = node.size_human || "";
      sizeBadge.style.flexShrink = "0";

      // ✕ Unstage button
      const unstageBtn = document.createElement("button");
      unstageBtn.textContent = "✕";
      unstageBtn.title = "Unstage — remove from plan so you can re-decide";
      unstageBtn.style.cssText = [
        "flex-shrink:0",
        "background:none",
        "border:1px solid rgba(239,68,68,0.4)",
        "border-radius:4px",
        "color:#f87171",
        "font-size:0.7rem",
        "line-height:1",
        "padding:0.15rem 0.35rem",
        "cursor:pointer",
        "opacity:0.6",
        "transition:opacity 0.15s"
      ].join(";");
      unstageBtn.addEventListener("mouseenter", () => unstageBtn.style.opacity = "1");
      unstageBtn.addEventListener("mouseleave", () => unstageBtn.style.opacity = "0.6");
      unstageBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await unstageItem(node.id, container);
      });

      fileItem.appendChild(leftSpan);
      fileItem.appendChild(sizeBadge);
      fileItem.appendChild(unstageBtn);
      container.appendChild(fileItem);
    }

    return container;
  }

  async function unstageItem(itemId, nodeContainer) {
    try {
      const res = await fetch(`/api/item/unstage/${encodeURIComponent(itemId)}`, { method: "DELETE" });
      if (!res.ok) {
        const data = await res.json();
        alert("Could not unstage: " + (data.detail || "Unknown error"));
        return;
      }
      // Update local items state so the editor shows it as pending again
      const localItem = items.find(i => i.id === itemId);
      if (localItem) localItem.staged = null;

      // Animate out and remove from DOM
      nodeContainer.style.transition = "opacity 0.2s";
      nodeContainer.style.opacity = "0";
      setTimeout(() => nodeContainer.remove(), 200);

      // Refresh the approved count badge
      const approvedCount = items.filter(i => i.staged && i.staged.status === "approved").length;
      if (virtualTreeCount) virtualTreeCount.textContent = `${approvedCount} Approved`;

      // If we're currently looking at this item, reset editor state
      if (items[currentIndex] && items[currentIndex].id === itemId) {
        editorNameInput.value = items[currentIndex].name;
        editorFolderInput.value = "General";
        editorReasoning.textContent = "Unstaged — click ⚡ AI Analyze to get a new suggestion.";
        itemStagedStatus.textContent = "";
      }
    } catch (e) {
      alert("Unstage error: " + e.message);
    }
  }

  // ================= 8. Execution & Rollback (Step 5) =================
  function showExecuteModal() {
    const approved = items.filter(i => i.staged && i.staged.status === "approved");
    if (approved.length === 0) {
      alert("No approved items ready for execution. Please approve some items first.");
      return;
    }
    executeSummary.textContent = `${approved.length} items will be moved and organized on disk.`;
    modalExecute.style.display = "flex";
  }

  async function handleConfirmExecute() {
    btnConfirmExecute.disabled = true;
    btnConfirmExecute.textContent = "Executing Moves...";
    try {
      const res = await fetch("/api/execute", { method: "POST" });
      const data = await res.json();
      modalExecute.style.display = "none";

      if (data.success) {
        alert(`Success!\nMoved ${data.moved_count} items.\nRollback file created at:\n${data.rollback_file}`);
        await loadItems();
      } else {
        alert("Execution completed with errors:\n" + (data.errors || []).join("\n"));
      }
    } catch (e) {
      alert("Execution error: " + e.message);
    } finally {
      btnConfirmExecute.disabled = false;
      btnConfirmExecute.textContent = "Yes, Execute All Moves";
    }
  }

  async function handleRollback() {
    if (!confirm("Are you sure you want to reverse the last batch move using rollback.json?")) return;
    try {
      const res = await fetch("/api/rollback", { method: "POST" });
      const data = await res.json();
      if (data.success) {
        alert(`Rollback successful! Restored ${data.restored_count} items.`);
        await loadItems();
      } else {
        alert("Rollback failed or encountered errors:\n" + (data.errors || []).join("\n"));
      }
    } catch (e) {
      alert("Rollback error: " + e.message);
    }
  }

  // Run init
  init();
});
