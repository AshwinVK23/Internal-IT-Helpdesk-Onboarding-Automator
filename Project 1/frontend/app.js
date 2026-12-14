const TOKEN_KEY = "helpdesk_token";

const state = {
  user: null,
  activeTab: "my-tickets",
  auditOffset: 0,
  auditLimit: 20,
  auditTotal: 0,
};

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function getToken() {
  return localStorage.getItem(TOKEN_KEY);
}

function setToken(token) {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

function showBanner(message, isError = false) {
  const banner = document.getElementById("global-banner");
  if (!message) {
    banner.classList.add("hidden");
    banner.textContent = "";
    return;
  }
  banner.textContent = message;
  banner.className = isError
    ? "rounded-lg px-4 py-3 text-sm bg-red-50 border border-red-200 text-red-700"
    : "rounded-lg px-4 py-3 text-sm bg-emerald-50 border border-emerald-200 text-emerald-700";
}

function showLogin(errorMsg = "") {
  state.user = null;
  document.getElementById("app-view").classList.add("hidden");
  document.getElementById("login-view").classList.remove("hidden");
  const errEl = document.getElementById("login-error");
  if (errorMsg) {
    errEl.textContent = errorMsg;
    errEl.classList.remove("hidden");
  } else {
    errEl.classList.add("hidden");
  }
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const token = getToken();
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  const res = await fetch(path, { ...options, headers });
  if (res.status === 401) {
    setToken(null);
    if (path !== "/api/v1/auth/login") {
      showLogin("Session expired. Please sign in again.");
    }
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Unauthorized");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Request failed (${res.status})`);
  }
  return res.status === 204 ? null : res.json();
}

function configureRoleTabs(role) {
  const isStaff = role === "it_agent" || role === "admin";
  const isAdmin = role === "admin";
  document.querySelector('[data-tab="all-tickets"]').classList.toggle("hidden", !isStaff);
  document.querySelector('[data-tab="onboarding"]').classList.toggle("hidden", !isAdmin);
  document.querySelector('[data-tab="audit-logs"]').classList.toggle("hidden", !isAdmin);
}

function switchTab(tabName) {
  state.activeTab = tabName;
  showBanner("");
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const active = btn.dataset.tab === tabName;
    btn.classList.toggle("border-indigo-600", active);
    btn.classList.toggle("text-indigo-600", active);
    btn.classList.toggle("border-transparent", !active);
    btn.classList.toggle("text-slate-600", !active);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("hidden", panel.id !== `panel-${tabName}`);
  });
  if (tabName === "my-tickets") loadMyTickets();
  if (tabName === "all-tickets") loadAllTickets();
  if (tabName === "audit-logs") loadAuditLogs();
}

function renderTicketCard(ticket, allowManage) {
  const breachedBadge = ticket.is_sla_breached
    ? '<span class="rounded-full bg-red-100 text-red-700 border border-red-200 px-2 py-0.5 text-xs font-semibold">SLA BREACHED</span>'
    : '<span class="rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 px-2 py-0.5 text-xs font-medium">Within SLA</span>';

  const statusControl = allowManage
    ? `<select data-ticket-status="${ticket.id}" class="ticket-status-select rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium">
        ${["open", "in_progress", "resolved", "closed"]
          .map((s) => `<option value="${s}" ${ticket.status === s ? "selected" : ""}>${s}</option>`)
          .join("")}
      </select>`
    : `<span class="rounded-full bg-slate-100 text-slate-700 px-2.5 py-0.5 text-xs font-medium">${escapeHtml(ticket.status)}</span>`;

  const internalToggle = allowManage
    ? `<label class="inline-flex items-center gap-1.5 text-xs text-slate-600">
        <input type="checkbox" class="comment-internal rounded border-slate-300" /> Internal note
      </label>`
    : "";

  return `
    <article class="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
      <div class="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div class="flex flex-wrap items-center gap-2">
            <span class="text-xs font-mono text-slate-400">#${ticket.id}</span>
            <h3 class="font-semibold text-slate-900">${escapeHtml(ticket.title)}</h3>
            <span class="rounded-full bg-indigo-50 text-indigo-700 px-2 py-0.5 text-xs font-medium">${escapeHtml(ticket.priority)}</span>
            <span class="rounded-full bg-slate-100 text-slate-600 px-2 py-0.5 text-xs">${escapeHtml(ticket.category)}</span>
            ${breachedBadge}
          </div>
          <p class="text-sm text-slate-600 mt-1">${escapeHtml(ticket.description)}</p>
          <p class="text-xs text-slate-400 mt-1">SLA Due: ${ticket.sla_due_at ? escapeHtml(new Date(ticket.sla_due_at).toLocaleString()) : "N/A"}</p>
        </div>
        <div class="flex items-center gap-2">
          ${statusControl}
          <button type="button" data-toggle-comments="${ticket.id}" class="rounded-lg border border-slate-300 hover:bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">Comments</button>
        </div>
      </div>
      <div id="comments-box-${ticket.id}-${allowManage ? "queue" : "mine"}" class="hidden pt-3 border-t border-slate-200 space-y-2">
        <div class="comments-list space-y-1.5 text-sm"></div>
        <form data-comment-form="${ticket.id}" data-allow-manage="${allowManage}" class="flex flex-wrap items-center gap-2">
          <input type="text" required class="comment-input flex-1 min-w-[200px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm" placeholder="Add a comment..." />
          ${internalToggle}
          <button type="submit" class="rounded-lg bg-slate-900 hover:bg-slate-800 text-white px-3 py-1.5 text-xs font-medium">Post</button>
        </form>
      </div>
    </article>
  `;
}

async function loadComments(ticketId, container) {
  const listEl = container.querySelector(".comments-list");
  listEl.innerHTML = '<p class="text-xs text-slate-400">Loading...</p>';
  try {
    const comments = await api(`/api/v1/tickets/${ticketId}/comments`);
    if (!comments.length) {
      listEl.innerHTML = '<p class="text-xs text-slate-400">No comments yet.</p>';
      return;
    }
    listEl.innerHTML = comments
      .map(
        (c) => `
      <div class="rounded-lg px-3 py-2 ${c.is_internal ? "bg-amber-50 border border-amber-200" : "bg-slate-50 border border-slate-200"}">
        <div class="flex items-center justify-between text-xs text-slate-500">
          <span>User #${c.author_id}${c.is_internal ? " · Internal Note" : ""}</span>
          <span>${escapeHtml(new Date(c.created_at).toLocaleString())}</span>
        </div>
        <p class="text-sm text-slate-800 mt-0.5">${escapeHtml(c.body)}</p>
      </div>`
      )
      .join("");
  } catch (err) {
    listEl.innerHTML = `<p class="text-xs text-red-600">${escapeHtml(err.message)}</p>`;
  }
}

function wireTicketContainer(container, allowManage) {
  container.querySelectorAll("[data-toggle-comments]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.toggleComments;
      const box = document.getElementById(`comments-box-${id}-${allowManage ? "queue" : "mine"}`);
      box.classList.toggle("hidden");
      if (!box.classList.contains("hidden")) {
        loadComments(id, box);
      }
    });
  });

  container.querySelectorAll(".ticket-status-select").forEach((sel) => {
    sel.addEventListener("change", async () => {
      try {
        await api(`/api/v1/tickets/${sel.dataset.ticketStatus}`, {
          method: "PATCH",
          body: JSON.stringify({ status: sel.value }),
        });
        showBanner("Ticket status updated.");
      } catch (err) {
        showBanner(err.message, true);
        loadAllTickets();
      }
    });
  });

  container.querySelectorAll("[data-comment-form]").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const ticketId = form.dataset.commentForm;
      const input = form.querySelector(".comment-input");
      const internalBox = form.querySelector(".comment-internal");
      try {
        await api(`/api/v1/tickets/${ticketId}/comments`, {
          method: "POST",
          body: JSON.stringify({
            body: input.value.trim(),
            is_internal: internalBox ? internalBox.checked : false,
          }),
        });
        input.value = "";
        if (internalBox) internalBox.checked = false;
        loadComments(ticketId, form.parentElement);
      } catch (err) {
        showBanner(err.message, true);
      }
    });
  });
}

async function loadMyTickets() {
  const container = document.getElementById("my-tickets-list");
  container.innerHTML = '<p class="text-sm text-slate-500">Loading tickets...</p>';
  try {
    const tickets = await api("/api/v1/tickets");
    const mine = tickets.filter((t) => t.requester_id === state.user.id);
    if (!mine.length) {
      container.innerHTML = '<p class="text-sm text-slate-500">No tickets created by you yet.</p>';
      return;
    }
    container.innerHTML = mine.map((t) => renderTicketCard(t, false)).join("");
    wireTicketContainer(container, false);
  } catch (err) {
    showBanner(err.message, true);
  }
}

async function loadAllTickets() {
  const container = document.getElementById("all-tickets-list");
  container.innerHTML = '<p class="text-sm text-slate-500">Loading queue...</p>';
  const params = new URLSearchParams();
  const statusVal = document.getElementById("filter-status").value;
  const priorityVal = document.getElementById("filter-priority").value;
  const breachedVal = document.getElementById("filter-breached").value;
  if (statusVal) params.set("status", statusVal);
  if (priorityVal) params.set("priority", priorityVal);
  if (breachedVal) params.set("breached", breachedVal);

  const query = params.toString() ? `?${params.toString()}` : "";
  try {
    const tickets = await api(`/api/v1/tickets${query}`);
    if (!tickets.length) {
      container.innerHTML = '<p class="text-sm text-slate-500">No matching tickets found.</p>';
      return;
    }
    container.innerHTML = tickets.map((t) => renderTicketCard(t, true)).join("");
    wireTicketContainer(container, true);
  } catch (err) {
    showBanner(err.message, true);
  }
}

function renderOnboardingResult(data) {
  const box = document.getElementById("onboarding-result");
  box.classList.remove("hidden");
  box.innerHTML = `
    <h3 class="font-semibold text-emerald-800">New Hire Provisioned</h3>
    <div class="text-sm space-y-1 text-slate-700">
      <p><span class="font-medium">Email:</span> <code class="bg-slate-100 px-1.5 py-0.5 rounded">${escapeHtml(data.user.email)}</code></p>
      <p class="flex items-center gap-2">
        <span class="font-medium">Temp Password:</span>
        <code id="temp-pass-val" class="bg-amber-50 border border-amber-200 px-2 py-0.5 rounded font-mono">${escapeHtml(data.temp_password)}</code>
        <button id="copy-temp-pass-btn" type="button" class="rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-100">Copy</button>
      </p>
      <p><span class="font-medium">Provisioning Ticket:</span> #${data.ticket_id}</p>
    </div>
    <div class="pt-2 border-t border-slate-200 space-y-2">
      <p class="text-xs font-semibold uppercase tracking-wide text-slate-500">Entitlements</p>
      ${data.entitlements
        .map(
          (ent) => `
        <div class="flex items-center justify-between text-sm bg-slate-50 rounded-lg px-3 py-2">
          <span>${escapeHtml(ent.resource_name)} <span id="ent-status-${ent.id}" class="text-xs text-slate-500">(${escapeHtml(ent.status)})</span></span>
          <div class="flex gap-1.5">
            <button type="button" data-ent-id="${ent.id}" data-ent-status="active" class="ent-btn rounded bg-emerald-600 hover:bg-emerald-700 text-white px-2 py-0.5 text-xs">Activate</button>
            <button type="button" data-ent-id="${ent.id}" data-ent-status="revoked" class="ent-btn rounded bg-red-600 hover:bg-red-700 text-white px-2 py-0.5 text-xs">Revoke</button>
          </div>
        </div>`
        )
        .join("")}
    </div>
  `;

  document.getElementById("copy-temp-pass-btn").addEventListener("click", () => {
    navigator.clipboard?.writeText(data.temp_password);
  });

  box.querySelectorAll(".ent-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.entId;
      const status = btn.dataset.entStatus;
      try {
        const updated = await api(`/api/v1/entitlements/${id}`, {
          method: "PATCH",
          body: JSON.stringify({ status }),
        });
        document.getElementById(`ent-status-${id}`).textContent = `(${updated.status})`;
      } catch (err) {
        showBanner(err.message, true);
      }
    });
  });
}

async function loadAuditLogs() {
  const tbody = document.getElementById("audit-logs-body");
  tbody.innerHTML = '<tr><td colspan="5" class="px-4 py-3 text-slate-500">Loading...</td></tr>';
  try {
    const page = await api(`/api/v1/audit-logs?limit=${state.auditLimit}&offset=${state.auditOffset}`);
    state.auditTotal = page.total;
    const end = Math.min(state.auditOffset + page.items.length, page.total);
    const start = page.total === 0 ? 0 : state.auditOffset + 1;
    document.getElementById("audit-page-info").textContent = `${start}-${end} of ${page.total}`;
    document.getElementById("audit-prev-btn").disabled = state.auditOffset === 0;
    document.getElementById("audit-next-btn").disabled = state.auditOffset + state.auditLimit >= page.total;

    if (!page.items.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="px-4 py-3 text-slate-500">No audit entries yet.</td></tr>';
      return;
    }
    tbody.innerHTML = page.items
      .map(
        (log) => `
      <tr>
        <td class="px-4 py-2.5 text-xs text-slate-500 whitespace-nowrap">${escapeHtml(new Date(log.created_at).toLocaleString())}</td>
        <td class="px-4 py-2.5 font-mono text-xs font-medium text-indigo-700">${escapeHtml(log.action)}</td>
        <td class="px-4 py-2.5 text-xs text-slate-600">${log.actor_id ?? "system"}</td>
        <td class="px-4 py-2.5 text-xs text-slate-600">${escapeHtml(log.target_type)}:${escapeHtml(log.target_id)}</td>
        <td class="px-4 py-2.5 font-mono text-xs text-slate-600">${escapeHtml(JSON.stringify(log.metadata_json))}</td>
      </tr>`
      )
      .join("");
  } catch (err) {
    showBanner(err.message, true);
  }
}

async function enterApp() {
  const user = await api("/api/v1/auth/me");
  state.user = user;
  document.getElementById("login-view").classList.add("hidden");
  document.getElementById("app-view").classList.remove("hidden");
  document.getElementById("user-badge").textContent = user.role;
  document.getElementById("user-meta").textContent = `${user.full_name} · ${user.department || "General"}`;
  configureRoleTabs(user.role);
  switchTab("my-tickets");
}

document.addEventListener("DOMContentLoaded", async () => {
  document.querySelectorAll(".demo-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("login-email").value = btn.dataset.demoEmail;
      document.getElementById("login-password").value = btn.dataset.demoPass;
    });
  });

  document.getElementById("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = document.getElementById("login-email").value.trim();
    const password = document.getElementById("login-password").value;
    try {
      const data = await api("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setToken(data.access_token);
      await enterApp();
    } catch (err) {
      showLogin(err.message);
    }
  });

  document.getElementById("logout-btn").addEventListener("click", () => {
    setToken(null);
    showLogin();
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  const modal = document.getElementById("ticket-modal");
  const closeModal = () => modal.classList.add("hidden");
  document.getElementById("open-ticket-modal-btn").addEventListener("click", () => modal.classList.remove("hidden"));
  document.getElementById("close-ticket-modal-btn").addEventListener("click", closeModal);
  document.getElementById("cancel-ticket-modal-btn").addEventListener("click", closeModal);

  document.getElementById("ticket-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/v1/tickets", {
        method: "POST",
        body: JSON.stringify({
          title: document.getElementById("ticket-title").value.trim(),
          description: document.getElementById("ticket-desc").value.trim(),
          category: document.getElementById("ticket-category").value,
          priority: document.getElementById("ticket-priority").value,
        }),
      });
      e.target.reset();
      closeModal();
      showBanner("Ticket created.");
      loadMyTickets();
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  ["filter-status", "filter-priority", "filter-breached"].forEach((id) => {
    document.getElementById(id).addEventListener("change", loadAllTickets);
  });
  document.getElementById("refresh-queue-btn").addEventListener("click", loadAllTickets);

  document.getElementById("onboarding-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const data = await api("/api/v1/onboarding/new-hire", {
        method: "POST",
        body: JSON.stringify({
          first_name: document.getElementById("onboard-first").value.trim(),
          last_name: document.getElementById("onboard-last").value.trim(),
          department: document.getElementById("onboard-dept").value.trim(),
          role: document.getElementById("onboard-role").value,
        }),
      });
      e.target.reset();
      renderOnboardingResult(data);
      showBanner(`Onboarded ${data.user.email} and created ticket #${data.ticket_id}.`);
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  document.getElementById("audit-prev-btn").addEventListener("click", () => {
    state.auditOffset = Math.max(0, state.auditOffset - state.auditLimit);
    loadAuditLogs();
  });
  document.getElementById("audit-next-btn").addEventListener("click", () => {
    if (state.auditOffset + state.auditLimit < state.auditTotal) {
      state.auditOffset += state.auditLimit;
      loadAuditLogs();
    }
  });

  if (getToken()) {
    try {
      await enterApp();
    } catch {
      showLogin();
    }
  } else {
    showLogin();
  }
});
