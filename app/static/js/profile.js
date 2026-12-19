(() => {
  const banner = document.getElementById("status-banner");
  const uploadForm = document.getElementById("upload-form");
  const uploadBtn = document.getElementById("upload-btn");
  const resumeInput = document.getElementById("resume-file");
  const resumeList = document.getElementById("resume-list");
  const rawPreview = document.getElementById("raw-text-preview");
  const profileForm = document.getElementById("profile-form");

  function showBanner(message, isError = false) {
    banner.textContent = message;
    banner.className = isError
      ? "mb-5 rounded-xl px-4 py-3 text-sm font-medium border bg-rose-50 border-rose-200 text-rose-800"
      : "mb-5 rounded-xl px-4 py-3 text-sm font-medium border bg-emerald-50 border-emerald-200 text-emerald-800";
  }

  function csvToList(value) {
    return value
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }

  function populateProfile(profile) {
    document.getElementById("full_name").value = profile.full_name || "";
    document.getElementById("phone").value = profile.phone || "";
    document.getElementById("location").value = profile.location || "";
    document.getElementById("summary").value = profile.summary || "";
    document.getElementById("skills").value = (profile.skills_json || []).join(", ");

    document.getElementById("education_json").value = JSON.stringify(profile.education_json || [], null, 2);
    document.getElementById("experience_json").value = JSON.stringify(profile.experience_json || [], null, 2);
    document.getElementById("projects_json").value = JSON.stringify(profile.projects_json || [], null, 2);

    document.getElementById("target_roles").value = (profile.target_roles_json || []).join(", ");
    document.getElementById("preferred_locations").value = (profile.preferred_locations_json || []).join(", ");
    document.getElementById("expected_salary_min").value = profile.expected_salary_min ?? "";
    document.getElementById("expected_salary_max").value = profile.expected_salary_max ?? "";
    document.getElementById("experience_level").value = profile.experience_level || "entry";
    document.getElementById("employment_type").value = profile.employment_type || "full_time";
    document.getElementById("min_match_score").value = profile.min_match_score ?? 70;

    if (profile.active_resume && profile.active_resume.raw_text_preview) {
      rawPreview.textContent = profile.active_resume.raw_text_preview;
    }
  }

  async function loadResumes() {
    const res = await fetch("/api/profile/resumes");
    if (!res.ok) return;
    const resumes = await res.json();
    resumeList.replaceChildren();
    if (!resumes.length) {
      const li = document.createElement("li");
      li.className = "text-slate-400";
      li.textContent = "No resumes uploaded yet.";
      resumeList.appendChild(li);
      return;
    }
    for (const r of resumes) {
      const li = document.createElement("li");
      li.className = "flex items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2";
      const meta = document.createElement("div");
      const name = document.createElement("span");
      name.className = "font-medium text-slate-800 block truncate max-w-[170px]";
      name.textContent = r.original_filename;
      const sub = document.createElement("span");
      sub.className = "text-[11px] text-slate-500";
      sub.textContent = `${r.file_type.toUpperCase()} · ${r.is_active ? "Active" : "Archived"}`;
      meta.appendChild(name);
      meta.appendChild(sub);

      const dl = document.createElement("a");
      dl.href = `/api/profile/resumes/${encodeURIComponent(r.id)}/download`;
      dl.className = "text-xs font-semibold text-indigo-600 hover:text-indigo-700 shrink-0";
      dl.textContent = "Download";

      li.appendChild(meta);
      li.appendChild(dl);
      resumeList.appendChild(li);
    }
  }

  async function loadProfile() {
    const res = await fetch("/api/profile");
    if (!res.ok) {
      showBanner("Failed to load profile.", true);
      return;
    }
    const profile = await res.json();
    populateProfile(profile);
    await loadResumes();
  }

  uploadForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = resumeInput.files[0];
    if (!file) return;

    const formData = new FormData();
    formData.append("file", file);
    uploadBtn.disabled = true;
    uploadBtn.textContent = "Extracting...";

    try {
      const res = await fetch("/api/profile/resume", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showBanner(data.detail || "Resume upload failed.", true);
        return;
      }
      populateProfile(data.profile);
      await loadResumes();
      showBanner(data.message);
      resumeInput.value = "";
    } finally {
      uploadBtn.disabled = false;
      uploadBtn.textContent = "Upload & Extract Locally";
    }
  });

  profileForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    let education, experience, projects;
    try {
      education = JSON.parse(document.getElementById("education_json").value || "[]");
      experience = JSON.parse(document.getElementById("experience_json").value || "[]");
      projects = JSON.parse(document.getElementById("projects_json").value || "[]");
    } catch {
      showBanner("Education, Experience, and Projects must be valid JSON arrays.", true);
      return;
    }

    const minSal = document.getElementById("expected_salary_min").value;
    const maxSal = document.getElementById("expected_salary_max").value;

    const payload = {
      full_name: document.getElementById("full_name").value.trim(),
      phone: document.getElementById("phone").value.trim(),
      location: document.getElementById("location").value.trim(),
      summary: document.getElementById("summary").value.trim(),
      skills_json: csvToList(document.getElementById("skills").value),
      education_json: education,
      experience_json: experience,
      projects_json: projects,
      target_roles_json: csvToList(document.getElementById("target_roles").value),
      preferred_locations_json: csvToList(document.getElementById("preferred_locations").value),
      expected_salary_min: minSal === "" ? null : Number(minSal),
      expected_salary_max: maxSal === "" ? null : Number(maxSal),
      experience_level: document.getElementById("experience_level").value,
      employment_type: document.getElementById("employment_type").value,
      min_match_score: Number(document.getElementById("min_match_score").value || 70),
    };

    const res = await fetch("/api/profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      showBanner(data.detail || "Could not save profile.", true);
      return;
    }
    populateProfile(data);
    showBanner("Profile and job preferences saved.");
  });

  loadProfile();
})();
