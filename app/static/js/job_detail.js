(() => {
  const section = document.getElementById("tailored-section");
  if (!section) return;
  const jobId = section.dataset.jobId;
  const btn = document.getElementById("tailor-btn");
  const banner = document.getElementById("tailor-banner");
  const list = document.getElementById("artifacts-list");

  function showBanner(msg, isError = false) {
    banner.textContent = msg;
    banner.className = isError
      ? "mb-3 rounded-lg px-3 py-2 text-xs border bg-rose-50 border-rose-200 text-rose-700"
      : "mb-3 rounded-lg px-3 py-2 text-xs border bg-emerald-50 border-emerald-200 text-emerald-700";
  }

  function renderArtifacts(items) {
    list.replaceChildren();
    if (!items.length) {
      const p = document.createElement("p");
      p.className = "text-slate-400";
      p.textContent = "No tailored documents generated yet.";
      list.appendChild(p);
      return;
    }

    for (const a of items) {
      const card = document.createElement("div");
      card.className = "rounded-lg border border-slate-200 p-3 space-y-2 bg-slate-50";

      const header = document.createElement("div");
      header.className = "flex items-center justify-between";
      const ver = document.createElement("span");
      ver.className = "font-semibold text-slate-900";
      ver.textContent = `Version ${a.version}`;
      const hash = document.createElement("span");
      hash.className = "font-mono text-[10px] text-slate-500";
      hash.textContent = `#${a.artifact_hash.slice(0, 10)}`;
      header.appendChild(ver);
      header.appendChild(hash);
      card.appendChild(header);

      const diff = a.tailoring_diff_json || {};
      const prioritized = diff.prioritized_skills || [];
      if (prioritized.length) {
        const p = document.createElement("p");
        p.className = "text-[11px] text-emerald-700";
        p.textContent = `Highlighted: ${prioritized.join(", ")}`;
        card.appendChild(p);
      }
      const unverified = diff.unverified_missing_keywords || [];
      if (unverified.length) {
        const p = document.createElement("p");
        p.className = "text-[11px] text-amber-700";
        p.textContent = `Not added (absent from profile): ${unverified.join(", ")}`;
        card.appendChild(p);
      }

      const links = document.createElement("div");
      links.className = "flex flex-wrap gap-2 pt-1";
      for (const [label, url] of [
        ["Resume DOCX", a.resume_docx_url],
        ["Resume PDF", a.resume_pdf_url],
        ["Cover Letter PDF", a.cover_letter_pdf_url],
      ]) {
        const link = document.createElement("a");
        link.href = url;
        link.className = "px-2 py-1 rounded bg-white border border-slate-300 text-indigo-600 font-semibold hover:bg-indigo-50";
        link.textContent = label;
        links.appendChild(link);
      }
      card.appendChild(links);

      const details = document.createElement("details");
      details.className = "pt-1";
      const summary = document.createElement("summary");
      summary.className = "cursor-pointer text-[11px] font-medium text-slate-600 hover:text-slate-900";
      summary.textContent = "Preview Cover Letter";
      const pre = document.createElement("pre");
      pre.className = "mt-2 p-2 rounded bg-white border border-slate-200 text-[11px] text-slate-700 whitespace-pre-wrap max-h-48 overflow-auto";
      pre.textContent = a.cover_letter_text;
      details.appendChild(summary);
      details.appendChild(pre);
      card.appendChild(details);

      list.appendChild(card);
    }
  }

  async function loadArtifacts() {
    const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/artifacts`);
    if (!res.ok) return;
    renderArtifacts(await res.json());
  }

  btn.addEventListener("click", async () => {
    btn.disabled = true;
    btn.textContent = "Generating...";
    try {
      const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/tailor`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        showBanner(data.detail || "Generation failed.", true);
        return;
      }
      showBanner(`Generated Version ${data.version} (zero unverified skills fabricated).`);
      await loadArtifacts();
    } finally {
      btn.disabled = false;
      btn.textContent = "Generate Tailored Resume & Cover Letter";
    }
  });

  const approvalBtn = document.getElementById("request-approval-btn");
  if (approvalBtn) {
    approvalBtn.addEventListener("click", async () => {
      approvalBtn.disabled = true;
      approvalBtn.textContent = "Sending...";
      try {
        const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/request-approval`, { method: "POST" });
        const data = await res.json();
        if (!res.ok) {
          showBanner(data.detail || "Could not send approval request.", true);
          return;
        }
        showBanner(`Approval request #${data.id} queued (status: ${data.status}, snapshot #${data.snapshot_hash}).`);
      } finally {
        approvalBtn.disabled = false;
        approvalBtn.textContent = "Send Approval Request Email";
      }
    });
  }

  const submitBtn = document.getElementById("submit-app-btn");
  if (submitBtn) {
    submitBtn.addEventListener("click", async () => {
      submitBtn.disabled = true;
      submitBtn.textContent = "Submitting...";
      try {
        const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/submit`, { method: "POST" });
        const data = await res.json();
        if (!res.ok) {
          showBanner(data.detail || "Submission blocked.", true);
          return;
        }
        const detail = data.confirmation_id
          ? `Confirmation ID: ${data.confirmation_id}`
          : data.error_message || "Check job status.";
        showBanner(`Submission status: ${data.status}. ${detail}`, data.status !== "APPLIED");
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Submit Approved Application";
      }
    });
  }

  loadArtifacts();
})();
