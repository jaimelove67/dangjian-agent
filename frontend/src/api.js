// Verified against jaimelove67/dangjian-agent master API contracts on 2026-10-23.
import { questionText } from "./contracts.js";
import { resolveApiBase } from "./api-config.js";

export const IS_LIVE = import.meta.env?.VITE_DATA_MODE === "live";
const API_BASE = resolveApiBase(import.meta.env?.VITE_API_BASE_URL);
const SESSION_KEY = "dangjian.auth.v1";
export class ApiError extends Error {
  constructor(message, { status = 0, code, traceId = "" } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.traceId = traceId;
  }
}
function readSession(storage) {
  try {
    return JSON.parse(storage.getItem(SESSION_KEY) || "null");
  } catch {
    return null;
  }
}
export function getSession() {
  const saved = readSession(sessionStorage);
  return IS_LIVE && saved?.mode === "demo" ? null : saved;
}
export function saveSession(session) {
  sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
}
export function clearSession() {
  sessionStorage.removeItem(SESSION_KEY);
}
let refreshPromise;
export async function request(path, options = {}, retried = false) {
  const { rawJson, acceptNotReady, ...fetchOptions } = options;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), options.timeout || 60000);
  const token = getSession()?.tokens?.access_token;
  const identity = getSession()?.user?.id;
  let response;
  try {
    response = await fetch(API_BASE + path, {
      ...fetchOptions,
      signal: controller.signal,
      headers: {
        ...(options.body instanceof FormData
          ? {}
          : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...options.headers,
      },
    });
  } catch (error) {
    throw new ApiError(
      error.name === "AbortError"
        ? "请求超时，请稍后重试。"
        : "系统服务暂时无法连接，请稍后重试；如持续失败，请联系管理员。",
    );
  } finally {
    clearTimeout(timer);
  }
  if (identity && getSession()?.user?.id !== identity)
    throw new ApiError("会话已变更，请在当前账号下重试。", { status: 401 });
  const saved = getSession();
  if (
    response.status === 401 &&
    !retried &&
    !path.startsWith("/auth/") &&
    saved?.tokens?.refresh_token
  ) {
    refreshPromise ||= request(
      "/auth/refresh",
      {
        method: "POST",
        headers: { Authorization: `Bearer ${saved.tokens.refresh_token}` },
      },
      true,
    )
      .then((tokens) => {
        if (getSession()?.tokens?.refresh_token === saved.tokens.refresh_token)
          saveSession({ ...saved, tokens });
        return tokens;
      })
      .finally(() => {
        refreshPromise = null;
      });
    try {
      await refreshPromise;
      if (identity && getSession()?.user?.id !== identity)
        throw new ApiError("会话已变更，请在当前账号下重试。", { status: 401 });
      return request(path, options, true);
    } catch (error) {
      if (
        error.status === 401 &&
        (!identity || getSession()?.user?.id === identity)
      ) {
        clearSession();
        window.dispatchEvent(new Event("dangjian:expired"));
      }
      throw error;
    }
  }
  if (response.status === 401 && !path.startsWith("/auth/")) {
    clearSession();
    window.dispatchEvent(new Event("dangjian:expired"));
  }
  if (options.download && response.ok) return response.blob();
  const body = await response.json().catch(() => ({}));
  if (
    identity &&
    getSession()?.user?.id !== identity &&
    response.status !== 401
  )
    throw new ApiError("会话已变更，请在当前账号下重试。", { status: 401 });
  // The protected readiness endpoint uses HTTP 503 to carry diagnostic checks.
  // Keep that exception specific: other failed requests must still throw.
  const healthNotReady =
    rawJson &&
    acceptNotReady &&
    path === "/admin/health/ready" &&
    response.status === 503 &&
    body.status === "not_ready" &&
    body.checks &&
    typeof body.checks === "object";
  if (
    (!response.ok && !healthNotReady) ||
    (body.code != null && body.code !== 0)
  )
    throw new ApiError(
      typeof body.message === "string"
        ? body.message
        : `请求失败（HTTP ${response.status}）`,
      {
        status: response.status,
        code: body.code,
        traceId: body.trace_id || response.headers.get("x-request-id") || "",
      },
    );
  return rawJson ? body : body.code === 0 ? body.data : body;
}
export const backend = {
  login: async (username, password) => {
    const tokens = await request("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    saveSession({ tokens });
    try {
      const [user, permissions] = await Promise.all([
        request("/auth/me"),
        request("/auth/codes"),
      ]);
      return { tokens, user, permissions };
    } catch (error) {
      clearSession();
      throw error;
    }
  },
  logout: () => request("/auth/logout", { method: "POST" }),
  loginHelp: () => request("/auth/login-help"),
  archiveStatus: () => request("/meeting/archive-status"),
  organizations: () => request("/member/org-units"),
  members: () => request("/member/roster?page=1&page_size=100"),
  createMember: (payload) =>
    request("/member/roster", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  meetings: () => request("/meeting/records?page=1&page_size=100"),
  externalUpdates: (status = "") =>
    request("/external-updates" + (status ? `?status=${status}` : "")),
  externalPreferences: (orgUnitId = "") =>
    request(
      "/external-updates/preferences" +
        (orgUnitId ? `?org_unit_id=${encodeURIComponent(orgUnitId)}` : ""),
    ),
  updateExternalPreferences: (body) =>
    request("/external-updates/preferences", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  fetchExternalUpdates: () =>
    request("/external-updates/fetch", { method: "POST", timeout: 120000 }),
  externalSourceHealth: () =>
    request("/external-updates/source-health", { timeout: 60000 }),
  reviewExternalUpdate: (id, body) =>
    request(`/external-updates/${encodeURIComponent(id)}/review`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  batchReviewExternalUpdates: (body) =>
    request("/external-updates/batch-review", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  externalSuggestions: (meetingId) =>
    request(
      `/meeting/records/${encodeURIComponent(meetingId)}/external-suggestions`,
    ),
  generateAgendaFromUpdates: (meetingId, body) =>
    request(
      `/meeting/records/${encodeURIComponent(meetingId)}/generate-agenda-from-updates`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  topicSuggestions: (body = {}) =>
    request("/meeting/topic-suggestions", {
      method: "POST",
      body: JSON.stringify(body),
      timeout: 120000,
    }),
  topicFeedback: (body) =>
    request("/meeting/topic-feedback", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  createMeeting: (payload) =>
    request("/meeting/records", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateMeeting: (id, payload) =>
    request(`/meeting/records/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  updateMeetingAgendaItems: (id, payload) =>
    request(`/meeting/records/${encodeURIComponent(id)}/agenda-items`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  updateMeetingDecisions: (id, payload) =>
    request(`/meeting/records/${encodeURIComponent(id)}/decisions`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  exportMeetingDocx: (id) =>
    request(`/meeting/records/${encodeURIComponent(id)}/documents.docx`, {
      download: true,
      timeout: 120000,
    }),
  exportMeetingArchive: (id) =>
    request(`/meeting/records/${encodeURIComponent(id)}/export`),
  rebuildMeetingDocuments: (body) =>
    request("/meeting/records/rebuild-documents", {
      method: "POST",
      body: JSON.stringify(body),
      timeout: 180000,
    }),
  meetingDocumentSettings: (orgUnitId = "") =>
    request(
      "/meeting/document-settings" +
        (orgUnitId ? `?org_unit_id=${encodeURIComponent(orgUnitId)}` : ""),
    ),
  updateMeetingDocumentSettings: (body) =>
    request("/meeting/document-settings", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  meetingDocumentTemplate: (orgUnitId = "") =>
    request(
      "/meeting/document-template" +
        (orgUnitId ? `?org_unit_id=${encodeURIComponent(orgUnitId)}` : ""),
    ),
  saveMeetingDocumentTemplateDraft: (body) =>
    request("/meeting/document-template/draft", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  publishMeetingDocumentTemplate: (body) =>
    request("/meeting/document-template/publish", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  uploadMeetingWordTemplate: (file, orgUnitId = "") => {
    const body = new FormData();
    body.append("org_unit_id", orgUnitId);
    body.append("file", file);
    return request("/meeting/document-template/word", {
      method: "POST",
      body,
      timeout: 120000,
    });
  },
  uploadMeetingImage: (id, file, expectedRevision, reason) => {
    const body = new FormData();
    body.append("file", file);
    body.append("expected_revision", String(expectedRevision));
    body.append("reason", reason);
    return request(`/meeting/records/${encodeURIComponent(id)}/images`, {
      method: "POST",
      body,
    });
  },
  deleteMeetingImage: (id, imageId, expectedRevision, reason) =>
    request(
      `/meeting/records/${encodeURIComponent(id)}/images/${encodeURIComponent(imageId)}`,
      {
        method: "DELETE",
        body: JSON.stringify({ expected_revision: expectedRevision, reason }),
      },
    ),
  meetingImage: (id, imageId) =>
    request(
      `/meeting/records/${encodeURIComponent(id)}/images/${encodeURIComponent(imageId)}`,
      { download: true },
    ),
  ask: async (payload) =>
    request("/qa", {
      method: "POST",
      body: JSON.stringify({
        data_level: "public",
        use_reranker: true,
        top_k: 5,
        ...payload,
        question: questionText(payload.question),
      }),
    }),
  qaAttachment: (file, cloudOcr = false) => {
    const body = new FormData();
    body.append("file", file);
    body.append("cloud_ocr", cloudOcr ? "true" : "false");
    return request("/qa/attachments", {
      method: "POST",
      body,
      timeout: 120000,
    });
  },
  qaSessions: (page = 1, pageSize = 100) =>
    request(`/qa/sessions?page=${page}&page_size=${pageSize}`),
  qaActionConfirm: (id, args = {}) =>
    request(`/qa/actions/${encodeURIComponent(id)}/confirm`, {
      method: "POST",
      body: JSON.stringify({ args }),
    }),
  qaActionCancel: (id) =>
    request(`/qa/actions/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  notificationsInbox: (page = 1, pageSize = 20) =>
    request(`/notifications/inbox?page=${page}&page_size=${pageSize}`),
  notificationRead: (id) =>
    request(`/notifications/${encodeURIComponent(id)}/read`, { method: "POST" }),
  notificationsSent: (page = 1, pageSize = 20) =>
    request(`/notifications/sent?page=${page}&page_size=${pageSize}`),
  notificationSend: (payload) =>
    request("/notifications", { method: "POST", body: JSON.stringify(payload) }),
  notificationWithdraw: (id) =>
    request(`/notifications/${encodeURIComponent(id)}/withdraw`, { method: "POST" }),
  notificationUnread: () => request("/notifications/unread"),
  notificationRecipients: (query = "") =>
    request(`/notifications/recipients?query=${encodeURIComponent(query)}`),
  // 党费台账：只登记实缴，应缴口径按在册党员人数，金额不参与进度计算
  partyFeeOverview: (period = "") =>
    request(`/party-fee/overview${period ? `?period=${encodeURIComponent(period)}` : ""}`),
  partyFeeRoster: ({ period = "", orgUnitId = "", status = "", keyword = "" } = {}) => {
    const query = new URLSearchParams();
    if (period) query.set("period", period);
    if (orgUnitId) query.set("org_unit_id", orgUnitId);
    if (status) query.set("status", status);
    if (keyword) query.set("keyword", keyword);
    const suffix = query.toString();
    return request(`/party-fee/roster${suffix ? `?${suffix}` : ""}`);
  },
  partyFeeRecord: (payload) =>
    request("/party-fee/payments", { method: "POST", body: JSON.stringify(payload) }),
  partyFeeCancel: (profileId, period) =>
    request(
      `/party-fee/payments/${encodeURIComponent(profileId)}?period=${encodeURIComponent(period)}`,
      { method: "DELETE" },
    ),
  partyFeeImport: ({ file, dryRun = true }) => {
    const body = new FormData();
    body.append("file", file);
    body.append("dry_run", String(dryRun));
    return request("/party-fee/import", { method: "POST", body, timeout: 120000 });
  },
  partyFeeRemind: (payload) =>
    request("/party-fee/remind", { method: "POST", body: JSON.stringify(payload) }),
  partyFeeSource: () => request("/party-fee/source"),
  partyFeeSync: ({ period = "", dryRun = true } = {}) =>
    request("/party-fee/sync", {
      method: "POST",
      body: JSON.stringify({ period, dry_run: dryRun }),
      timeout: 120000,
    }),
  partyFeeTemplate: () => request("/party-fee/template", { download: true }),
  partyFeeExport: (period = "") =>
    request(
      `/party-fee/export.csv${period ? `?period=${encodeURIComponent(period)}` : ""}`,
      { download: true },
    ),
  partyFeeMine: () => request("/party-fee/my"),
  formMapping: () => request("/member-full/form-mapping"),
  saveFormMapping: (payload) =>
    request("/member-full/form-mapping", { method: "PUT", body: JSON.stringify(payload) }),
  formMappingExport: () => request("/member-full/form-mapping/export.csv", { download: true }),
  knowledge: () => request("/knowledge-docs?page=1&page_size=100"),
  uploadKnowledge: (file) => {
    const body = new FormData();
    body.append("file", file);
    return request("/knowledge-docs", { method: "POST", body });
  },
  self: () => request("/member/self/archive"),
  assessmentOrgs: () => request("/assessment/org-units"),
  assessment: (org, year) =>
    request(
      `/assessment/workspace?org_unit_id=${encodeURIComponent(org)}&year=${year}`,
    ),
  exportRoster: () => request("/member/roster/export", { download: true }),
  rosterTemplate: () => request("/member/roster/template", { download: true }),
  importRoster: ({ file, sourceNote, dryRun = true }) => {
    const body = new FormData();
    body.append("file", file);
    body.append("source_note", sourceNote);
    body.append("dry_run", String(dryRun));
    return request("/member/roster/import", { method: "POST", body });
  },
  health: () => request("/health/ready"),
};
