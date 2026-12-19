(() => {
  const STATE_STYLES = {
    DISCOVERED: "bg-slate-100 text-slate-700 border-slate-200",
    SHORTLISTED: "bg-sky-50 text-sky-700 border-sky-200",
    RESUME_GENERATED: "bg-indigo-50 text-indigo-700 border-indigo-200",
    PENDING_APPROVAL: "bg-amber-50 text-amber-800 border-amber-200",
    APPROVED: "bg-teal-50 text-teal-800 border-teal-200",
    REJECTED: "bg-slate-200 text-slate-600 border-slate-300",
    SUBMITTING: "bg-blue-50 text-blue-700 border-blue-200",
    APPLIED: "bg-emerald-50 text-emerald-700 border-emerald-200",
    MANUAL_ACTION_REQUIRED: "bg-orange-50 text-orange-800 border-orange-200",
    FAILED: "bg-rose-50 text-rose-700 border-rose-200",
  };

  const els = {
    statTotal: document.getElementById("stat-total"),
    statPending: document.getElementById("stat-pending"),
    statApplied: document.getElementById("stat-applied"),
    statManual: document.getElementById("stat-manual"),
    statFailed: document.getElementById("stat-failed"),
    search: document.getElementById("search-input"),
    state: document.getElementById("state-filter"),
    minScore: document.getElementById("min-score"),
    sort: document.getElementById("sort-select"),
    eligibleOnly: document.getElementById("eligible-only"),
    tbody: document.getElementById("jobs-tbody"),
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  async function loadStats() {
    const res = await fetch("/api/stats");
    if (!res.ok) return;
    const data = await res.json();
    els.statTotal.textContent = data.total_jobs;
    els.statPending.textContent = data.pending_approval;
    els.statApplied.textContent = data.applied;
    els.statManual.textContent = data.manual_action_required;
    els.statFailed.textContent = data.failed;
  }

  function renderRows(jobs) {
    els.tbody.replaceChildren();
    if (!jobs.length) {
      const tr = el("tr");
      const td = el("td", "px-4 py-10 text-center text-slate-400", "No jobs match the current filters.");
      td.colSpan = 6;
      tr.appendChild(td);
      els.tbody.appendChild(tr);
      return;
    }

    for (const job of jobs) {
      const tr = el("tr", "hover:bg-slate-50 transition-colors");

      // Role & Company (safe textContent only — no raw innerHTML)
      const roleTd = el("td", "px-4 py-3");
      const titleLink = el("a", "font-semibold text-slate-900 hover:text-indigo-600 block", job.title);
      titleLink.href = `/jobs/${encodeURIComponent(job.id)}`;
      roleTd.appendChild(titleLink);
      roleTd.appendChild(el("span", "text-xs text-slate-500", job.company));
      if (job.error_message) {
        roleTd.appendChild(el("p", "text-xs text-rose-600 mt-1", job.error_message));
      }
      tr.appendChild(roleTd);

      // Location
      tr.appendChild(el("td", "px-4 py-3 text-slate-600 text-xs", job.location));

      // Match Score
      const scoreTd = el("td", "px-4 py-3");
      if (job.score_total === null || job.score_total === undefined) {
        scoreTd.appendChild(el("span", "text-xs text-slate-400", "Pending"));
      } else {
        const scoreClass =
          job.score_total >= 80
            ? "text-emerald-700 bg-emerald-50 border-emerald-200"
            : job.score_total >= 70
            ? "text-indigo-700 bg-indigo-50 border-indigo-200"
            : "text-slate-600 bg-slate-100 border-slate-200";
        scoreTd.appendChild(
          el("span", `inline-flex px-2 py-0.5 rounded-full text-xs font-semibold border ${scoreClass}`, `${job.score_total}/100`)
        );
      }
      tr.appendChild(scoreTd);

      // Eligibility
      const eligTd = el("td", "px-4 py-3 text-xs");
      if (job.eligibility_passed === true) {
        eligTd.appendChild(el("span", "text-emerald-700 font-medium", "Eligible"));
      } else if (job.eligibility_passed === false) {
        eligTd.appendChild(el("span", "text-rose-700 font-medium", "Ineligible"));
      } else {
        eligTd.appendChild(el("span", "text-slate-400", "—"));
      }
      tr.appendChild(eligTd);

      // State badge
      const stateTd = el("td", "px-4 py-3");
      const badgeStyle = STATE_STYLES[job.state] || "bg-slate-100 text-slate-700 border-slate-200";
      stateTd.appendChild(
        el("span", `inline-flex px-2 py-0.5 rounded-full text-[11px] font-semibold border ${badgeStyle}`, job.state.replaceAll("_", " "))
      );
      tr.appendChild(stateTd);

      // Action link
      const actionTd = el("td", "px-4 py-3 text-right");
      const viewLink = el("a", "text-xs font-semibold text-indigo-600 hover:text-indigo-700", "View");
      viewLink.href = `/jobs/${encodeURIComponent(job.id)}`;
      actionTd.appendChild(viewLink);
      tr.appendChild(actionTd);

      els.tbody.appendChild(tr);
    }
  }

  async function loadJobs() {
    const params = new URLSearchParams();
    if (els.search.value.trim()) params.set("q", els.search.value.trim());
    if (els.state.value) params.set("state", els.state.value);
    if (els.minScore.value !== "") params.set("min_score", els.minScore.value);
    if (els.sort.value) params.set("sort", els.sort.value);
    if (els.eligibleOnly.checked) params.set("eligible_only", "true");

    const res = await fetch(`/api/jobs?${params.toString()}`);
    if (!res.ok) {
      els.tbody.replaceChildren();
      const tr = el("tr");
      const td = el("td", "px-4 py-8 text-center text-rose-600", "Failed to load jobs.");
      td.colSpan = 6;
      tr.appendChild(td);
      els.tbody.appendChild(tr);
      return;
    }
    const jobs = await res.json();
    renderRows(jobs);
  }

  let debounceTimer;
  function scheduleReload() {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(loadJobs, 150);
  }

  const discoveryBanner = document.getElementById("discovery-banner");
  const runDiscoveryBtn = document.getElementById("run-discovery-btn");
  const rematchBtn = document.getElementById("rematch-btn");

  function showBanner(msg, isError = false) {
    if (!discoveryBanner) return;
    discoveryBanner.textContent = msg;
    discoveryBanner.className = isError
      ? "mb-5 rounded-xl px-4 py-3 text-sm font-medium border bg-rose-50 border-rose-200 text-rose-800"
      : "mb-5 rounded-xl px-4 py-3 text-sm font-medium border bg-emerald-50 border-emerald-200 text-emerald-800";
  }

  if (runDiscoveryBtn) {
    runDiscoveryBtn.addEventListener("click", async () => {
      runDiscoveryBtn.disabled = true;
      runDiscoveryBtn.textContent = "Discovering...";
      try {
        const res = await fetch("/api/discovery/run", { method: "POST" });
        const data = await res.json();
        if (!res.ok) {
          showBanner(data.detail || "Discovery failed.", true);
          return;
        }
        const d = data.discovery;
        const m = data.matching;
        showBanner(
          `Discovery (${d.provider}): ${d.inserted} new, ${d.duplicates_skipped} duplicate(s) skipped, ${d.expired_skipped} expired skipped. Matched ${m.evaluated} job(s), shortlisted ${m.shortlisted}.`
        );
        await loadStats();
        await loadJobs();
      } finally {
        runDiscoveryBtn.disabled = false;
        runDiscoveryBtn.textContent = "Run Discovery";
      }
    });
  }

  if (rematchBtn) {
    rematchBtn.addEventListener("click", async () => {
      rematchBtn.disabled = true;
      rematchBtn.textContent = "Scoring...";
      try {
        const res = await fetch("/api/jobs/match-all", { method: "POST" });
        const m = await res.json();
        if (!res.ok) {
          showBanner(m.detail || "Re-scoring failed.", true);
          return;
        }
        showBanner(
          `Re-scored ${m.evaluated} job(s) against your profile (min score ${m.min_match_score}). Shortlisted ${m.shortlisted}.`
        );
        await loadStats();
        await loadJobs();
      } finally {
        rematchBtn.disabled = false;
        rematchBtn.textContent = "Re-score Matches";
      }
    });
  }

  els.search.addEventListener("input", scheduleReload);
  els.state.addEventListener("change", loadJobs);
  els.minScore.addEventListener("input", scheduleReload);
  els.sort.addEventListener("change", loadJobs);
  els.eligibleOnly.addEventListener("change", loadJobs);

  loadStats();
  loadJobs();
})();
