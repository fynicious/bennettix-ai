const state = {
  overview: null,
};

function badgeClass(decision) {
  if (decision === "SEND_TO_USER" || (decision || "").includes("Send to user")) return "badge-send";
  if (decision === "HUMAN_CHECK" || (decision || "").includes("Human check")) return "badge-human";
  return "badge-block";
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function fetchOverview() {
  const res = await fetch("/api/overview");
  state.overview = await res.json();
  renderAll();
}

function renderAll() {
  const { system_prompt, notices, escalations, metrics } = state.overview;
  renderMetrics(metrics);
  renderPrompt(system_prompt);
  renderNotices(notices);
  renderEscalations(escalations);
}

function renderMetrics(m) {
  document.getElementById("kpi-verified").textContent = `${m.verified_share_percent}%`;
  document.getElementById("kpi-time").textContent = `${m.avg_response_ms} ms`;
  document.getElementById("kpi-pending").textContent = `${m.pending_escalations} pending`;

  const cards = [
    { label: "Verified Matching Notice Share", val: `${m.verified_share_percent}%` },
    { label: "Avg Time to Find Answer", val: `${m.avg_response_ms} ms` },
    { label: "Total Student Queries", val: m.total_queries },
    { label: "✅ Sent to User", val: m.sent_to_user },
    { label: "🧑 Human Check Escalations", val: m.human_check },
    { label: "⛔ Blocked by Guardrails", val: m.blocked },
  ];
  document.getElementById("metrics-cards").innerHTML = cards
    .map(
      (c) => `
    <div class="metric-box">
      <div class="label">${escapeHtml(c.label)}</div>
      <div class="val">${escapeHtml(c.val)}</div>
    </div>`
    )
    .join("");
}

function renderPrompt(prompt) {
  const entries = [
    ["Role", prompt.role],
    ["Task", prompt.task],
    ["Context", prompt.context],
    ["Limits", prompt.limits],
    ["Output Format", prompt.output_format],
  ];
  document.getElementById("prompt-spec").innerHTML = entries
    .map(([k, v]) => `<dt>${escapeHtml(k)}</dt><dd>${escapeHtml(v)}</dd>`)
    .join("");
}

function renderNotices(notices) {
  document.getElementById("notices-count").textContent = `${notices.length} total`;
  document.getElementById("notices-list").innerHTML = notices
    .map(
      (n) => `
    <div class="item-card ${n.status === "archived" ? "archived" : ""}">
      <div class="item-meta">
        <span><strong>${escapeHtml(n.id)}</strong> • ${escapeHtml(n.type.toUpperCase())} • ${escapeHtml(n.date)}</span>
        <button class="btn-secondary" onclick="toggleNotice('${escapeHtml(n.id)}')">
          ${n.status === "approved" ? "Archive" : "Approve"}
        </button>
      </div>
      <strong>${escapeHtml(n.title)}</strong>
      <p style="margin:6px 0 4px; font-size:0.88rem;">${escapeHtml(n.content)}</p>
      <div class="muted" style="font-size:0.78rem;">Dept: ${escapeHtml(n.department)} • Status: <strong>${escapeHtml(n.status)}</strong></div>
    </div>`
    )
    .join("");
}

function renderEscalations(escalations) {
  const el = document.getElementById("escalations-list");
  if (!escalations.length) {
    el.innerHTML = `<div class="empty-state">No escalations in queue.</div>`;
    return;
  }
  el.innerHTML = escalations
    .map(
      (e) => `
    <div class="item-card">
      <div class="item-meta">
        <span><strong>${escapeHtml(e.id)}</strong> • ${escapeHtml(e.created_at)}</span>
        <span class="badge ${e.status === "resolved" ? "badge-send" : "badge-human"}">
          ${e.status === "resolved" ? "Resolved" : "Pending Staff"}
        </span>
      </div>
      <strong>${escapeHtml(e.question)}</strong>
      <p class="muted" style="margin:4px 0 8px; font-size:0.84rem;">Reason: ${escapeHtml(e.reason)}</p>
      ${
        e.status === "resolved"
          ? `<div class="source-box"><strong>Staff Answer:</strong> ${escapeHtml(e.resolved_answer)}</div>`
          : `
        <div class="form-stack">
          <input id="ans-${escapeHtml(e.id)}" type="text" placeholder="Enter verified staff answer..." />
          <button class="btn-primary" onclick="resolveEscalation('${escapeHtml(e.id)}')">Resolve &amp; Publish as FAQ</button>
        </div>`
      }
    </div>`
    )
    .join("");
}

function renderAnswer(res) {
  const piiNote =
    res.redactions && res.redactions.length
      ? `<div class="muted" style="font-size:0.8rem; margin-top:6px;">🔒 Privacy safeguard: redacted ${escapeHtml(res.redactions.join(", "))} before logging.</div>`
      : "";

  const sourceBlock = res.source_title
    ? `<div class="source-box">
        <strong>Source Notice:</strong> ${escapeHtml(res.source_title)} (${escapeHtml(res.source_id)})<br/>
        <strong>Notice Date:</strong> ${escapeHtml(res.source_date)}
      </div>`
    : `<div class="source-box">
        <strong>Office Contact:</strong> ${escapeHtml(res.office_contact)}
      </div>`;

  const escNote = res.escalation_id
    ? `<div class="muted" style="font-size:0.82rem; margin-top:6px;">Escalation Ticket: <strong>${escapeHtml(res.escalation_id)}</strong> added to Office Staff queue.</div>`
    : "";

  document.getElementById("answer-area").innerHTML = `
    <div class="answer-card ${escapeHtml(res.decision)}">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:8px;">
        <span class="badge ${badgeClass(res.decision)}">${escapeHtml(res.decision_label)}</span>
        <span class="muted" style="font-size:0.8rem;">${escapeHtml(res.response_time_ms)} ms</span>
      </div>
      <div style="font-size:0.98rem;"><strong>Answer:</strong> ${escapeHtml(res.short_answer)}</div>
      ${sourceBlock}
      ${escNote}
      ${piiNote}
      <div class="muted" style="font-size:0.8rem; margin-top:8px;">Guardrail check: ${escapeHtml(res.reason)}</div>
    </div>`;
}

async function askQuestion(question) {
  const res = await fetch("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  const data = await res.json();
  if (data.result) {
    renderAnswer(data.result);
    state.overview.metrics = data.metrics;
    state.overview.escalations = data.escalations;
    renderMetrics(data.metrics);
    renderEscalations(data.escalations);
  }
}

window.toggleNotice = async (id) => {
  const res = await fetch("/api/notices/toggle", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id }),
  });
  const data = await res.json();
  state.overview.notices = data.notices;
  state.overview.metrics = data.metrics;
  renderNotices(data.notices);
  renderMetrics(data.metrics);
};

window.resolveEscalation = async (id) => {
  const input = document.getElementById(`ans-${id}`);
  const resolved_answer = input ? input.value.trim() : "";
  if (!resolved_answer) return alert("Please enter a verified staff answer first.");

  const res = await fetch("/api/escalations/resolve", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, resolved_answer, publish_faq: true }),
  });
  const data = await res.json();
  state.overview.escalations = data.escalations;
  state.overview.notices = data.notices;
  state.overview.metrics = data.metrics;
  renderAll();
};

async function runTestCases() {
  const res = await fetch("/api/test-cases");
  const data = await res.json();
  document.getElementById("test-cases-list").innerHTML = data.results
    .map(
      (tc) => `
    <div class="item-card">
      <div class="item-meta">
        <span><strong>${escapeHtml(tc.id)}</strong> • Expected: ${escapeHtml(tc.expected)}</span>
        <span class="badge ${tc.passed ? "badge-send" : "badge-block"}">
          ${tc.passed ? "PASS" : "FAIL"} (${escapeHtml(tc.actual)})
        </span>
      </div>
      <strong>${escapeHtml(tc.name)}</strong>
      <p class="muted" style="margin:4px 0 0; font-size:0.84rem;">${escapeHtml(tc.details)}</p>
    </div>`
    )
    .join("");
}

// Event listeners
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    if (btn.dataset.tab === "management") runTestCases();
  });
});

document.getElementById("ask-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = document.getElementById("question-input").value.trim();
  if (q) askQuestion(q);
});

document.querySelectorAll(".chip[data-q]").forEach((chip) => {
  chip.addEventListener("click", () => {
    document.getElementById("question-input").value = chip.dataset.q;
    askQuestion(chip.dataset.q);
  });
});

document.getElementById("notice-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    title: document.getElementById("notice-title").value,
    date: document.getElementById("notice-date").value,
    type: document.getElementById("notice-type").value,
    department: document.getElementById("notice-dept").value,
    keywords: document.getElementById("notice-keywords").value,
    content: document.getElementById("notice-content").value,
  };
  const res = await fetch("/api/notices", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (res.ok) {
    state.overview.notices = data.notices;
    state.overview.metrics = data.metrics;
    renderAll();
    document.getElementById("notice-feedback").textContent = `Published ${data.notice.id} (${data.notice.date}).`;
    e.target.reset();
    document.getElementById("notice-date").value = "2026-12-02";
  }
});

document.getElementById("rerun-tests-btn").addEventListener("click", runTestCases);

document.querySelectorAll(".sim-chip").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.getElementById("verify-input").value = btn.dataset.reply;
  });
});

document.getElementById("verify-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const reply = document.getElementById("verify-input").value;
  const res = await fetch("/api/verify-reply", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reply }),
  });
  const data = await res.json();
  const v = data.verification;
  document.getElementById("verify-output").innerHTML = `
    <span class="badge ${badgeClass(v.decision)}">${escapeHtml(v.decision_label)}</span>
    <span style="margin-left:8px;">${escapeHtml(v.reason)}</span>`;
});

fetchOverview();
runTestCases();
