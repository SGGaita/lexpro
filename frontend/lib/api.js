function getBaseUrl() {
  // In the browser, always call the API on the same host that served the page
  // (avoids hardcoded localhost breaking when accessed via LAN IP or 127.0.0.1).
  if (typeof window !== "undefined") {
    return `${window.location.origin}/api/v1`;
  }
  // Same origin by default: Vercel and the local Nginx proxy both route /api/* to FastAPI.
  // For `npm run dev` against a separate uvicorn, set NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1.
  return process.env.NEXT_PUBLIC_API_URL || "/api/v1";
}

import { captureApiError } from "./monitoring";

// Sessions live in httpOnly cookies set by the API: nothing here can read a token.
// Every call sends the cookies plus a CSRF header, and a 401 triggers one silent refresh.
// Lists are paged by the API (default 100, max 500; total in X-Total-Count).
// Screens still load whole lists, so ask for the maximum until tables page themselves.
const LIST_LIMIT = 500;

const CSRF_HEADER = { "X-LexPro-CSRF": "1" };
const NO_REFRESH = ["/auth/login", "/auth/refresh", "/auth/logout", "/auth/mfa/verify"];

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

function emit(name, detail) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent(name, { detail }));
}

let refreshing = null;
function refreshSession() {
  // Single flight: parallel 401s share one refresh call.
  if (!refreshing) {
    refreshing = fetch(`${getBaseUrl()}/auth/refresh`, {
      method: "POST",
      credentials: "include",
      headers: CSRF_HEADER,
    })
      .then((r) => r.ok)
      .catch(() => false)
      .finally(() => { setTimeout(() => { refreshing = null; }, 0); });
  }
  return refreshing;
}

async function send(path, init = {}, retried = false) {
  const res = await fetch(`${getBaseUrl()}${path}`, {
    ...init,
    credentials: "include",
    headers: { ...CSRF_HEADER, ...(init.headers || {}) },
  });

  if (res.status === 401 && !retried && !NO_REFRESH.some((p) => path.startsWith(p))) {
    if (await refreshSession()) return send(path, init, true);
    emit("lexpro:session-expired");
  }
  if (res.status === 403) {
    const body = await res.clone().json().catch(() => ({}));
    if (body.detail === "mfa_setup_required") emit("lexpro:mfa-setup-required");
  }
  return res;
}

async function request(method, path, body = null) {
  const res = await send(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : null,
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Request failed" }));
    const requestId = res.headers.get("X-Request-ID");
    const detail = typeof err.detail === "string" ? err.detail : `HTTP ${res.status}`;
    // Server errors show a reference the firm can quote to support; it matches the server log.
    const error = new ApiError(res.status >= 500 && requestId ? `${detail} (ref ${requestId.slice(-8)})` : detail, res.status);
    error.requestId = requestId;
    captureApiError(error, requestId);
    throw error;
  }

  if (res.status === 204) return null;
  return res.json();
}

// Like request(), but also returns the X-Total-Count header from a paged list.
async function requestPage(path) {
  const res = await send(path);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Request failed" }));
    throw new ApiError(typeof err.detail === "string" ? err.detail : `HTTP ${res.status}`, res.status);
  }
  return { items: await res.json(), total: Number(res.headers.get("X-Total-Count") || 0) };
}

async function downloadFile(path, fallbackName) {
  const res = await send(path);
  if (!res.ok) throw new ApiError("Download failed", res.status);
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1] || fallbackName;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

const clean = (params) => Object.fromEntries(Object.entries(params).filter(([, v]) => v !== "" && v != null));

const api = {
  // Onboarding (public — no auth required)
  onboarding: {
    verifyStorage: (data) => request("POST", "/onboarding/verify-storage", data),
    register: (data) => request("POST", "/onboarding/register", data),
  },

  // Auth
  auth: {
    login: (email, password, tenantId) =>
      request("POST", "/auth/login", { email, password, ...(tenantId ? { tenant_id: tenantId } : {}) }),
    verifyMfa: (code) => request("POST", "/auth/mfa/verify", { code }),
    session: () => request("GET", "/auth/session"),
    logout: () => request("POST", "/auth/logout"),
    me: () => request("GET", "/auth/me"),
    mfa: {
      status: () => request("GET", "/auth/mfa"),
      setup: () => request("POST", "/auth/mfa/setup"),
      enable: (code) => request("POST", "/auth/mfa/enable", { code }),
      recoveryCodes: (code) => request("POST", "/auth/mfa/recovery-codes", { code }),
      disable: (password, code) => request("POST", "/auth/mfa/disable", { password, code }),
      resetFor: (userId) => request("POST", `/auth/mfa/reset/${userId}`),
    },
  },

  // Dashboard
  dashboard: {
    stats: () => request("GET", "/dashboard/stats"),
  },

  // Clients
  clients: {
    list: (params = {}) => {
      const q = new URLSearchParams({ limit: LIST_LIMIT, ...params }).toString();
      return request("GET", `/clients${q ? "?" + q : ""}`);
    },
    get:    (id)       => request("GET",    `/clients/${id}`),
    create: (data)     => request("POST",   "/clients", data),
    update: (id, data) => request("PUT",    `/clients/${id}`, data),
    delete: (id)       => request("DELETE", `/clients/${id}`),
  },

  // Cases
  cases: {
    list: (params = {}) => {
      const q = new URLSearchParams({ limit: LIST_LIMIT, ...params }).toString();
      return request("GET", `/cases${q ? "?" + q : ""}`);
    },
    get:    (id)       => request("GET",    `/cases/${id}`),
    create: (data)     => request("POST",   "/cases", data),
    update: (id, data) => request("PUT",    `/cases/${id}`, data),
    delete: (id)       => request("DELETE", `/cases/${id}`),
  },

  // Billing (fee notes, payments, void, PDF)
  billing: {
    list: (params = {}) => {
      const q = new URLSearchParams({ limit: LIST_LIMIT, ...params }).toString();
      return request("GET", `/billing${q ? "?" + q : ""}`);
    },
    page: (params = {}) => requestPage(`/billing?${new URLSearchParams(clean(params))}`),
    summary: () => request("GET", "/billing/summary"),
    get: (id) => request("GET", `/billing/${id}`),
    create: (data) => request("POST", "/billing", data),
    update: (id, data) => request("PUT", `/billing/${id}`, data),
    void: (id, reason) => request("POST", `/billing/${id}/void`, { reason }),
    pay: (id, data) => request("POST", `/billing/${id}/payments`, data),
    removePayment: (id, paymentId) => request("DELETE", `/billing/${id}/payments/${paymentId}`),
    openPdf: async (id) => {
      const res = await send(`/billing/${id}/pdf`);
      if (!res.ok) throw new ApiError("Couldn't create the PDF", res.status);
      const url = URL.createObjectURL(await res.blob());
      window.open(url, "_blank", "noopener");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    },
  },

  // Documents
  documents: {
    list: (params = {}) => {
      const q = new URLSearchParams({ limit: LIST_LIMIT, ...params }).toString();
      return request("GET", `/documents${q ? "?" + q : ""}`);
    },
    upload: async (formData) => {
      // multipart — the browser sets Content-Type with the boundary
      const res = await send("/documents/upload", { method: "POST", body: formData });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: "Upload failed" }));
        throw new ApiError(err.detail || `HTTP ${res.status}`, res.status);
      }
      return res.json();
    },
    download: async (id, name) => {
      const res = await send(`/documents/${id}/download`);
      if (!res.ok) throw new ApiError("Download failed", res.status);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name || "document";
      a.click();
      URL.revokeObjectURL(url);
    },
    delete: (id) => request("DELETE", `/documents/${id}`),
  },

  // Calendar
  calendar: {
    list: (upcomingOnly = false) =>
      request("GET", `/calendar?limit=${LIST_LIMIT}${upcomingOnly ? "&upcoming_only=true" : ""}`),
    create: (data) => request("POST", "/calendar", data),
    update: (id, data) => request("PUT", `/calendar/${id}`, data),
    delete: (id) => request("DELETE", `/calendar/${id}`),
  },

  // Staff
  staff: {
    list: (params = {}) => {
      const q = new URLSearchParams({ limit: LIST_LIMIT, ...params }).toString();
      return request("GET", `/staff${q ? "?" + q : ""}`);
    },
    create: (data) => request("POST", "/staff", data),
    update: (id, data) => request("PUT", `/staff/${id}`, data),
    delete: (id) => request("DELETE", `/staff/${id}`),
    setDefaultAdmin: (id) => request("PUT", `/staff/${id}/set-default-admin`),
  },

  // Time Tracking
  time: {
    list: (params = {}) => {
      const q = new URLSearchParams({ limit: LIST_LIMIT, ...params }).toString();
      return request("GET", `/time${q ? "?" + q : ""}`);
    },
    create: (data) => request("POST", "/time", data),
    update: (id, data) => request("PUT", `/time/${id}`, data),
    delete: (id) => request("DELETE", `/time/${id}`),
  },

  // KYC
  kyc: {
    get:    (clientId)       => request("GET", `/kyc/${clientId}`),
    update: (clientId, data) => request("PUT", `/kyc/${clientId}`, data),
    verify: (clientId)       => request("POST", `/kyc/${clientId}/verify`),
    reject: (clientId)       => request("POST", `/kyc/${clientId}/reject`),
  },

  // Audit log (read-only)
  audit: {
    list: (params = {}) => requestPage(`/audit?${new URLSearchParams(clean(params))}`),
    exportCsv: (params = {}) => downloadFile(`/audit/export.csv?${new URLSearchParams(clean(params))}`, "lexpro-audit.csv"),
  },

  // Conflict check
  conflictCheck: (data) => request("POST", "/cases/conflict-check", data),

  // Google Calendar
  gcal: {
    status: () => request("GET", "/gcal/status"),
    authUrl: () => request("GET", "/gcal/auth-url"),
    disconnect: () => request("DELETE", "/gcal/disconnect"),
    externalEvents: () => request("GET", "/gcal/events"),
    sync: () => request("POST", "/gcal/sync"),
  },

  // Settings
  settings: {
    get: () => request("GET", "/settings"),
    updateProfile: (data) => request("PUT", "/settings/profile", data),
    updateStorage: (data) => request("PUT", "/settings/storage", data),
    verifyStorage: () => request("POST", "/settings/storage/verify"),
  },
};

export default api;
