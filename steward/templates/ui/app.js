(() => {
  "use strict";

  const token = document.querySelector('meta[name="csrf-token"]').content;
  const state = {
    page: "overview",
    scope: "workspace",
    result: null,
    plans: [],
    agents: [],
    selected: new Set(),
    artifactPage: 0,
    pageSize: 50,
    toastTimer: null,
  };
  const byId = (id) => document.getElementById(id);
  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  };
  const bytes = (size) => {
    let value = Number(size || 0);
    const units = ["B", "KB", "MB", "GB", "TB"];
    let unit = 0;
    while (value >= 1024 && unit < units.length - 1) {
      value /= 1024;
      unit += 1;
    }
    return unit === 0 ? `${Math.round(value)} B` : `${value.toFixed(1)} ${units[unit]}`;
  };
  const number = (value) => new Intl.NumberFormat("zh-CN").format(Number(value || 0));
  const dateText = (value) => {
    if (!value) return "时间未知";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" });
  };
  const pathBase = (path) => String(path || "").replace(/[\\/]$/, "").split(/[\\/]/).pop() || path || "";
  const shortPath = (path) => String(path || "").replace(/[\\/]+/g, " / ");

  async function getState() {
    const response = await fetch("/api/state", { cache: "no-store" });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "无法读取页面状态");
    state.result = data.result;
    state.plans = data.plans || [];
    if (!data.result) state.selected.clear();
    state.agents = data.agents || [];
    if (byId("workspace-input").value === "") byId("workspace-input").value = data.default_workspace || "";
    fillAgents();
    renderAll();
    return data;
  }

  async function post(path, body) {
    const response = await fetch(path, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Steward-Token": token },
      body: JSON.stringify(body || {}),
    });
    let data;
    try { data = await response.json(); } catch (_error) { data = {}; }
    if (!response.ok) throw new Error(data.error || "操作失败，请重试");
    return data;
  }

  function fillAgents() {
    const select = byId("agent-select");
    const current = select.value;
    select.replaceChildren();
    for (const name of state.agents) {
      const option = el("option", "", name);
      option.value = name;
      select.append(option);
    }
    if (state.agents.includes(current)) select.value = current;
    else if (state.agents.includes("dsh")) select.value = "dsh";
  }

  function showToast(message, error = false) {
    const toast = byId("toast");
    toast.textContent = message;
    toast.classList.toggle("error", error);
    toast.classList.add("show");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => toast.classList.remove("show"), 3200);
  }

  function setScanFeedback(message, error = false) {
    const feedback = byId("scan-feedback");
    feedback.textContent = message || "";
    feedback.classList.toggle("error", error);
  }

  async function scanNow() {
    const button = byId("scan-button");
    const previousResult = state.result;
    const previousSelection = new Set(state.selected);
    const previousPage = state.artifactPage;
    button.disabled = true;
    button.textContent = "正在扫描…";
    state.result = null;
    state.selected.clear();
    renderAll();
    setScanFeedback("扫描中…", false);
    const payload = { scope: state.scope, agent: byId("agent-select").value };
    if (state.scope === "workspace") payload.workspace = byId("workspace-input").value.trim();
    if (state.scope === "session") payload.session = byId("session-input").value.trim();
    try {
      const data = await post("/api/scan", payload);
      state.result = data.result;
      state.selected.clear();
      state.artifactPage = 0;
      setScanFeedback("", false);
      renderAll();
    } catch (error) {
      state.result = previousResult;
      state.selected = previousSelection;
      state.artifactPage = previousPage;
      renderAll();
      setScanFeedback(previousResult ? `${error.message} · 仍显示上次结果` : error.message, true);
      showToast(previousResult ? "扫描失败，仍显示上次结果" : error.message, true);
    } finally {
      button.disabled = false;
      button.innerHTML = '<span class="button-icon">⌕</span>扫描';
    }
  }

  function switchPage(page) {
    state.page = page;
    document.querySelector(".app-shell").classList.toggle("compact-scan", page !== "overview");
    document.querySelectorAll(".page-view").forEach((node) => node.classList.toggle("active", node.id === `page-${page}`));
    document.querySelectorAll(".nav-item").forEach((node) => node.classList.toggle("active", node.dataset.page === page));
    if (page === "artifacts") renderArtifacts();
    if (page === "quarantine") getState().catch((error) => showToast(error.message, true));
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function clusterData() {
    const groups = new Map();
    for (const item of (state.result && state.result.artifacts) || []) {
      const key = item.cluster || "(根目录)";
      if (!groups.has(key)) groups.set(key, { name: key, items: [], files: 0, bytes: 0, clearable: 0, clearableBytes: 0, protected: 0, unknown: 0 });
      const group = groups.get(key);
      group.items.push(item);
      group.files += 1;
      group.bytes += Number(item.size || 0);
      if (item.verdict === "可清") {
        group.clearable += 1;
        group.clearableBytes += Number(item.size || 0);
      } else if (item.verdict === "未知") group.unknown += 1;
      else group.protected += 1;
    }
    return [...groups.values()].sort((a, b) => b.bytes - a.bytes);
  }

  function renderAll() {
    renderNavCounts();
    renderOverview();
    renderArtifacts();
    renderPlans();
  }

  function renderNavCounts() {
    const count = state.result ? Number(state.result.meta.file_count || 0) : 0;
    byId("nav-artifact-count").textContent = count ? number(count) : "—";
    const activePlans = state.plans.filter((plan) => ["applied", "partially_deleted", "deleting"].includes(plan.status) && plan.quarantine_items > 0).length;
    byId("nav-quarantine-count").textContent = activePlans ? number(activePlans) : "—";
  }

  function renderOverview() {
    const result = state.result;
    if (!result) {
      byId("scope-description").textContent = "";
      byId("last-scan").textContent = "尚未扫描";
      byId("kpi-files").textContent = "—";
      byId("kpi-size").textContent = "等待扫描";
      byId("kpi-clear").textContent = "—";
      byId("kpi-clear-detail").textContent = "隔离前可还原";
      byId("kpi-unknown").textContent = "—";
      byId("kpi-injection").textContent = "—";
      byId("verdict-breakdown").replaceChildren();
      byId("hazard-count").textContent = "0";
      byId("hazard-list").replaceChildren(el("div", "empty-inline", "无待查看项"));
      byId("featured-clusters").replaceChildren();
      byId("overview-empty").classList.add("hidden");
      return;
    }
    const meta = result.meta || {};
    const counts = meta.verdicts || {};
    const injections = meta.injection || {};
    const items = result.artifacts || [];
    const clearable = items.filter((item) => item.verdict === "可清");
    const unknown = items.filter((item) => item.verdict === "未知").length;
    const protectedCount = items.filter((item) => item.verdict === "保留").length;
    const totalBytes = Number(meta.total_bytes || 0);
    const clearBytes = clearable.reduce((sum, item) => sum + Number(item.size || 0), 0);
    const scopeName = result.scope === "agent" ? `Agent · ${meta.agent || pathBase(result.root)}` : result.scope === "session" ? `会话 · ${meta.session || "会话"}` : `项目 · ${result.root}`;
    byId("scope-description").textContent = `${scopeName} · 共 ${number(items.length)} 件产物，分成 ${number(clusterData().length)} 个簇。`;
    byId("last-scan").textContent = `最近扫描 · ${dateText(meta.scanned_at)}`;
    byId("kpi-files").textContent = number(items.length);
    byId("kpi-size").textContent = `合计 ${bytes(totalBytes)}`;
    byId("kpi-clear").textContent = number(clearable.length);
    byId("kpi-clear-detail").textContent = bytes(clearBytes);
    byId("kpi-unknown").textContent = number(unknown);
    byId("kpi-injection").textContent = number(Number(injections["是"] || 0) + Number(injections["可能"] || 0));
    renderVerdictBreakdown({ clearable: clearable.length, protectedCount, unknown });
    renderHazards(result.hazards || []);
    const groups = clusterData().filter((group) => group.clearable > 0).sort((a, b) => b.clearableBytes - a.clearableBytes).slice(0, 3);
    const featured = byId("featured-clusters");
    featured.replaceChildren();
    for (const group of groups) featured.append(makeClusterCard(group, false));
    byId("overview-empty").classList.toggle("hidden", clearable.length > 0);
    featured.classList.toggle("hidden", clearable.length === 0);
  }

  function renderVerdictBreakdown(counts) {
    const total = counts.clearable + counts.protectedCount + counts.unknown;
    const target = byId("verdict-breakdown");
    target.replaceChildren();
    const rows = [
      ["可清", counts.clearable, "clear"],
      ["受保护", counts.protectedCount, "protected"],
      ["未知", counts.unknown, "unknown"],
    ];
    for (const [label, value, tone] of rows) {
      const row = el("div", "verdict-line");
      const name = el("span", "verdict-label");
      name.append(el("span", `status-dot ${tone}`), document.createTextNode(label));
      const track = el("progress", `meter ${tone}`);
      track.max = total || 1;
      track.value = value;
      row.append(name, track, el("span", "verdict-value", number(value)));
      target.append(row);
    }
  }

  function renderHazards(hazards) {
    byId("hazard-count").textContent = number(hazards.length);
    const target = byId("hazard-list");
    target.replaceChildren();
    if (!hazards.length) {
      target.append(el("div", "empty-inline", "无待查看项"));
      return;
    }
    const labels = { credential: "疑似凭据 · 只列路径", empty_injection: "空注入口", huge_injection: "超大注入口" };
    for (const hazard of hazards.slice(0, 5)) {
      const row = el("div", "attention-item");
      row.append(el("span", "attention-icon", hazard.code === "credential" ? "!" : "⌁"));
      const copy = el("div");
      copy.append(el("b", "", labels[hazard.code] || hazard.code), el("code", "", hazard.path));
      row.append(copy);
      target.append(row);
    }
    if (hazards.length > 5) target.append(el("div", "empty-inline", `另有 ${hazards.length - 5} 项，见产物清单。`));
  }

  function makeClusterCard(group, selectable) {
    const card = el("article", "cluster-card");
    const heading = el("div", "cluster-card-top");
    const title = el(selectable ? "label" : "div", "cluster-title");
    if (selectable) {
      const checkbox = el("input", "cluster-checkbox");
      checkbox.type = "radio";
      checkbox.name = "selected-cluster";
      checkbox.checked = state.selected.has(group.name);
      checkbox.setAttribute("aria-label", `选择 ${group.name} 簇中的可清产物`);
      checkbox.addEventListener("change", () => {
        state.selected.clear();
        if (checkbox.checked) state.selected.add(group.name);
        renderArtifacts();
      });
      title.append(checkbox);
    }
    title.append(el("span", "cluster-name", group.name));
    heading.append(title, el("span", "cluster-size", bytes(group.clearableBytes)));
    card.append(heading);
    if (state.selected.has(group.name)) card.classList.add("selected");
    const meta = el("div", "cluster-meta");
    meta.append(el("span", "good", `${number(group.clearable)} 件可清`), el("span", "", `${number(group.files)} 件总计`));
    if (group.protected || group.unknown) meta.append(el("span", "", `${number(group.protected + group.unknown)} 件保留`));
    card.append(meta);
    const examples = el("div", "cluster-examples");
    const sample = group.items.filter((item) => item.verdict === "可清").sort((a, b) => b.size - a.size).slice(0, 3);
    for (const item of sample) examples.append(el("code", "", shortPath(item.relpath || item.path)));
    card.append(examples);
    const footer = el("div", "cluster-footer");
    const viewButton = el("button", "", selectable ? "查看明细" : "检查这个簇");
    viewButton.type = "button";
    viewButton.addEventListener("click", () => {
      switchPage("artifacts");
      byId("artifact-search").value = group.name === "(根目录)" ? "" : group.name;
      state.artifactPage = 0;
      renderArtifacts();
    });
    footer.append(viewButton);
    card.append(footer);
    return card;
  }

  function currentArtifactRows() {
    if (!state.result) return [];
    const query = byId("artifact-search").value.trim().toLocaleLowerCase();
    const verdict = byId("verdict-filter").value;
    const injection = byId("injection-filter").value;
    return state.result.artifacts.filter((item) => {
      if (verdict !== "all" && item.verdict !== verdict) return false;
      if (injection !== "all" && item.injection !== injection) return false;
      if (!query) return true;
      const evidence = (item.evidence_items || []).map((entry) => entry.note).join(" ");
      const haystack = [item.path, item.relpath, item.kind_label, item.verdict, item.cluster, item.injection_reason, evidence].join(" ").toLocaleLowerCase();
      return haystack.includes(query);
    });
  }

  function renderArtifacts() {
    const result = state.result;
    const hasScan = Boolean(result);
    const hasFilters = Boolean(byId("artifact-search").value || byId("verdict-filter").value !== "all" || byId("injection-filter").value !== "all");
    byId("clear-filters").classList.toggle("hidden", !hasFilters);
    byId("artifact-search").disabled = !hasScan;
    byId("verdict-filter").disabled = !hasScan;
    byId("injection-filter").disabled = !hasScan;
    byId("list-total").textContent = hasScan ? `${number(result.artifacts.length)} 件 · ${bytes((result.meta || {}).total_bytes)}` : "等待扫描";
    const allGroups = clusterData().filter((group) => group.clearable > 0);
    const query = byId("artifact-search").value.trim().toLocaleLowerCase();
    const filtered = currentArtifactRows();
    const groupNamesWithMatches = new Set(filtered.map((item) => item.cluster || "(根目录)"));
    const visibleGroups = allGroups.filter((group) => !query || group.name.toLocaleLowerCase().includes(query) || groupNamesWithMatches.has(group.name));
    const target = byId("all-clusters");
    target.replaceChildren();
    if (!hasScan) {
      target.append(el("div", "empty-inline", "尚无扫描结果"));
    } else if (!visibleGroups.length) {
      target.append(el("div", "empty-inline", "没有可清簇"));
    } else {
      for (const group of visibleGroups) target.append(makeClusterCard(group, true));
    }
    byId("artifact-result-count").textContent = hasScan ? `${number(filtered.length)} 项` : "0 项";
    const pageCount = Math.max(1, Math.ceil(filtered.length / state.pageSize));
    state.artifactPage = Math.min(state.artifactPage, pageCount - 1);
    const start = state.artifactPage * state.pageSize;
    const pageRows = filtered.slice(start, start + state.pageSize);
    const body = byId("artifact-rows");
    body.replaceChildren();
    for (const item of pageRows) body.append(makeArtifactRow(item));
    const panel = document.querySelector(".artifact-panel");
    const empty = byId("artifact-empty");
    const emptyDescription = empty.querySelector("p");
    const noResults = hasScan && filtered.length === 0;
    panel.classList.toggle("hidden", !hasScan || noResults);
    empty.classList.toggle("hidden", hasScan && !noResults);
    emptyDescription.classList.toggle("hidden", !hasScan);
    if (!hasScan) {
      empty.querySelector("h3").textContent = "还没有扫描结果";
      emptyDescription.textContent = "";
    } else if (noResults) {
      empty.querySelector("h3").textContent = "没有匹配的产物";
      emptyDescription.textContent = "试试其他关键词。";
    }
    byId("page-count").textContent = filtered.length ? `${number(start + 1)}–${number(Math.min(start + state.pageSize, filtered.length))} / ${number(filtered.length)}` : "0 项";
    byId("previous-page").disabled = state.artifactPage === 0;
    byId("next-page").disabled = state.artifactPage >= pageCount - 1;
    renderSelectionBar();
  }

  function makeArtifactRow(item) {
    const row = el("tr");
    const file = el("td");
    const path = el("div", "artifact-path", item.path);
    path.title = item.path;
    file.append(path, el("span", "artifact-subpath", `簇：${item.cluster || "(根目录)"}`));
    const kind = el("td");
    kind.append(el("span", "kind-label", item.kind_label || item.kind || "未分类"));
    if (item.mtime) kind.append(el("span", "artifact-subpath", dateText(Number(item.mtime) * 1000)));
    const size = el("td", "size-cell", bytes(item.size));
    const verdict = el("td");
    const verdictTone = item.verdict === "可清" ? "clear" : item.verdict === "未知" ? "unknown" : "protected";
    const verdictText = item.verdict === "保留" ? "受保护" : item.verdict;
    verdict.append(el("span", `verdict-badge ${verdictTone}`, verdictText));
    const evidenceText = (item.evidence_items || []).map((entry) => entry.note).filter(Boolean).join("；") || item.injection_reason || "证据不足，默认保留";
    verdict.append(el("span", "evidence-copy", evidenceText));
    const inject = el("td");
    const injectTone = item.injection === "是" ? "yes" : item.injection === "可能" ? "maybe" : "no";
    inject.append(el("span", `inject-badge ${injectTone}`, item.injection || "否"));
    const actions = el("td", "artifact-actions");
    const reveal = el("button", "button button-quiet button-small", "打开位置");
    reveal.type = "button";
    reveal.title = "在文件管理器中定位这个文件";
    reveal.addEventListener("click", () => revealFile({ location: "artifact", index: item.index }));
    actions.append(reveal);
    row.append(file, kind, size, verdict, inject, actions);
    return row;
  }

  function renderSelectionBar() {
    const bar = byId("selection-bar");
    const selected = clusterData().filter((group) => state.selected.has(group.name) && group.clearable > 0);
    if (!selected.length) {
      bar.classList.add("hidden");
      return;
    }
    const files = selected.reduce((sum, group) => sum + group.clearable, 0);
    const size = selected.reduce((sum, group) => sum + group.clearableBytes, 0);
    byId("selection-summary").textContent = `已选簇：${selected[0].name} · ${number(files)} 件`;
    byId("selection-size").textContent = bytes(size);
    bar.classList.remove("hidden");
  }

  async function revealFile(payload) {
    try {
      await post("/api/reveal", payload);
      showToast("已在文件管理器中定位文件");
    } catch (error) {
      if (payload.location === "quarantine" && error.message.includes("不存在")) {
        try { await getState(); } catch (_refreshError) { /* Keep the original operation error. */ }
        showToast("文件已不存在，列表已更新");
      } else showToast(error.message, true);
    }
  }

  function createFileList(files, planInfo) {
    const list = el("div", "modal-file-list");
    if (!files || !files.length) {
      list.append(el("div", "empty-plan-message", "没有文件明细。"));
      return list;
    }
    for (const file of files) {
      const row = el("div", "modal-file");
      const details = el("div", "modal-file-details");
      details.append(el("code", "", file.path || file.name || "未知路径"), el("span", "", bytes(file.size)));
      row.append(details);
      const revealLocation = file.quarantine_path ? "quarantine" : planInfo && planInfo.status === "planned" ? "planned" : "";
      if (revealLocation && planInfo && planInfo.id && file.index != null && Number.isInteger(Number(file.index))) {
        const reveal = el("button", "button button-quiet button-small", revealLocation === "quarantine" ? "定位隔离副本" : "定位原文件");
        reveal.type = "button";
        reveal.addEventListener("click", () => revealFile({
          location: revealLocation,
          plan_id: planInfo.id,
          index: file.index,
        }));
        row.append(reveal);
      }
      list.append(row);
    }
    return list;
  }

  function openModal({ eyebrow, title, description, icon, warning, files, summary, actions, checkbox, requiredText, planInfo }) {
    byId("modal-eyebrow").textContent = eyebrow || "确认操作";
    byId("modal-title").textContent = title || "检查操作";
    byId("modal-description").textContent = description || "";
    byId("modal-icon").textContent = icon || "✓";
    byId("modal-icon").classList.toggle("warning", Boolean(warning));
    const content = byId("modal-content");
    content.replaceChildren();
    content.scrollTop = 0;
    if (summary) {
      const header = el("div", "modal-plan-summary");
      header.append(el("span", "", summary.label || "计划内容"), el("b", "", summary.value || ""));
      content.append(header);
    }
    content.append(createFileList(files, planInfo));
    const guard = byId("modal-guard");
    guard.replaceChildren();
    if (warning) guard.append(el("div", "modal-warning", warning));
    let check = null;
    if (checkbox) {
      const label = el("label", "modal-confirm");
      check = el("input");
      check.type = "checkbox";
      label.append(check, document.createTextNode(checkbox));
      guard.append(label);
    }
    let typed = null;
    if (requiredText) {
      const label = el("label", "delete-confirm");
      label.append(el("span", "", `输入计划编号 ${requiredText} 以启用删除`));
      typed = el("input");
      typed.type = "text";
      typed.autocomplete = "off";
      typed.spellcheck = false;
      typed.setAttribute("aria-label", "输入完整计划编号确认永久删除");
      label.append(typed);
      guard.append(label);
    }
    guard.classList.toggle("hidden", guard.childElementCount === 0);
    const actionBox = byId("modal-actions");
    actionBox.replaceChildren();
    for (const action of actions || []) {
      const button = el("button", `button ${action.primary ? (action.danger ? "button-danger" : "button-primary") : "button-quiet"}`, action.label);
      button.type = "button";
      const updateEnabled = () => {
        button.disabled = Boolean((action.requiresCheck && check && !check.checked) || (action.requiresText && typed && typed.value.trim() !== requiredText));
      };
      button.addEventListener("click", action.onClick);
      actionBox.append(button);
      if (action.requiresCheck && check) check.addEventListener("change", updateEnabled);
      if (action.requiresText && typed) typed.addEventListener("input", updateEnabled);
      updateEnabled();
    }
    byId("modal-backdrop").classList.remove("hidden");
    byId("modal").scrollTop = 0;
    const close = byId("modal-close");
    close.focus();
  }

  function closeModal() {
    byId("modal-backdrop").classList.add("hidden");
  }

  function showApplyReview(planInfo) {
    const files = planInfo.files || planInfo.items || [];
    const total = files.reduce((sum, file) => sum + Number(file.size || 0), 0);
    openModal({
      eyebrow: "执行前检查",
      title: "确认移入隔离区",
      description: "请检查将要移动的文件。执行时 steward 会校验 SHA-1；文件变更或已不存在时会拒绝操作。",
      icon: "↘",
      warning: "这会把文件移出原路径并放进隔离区，不会删除。之后可从隔离区还原。",
      files,
      planInfo,
      summary: { label: `${planInfo.cluster ? `簇：${planInfo.cluster} · ` : ""}${files.length} 件产物`, value: bytes(total) },
      checkbox: "我已检查文件清单，确认把这些文件移入隔离区。",
      actions: [
        { label: "返回检查", onClick: closeModal },
        { label: "确认移入隔离区", primary: true, danger: true, requiresCheck: true, onClick: async () => {
          closeModal();
          try {
            const response = await post(`/api/plans/${encodeURIComponent(planInfo.id)}/apply`, {});
            showToast(`已将 ${number(response.moved)} 件产物移入隔离区`);
            await getState();
            switchPage("quarantine");
            await scanNow();
          } catch (error) {
            try { await getState(); } catch (_refreshError) { /* Keep the original operation error. */ }
            if (error.message.includes("文件已不存在")) showToast("文件已不存在，列表已更新");
            else showToast(error.message, true);
          }
        } },
      ],
    });
  }

  function showRestoreReview(planInfo) {
    const files = planInfo.files || [];
    openModal({
      eyebrow: "还原前检查",
      title: "把文件放回原路径？",
      description: "steward 会逐份校验隔离副本。若原路径已经存在文件，或哈希不匹配，该项会保留在隔离区。",
      icon: "↶",
      warning: "还原只移动隔离副本，不会覆盖原路径上已有的文件。",
      files,
      planInfo,
      summary: { label: `${files.length} 件待还原`, value: bytes(planInfo.bytes) },
      actions: [
        { label: "暂不还原", onClick: closeModal },
        { label: "确认还原", primary: true, onClick: async () => {
          closeModal();
          try {
            const response = await post(`/api/plans/${encodeURIComponent(planInfo.id)}/restore`, {});
            await getState();
            if (response.failures && response.failures.length) {
              const missing = response.failures.filter((failure) => String(failure[1] || "").includes("不存在")).length;
              if (missing === response.failures.length) showToast("隔离副本已不存在，列表已更新");
              else showToast(`已还原 ${response.restored.length} 件；${response.failures.length} 件未还原`, true);
            } else showToast(`已还原 ${response.restored.length} 件产物`);
            await scanNow();
          } catch (error) {
            try { await getState(); } catch (_refreshError) { /* Keep the original operation error. */ }
            if (error.message.includes("不存在")) showToast("文件已不存在，列表已更新");
            else showToast(error.message, true);
          }
        } },
      ],
    });
  }

  function showDeleteReview(planInfo) {
    const files = planInfo.files && planInfo.files.length ? planInfo.files : (planInfo.recovery_files || []);
    const total = files.reduce((sum, file) => sum + Number(file.size || 0), 0);
    openModal({
      eyebrow: "不可恢复的操作",
      title: "永久删除隔离副本？",
      description: "这会永久删除此计划仍在隔离区中的副本。计划与清单会保留为操作记录，但文件无法再还原。",
      icon: "!",
      warning: "请确认路径和数量。删除仅针对当前计划的隔离副本，不会触碰原路径上的其他文件。",
      files,
      planInfo,
      summary: { label: `${planInfo.id} · ${files.length} 件隔离副本`, value: bytes(total) },
      checkbox: "我已检查清单，理解这些文件删除后无法恢复。",
      requiredText: planInfo.id,
      actions: [
        { label: "保留在隔离区", onClick: closeModal },
        { label: "永久删除", primary: true, danger: true, requiresCheck: true, requiresText: true, onClick: async () => {
          closeModal();
          try {
            const response = await post(`/api/plans/${encodeURIComponent(planInfo.id)}/delete`, { confirm_id: planInfo.id });
            await getState();
            if (response.failures && response.failures.length) showToast(`已永久删除 ${response.deleted.length} 件；${response.failures.length} 件待处理`, true);
            else showToast(`已永久删除 ${response.deleted.length} 件隔离副本`);
          } catch (error) {
            try { await getState(); } catch (_refreshError) { /* Keep the original operation error. */ }
            if (error.message.includes("不存在")) showToast("文件已不存在，列表已更新");
            else showToast(error.message, true);
          }
        } },
      ],
    });
  }

  async function createPlan() {
    const clusters = clusterData().filter((group) => state.selected.has(group.name) && group.clearable > 0).map((group) => group.name);
    if (!clusters.length) return showToast("请先选择一个可清簇", true);
    const button = byId("create-plan-button");
    button.disabled = true;
    try {
      const response = await post("/api/plan", { clusters });
      state.selected.clear();
      await getState();
      const planRow = state.plans.find((item) => item.id === response.plan.id);
      showApplyReview(planRow || { id: response.plan.id, files: response.plan.items });
    } catch (error) {
      showToast(error.message, true);
    } finally {
      button.disabled = false;
      renderArtifacts();
    }
  }

  function populateQuarantineLocations() {
    const select = byId("quarantine-location-filter");
    const current = select.value;
    const scope = byId("quarantine-scope-filter").value;
    const status = byId("quarantine-status-filter").value;
    const options = new Map();
    for (const item of state.plans) {
      if (scope !== "all" && item.scope !== scope) continue;
      if (status === "quarantine" && !["applied", "partially_deleted", "deleting"].includes(item.status)) continue;
      if (status === "planned" && item.status !== "planned") continue;
      if (item.location_key) options.set(item.location_key, item.location_label || item.root || item.location_key);
    }
    select.replaceChildren(el("option", "", "全部位置"));
    select.options[0].value = "all";
    for (const [key, label] of [...options.entries()].sort((a, b) => a[1].localeCompare(b[1], "zh-CN"))) {
      const option = el("option", "", label);
      option.value = key;
      select.append(option);
    }
    select.value = options.has(current) ? current : "all";
    select.disabled = options.size === 0;
  }

  function renderPlans() {
    const target = byId("plan-list");
    target.replaceChildren();
    const activeBytes = state.plans.filter((item) => ["applied", "partially_deleted", "deleting"].includes(item.status)).reduce((sum, item) => sum + Number(item.bytes || 0), 0);
    const activeCount = state.plans.filter((item) => ["applied", "partially_deleted", "deleting"].includes(item.status) && item.quarantine_items > 0).length;
    const pendingCount = state.plans.filter((item) => item.status === "planned" && item.ui_executable).length;
    byId("quarantine-summary").textContent = `${activeCount} 份 · ${bytes(activeBytes)}${pendingCount ? ` · ${pendingCount} 待执行` : ""}`;
    populateQuarantineLocations();
    const allVisible = state.plans.filter((item) => ["planned", "applied", "partially_deleted", "deleting"].includes(item.status) && item.quarantine_items > 0);
    const scope = byId("quarantine-scope-filter").value;
    const status = byId("quarantine-status-filter").value;
    const location = byId("quarantine-location-filter").value;
    const query = byId("quarantine-search").value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
    const visible = allVisible.filter((item) => {
      if (scope !== "all" && item.scope !== scope) return false;
      if (status === "quarantine" && !["applied", "partially_deleted", "deleting"].includes(item.status)) return false;
      if (status === "planned" && item.status !== "planned") return false;
      if (location !== "all" && item.location_key !== location) return false;
      if (!query.length) return true;
      const files = (item.files || []).map((file) => file.path || file.name || "").join(" ");
      const haystack = [item.id, item.root, item.cluster, item.agent, item.session, item.scope_label, item.location_label, files].join(" ").toLocaleLowerCase();
      return query.every((word) => haystack.includes(word));
    });
    const hasAny = allVisible.length > 0;
    byId("quarantine-empty").classList.toggle("hidden", hasAny);
    byId("quarantine-filter-empty").classList.toggle("hidden", !hasAny || visible.length > 0);
    target.classList.toggle("hidden", visible.length === 0);
    byId("clear-quarantine-filters").classList.toggle("hidden", !byId("quarantine-search").value && scope === "all" && status === "all" && location === "all");
    for (const item of visible) target.append(makePlanCard(item));
  }

  function makePlanCard(item) {
    const card = el("article", "plan-card");
    const head = el("div", "plan-card-head");
    const identity = el("div", "plan-id");
    const planIcon = item.status === "applied" || item.status === "partially_deleted" ? "↘" : item.status === "planned" ? "◷" : item.status === "restored" ? "↶" : item.status === "deleted" ? "×" : "·";
    identity.append(el("span", "plan-icon", planIcon));
    const name = el("div");
    name.append(el("strong", "", item.id), el("small", "", `${item.created ? dateText(item.created) : "时间未知"}${item.location_label ? ` · ${item.location_label}` : item.root ? ` · ${item.root}` : ""}`));
    identity.append(name);
    head.append(identity);
    const statusLabel = item.status === "planned" ? (item.ui_executable ? "待确认执行" : "需重新检查") : ["applied", "partially_deleted"].includes(item.status) ? "隔离中 · 可还原" : item.status === "deleting" ? "删除状态待核对" : item.status === "deleted" ? "已永久删除" : item.status === "empty" ? "隔离区已空" : "已还原";
    head.append(el("span", `plan-state ${item.status}`, statusLabel));
    card.append(head);
    const body = el("div", "plan-card-body");
    const stats = el("div", "plan-stats");
    const sizeLabel = item.status === "planned" ? "计划" : ["applied", "partially_deleted", "deleting"].includes(item.status) ? "隔离中" : item.status === "deleted" ? "已删除" : "隔离区";
    const shownBytes = item.status === "deleted" ? item.deleted_bytes : item.bytes;
    stats.append(el("span", "", `${number(item.items)} 件`), el("span", "", `${bytes(shownBytes)} ${sizeLabel}`));
    if (item.cluster) stats.append(el("span", "", `簇：${item.cluster}`));
    body.append(stats);
    const actions = el("div", "plan-actions");
    if (item.status === "planned") {
      if (item.ui_executable) {
        const button = el("button", "button button-primary", "检查并执行");
        button.type = "button";
        button.addEventListener("click", () => showApplyReview(item));
        actions.append(button);
      } else {
        actions.append(el("span", "plan-block-reason", item.ui_block_reason || "计划信息不足，请重新扫描并按簇起草。"));
      }
    } else if (["applied", "partially_deleted"].includes(item.status) && item.quarantine_items > 0) {
      const button = el("button", "button button-secondary", "查看文件");
      button.type = "button";
      actions.append(button);
      const restoreButton = el("button", "button button-secondary", "还原文件");
      restoreButton.type = "button";
      restoreButton.addEventListener("click", () => showRestoreReview(item));
      actions.append(restoreButton);
      const deleteButton = el("button", "button button-danger", "永久删除");
      deleteButton.type = "button";
      deleteButton.addEventListener("click", () => showDeleteReview(item));
      actions.append(deleteButton);
    } else if (item.status === "deleting") {
      const button = el("button", "button button-danger", "核对删除状态");
      button.type = "button";
      button.addEventListener("click", () => showDeleteReview(item));
      actions.append(button);
    } else if (item.status === "restored") {
      actions.append(el("span", "", "原件已回到原路径"));
    } else if (item.status === "empty") {
      actions.append(el("span", "", "隔离副本已不在此计划中"));
    } else if (item.status === "deleted") {
      actions.append(el("span", "", "隔离副本已永久删除，无法还原"));
    } else if (item.status === "partially_deleted") {
      actions.append(el("span", "", "已删除的副本无法还原"));
    }
    body.append(actions);
    card.append(body);
    if (["applied", "partially_deleted"].includes(item.status) && item.files && item.files.length) {
      const files = el("div", "plan-file-list");
      files.classList.add("hidden");
      for (const file of item.files || []) {
        const row = el("div", "plan-file-row");
        const details = el("div", "plan-file-details");
        details.append(el("code", "", file.path || file.name), el("span", "", bytes(file.size)));
        row.append(details);
        if (file.index != null && item.id && Number.isInteger(Number(file.index))) {
          const reveal = el("button", "button button-quiet button-small", file.quarantine_path ? "定位隔离副本" : "定位原文件");
          reveal.type = "button";
          reveal.addEventListener("click", () => revealFile({
            location: file.quarantine_path ? "quarantine" : "planned",
            plan_id: item.id,
            index: file.index,
          }));
          row.append(reveal);
        }
        files.append(row);
      }
      card.querySelector(".plan-card-body").append(files);
      const toggle = [...card.querySelectorAll(".plan-actions button")].find((button) => button.textContent === "查看文件");
      if (toggle) toggle.addEventListener("click", () => files.classList.toggle("hidden"));
    }
    return card;
  }

  function setScope(scope) {
    state.scope = scope;
    document.querySelectorAll(".scope-option").forEach((button) => button.classList.toggle("active", button.dataset.scope === scope));
    byId("workspace-field").classList.toggle("hidden", scope !== "workspace");
    byId("agent-field").classList.toggle("hidden", scope === "workspace");
    byId("session-field").classList.toggle("hidden", scope !== "session");
  }

  function initialize() {
    document.querySelector(".brand").addEventListener("click", (event) => { event.preventDefault(); switchPage("overview"); });
    document.querySelectorAll(".nav-item").forEach((button) => button.addEventListener("click", () => switchPage(button.dataset.page)));
    document.querySelectorAll("[data-go]").forEach((button) => button.addEventListener("click", () => switchPage(button.dataset.go)));
    document.querySelectorAll(".scope-option").forEach((button) => button.addEventListener("click", () => setScope(button.dataset.scope)));
    byId("scan-button").addEventListener("click", scanNow);
    byId("refresh-button").addEventListener("click", async () => {
      try { await getState(); showToast("页面数据已刷新"); } catch (error) { showToast(error.message, true); }
    });
    byId("artifact-search").addEventListener("input", () => { state.artifactPage = 0; renderArtifacts(); });
    byId("verdict-filter").addEventListener("change", () => { state.artifactPage = 0; renderArtifacts(); });
    byId("injection-filter").addEventListener("change", () => { state.artifactPage = 0; renderArtifacts(); });
    byId("clear-filters").addEventListener("click", () => {
      byId("artifact-search").value = "";
      byId("verdict-filter").value = "all";
      byId("injection-filter").value = "all";
      state.artifactPage = 0;
      renderArtifacts();
    });
    byId("quarantine-search").addEventListener("input", renderPlans);
    byId("quarantine-scope-filter").addEventListener("change", renderPlans);
    byId("quarantine-status-filter").addEventListener("change", renderPlans);
    byId("quarantine-location-filter").addEventListener("change", renderPlans);
    byId("clear-quarantine-filters").addEventListener("click", () => {
      byId("quarantine-search").value = "";
      byId("quarantine-scope-filter").value = "all";
      byId("quarantine-status-filter").value = "all";
      byId("quarantine-location-filter").value = "all";
      renderPlans();
    });
    byId("previous-page").addEventListener("click", () => { state.artifactPage = Math.max(0, state.artifactPage - 1); renderArtifacts(); });
    byId("next-page").addEventListener("click", () => { state.artifactPage += 1; renderArtifacts(); });
    byId("create-plan-button").addEventListener("click", createPlan);
    byId("clear-selection").addEventListener("click", () => { state.selected.clear(); renderArtifacts(); });
    byId("modal-close").addEventListener("click", closeModal);
    byId("modal-backdrop").addEventListener("click", (event) => { if (event.target === byId("modal-backdrop")) closeModal(); });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeModal(); });
    window.addEventListener("focus", () => {
      if (state.page === "quarantine") getState().catch((error) => showToast(error.message, true));
    });
    getState().then((data) => {
      if (!data.result) scanNow();
    }).catch((error) => {
      setScanFeedback(error.message, true);
      showToast(error.message, true);
    });
  }

  initialize();
})();
