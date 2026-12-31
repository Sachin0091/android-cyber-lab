import type {
  Alert,
  AuditEntry,
  Command,
  Device,
  DiagnosticAction,
  EnrollmentToken,
  FileListing,
  IceConfig,
  LabEvent,
  LocationPoint,
  MediaItem,
  MitreTechnique,
  MonitoringSession,
  Overview,
  Page,
  Role,
  Scenario,
  ScenarioResult,
  ServerSettings,
  SessionType,
  SyntheticCookie,
  TelemetrySample,
  TokenResponse,
  User,
} from "./types";

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";
const TOKEN_KEY = "asl.token";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

let unauthorizedHandler: (() => void) | null = null;
export function onUnauthorized(fn: () => void) {
  unauthorizedHandler = fn;
}

export const tokenStore = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (t: string) => sessionStorage.setItem(TOKEN_KEY, t),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

async function request<T>(path: string, init: RequestInit = {}, raw = false): Promise<T> {
  const headers = new Headers(init.headers);
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(`${BASE}/api/v1${path}`, { ...init, headers });
  if (res.status === 401 && path !== "/auth/login") {
    tokenStore.clear();
    unauthorizedHandler?.();
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const body = await res.json();
      msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
      if (body.errors?.length) msg += ": " + body.errors.map((e: { msg: string }) => e.msg).join("; ");
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, msg);
  }
  if (raw) return res as unknown as T;
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

const json = (body: unknown) => JSON.stringify(body);
const qs = (params: Record<string, string | number | boolean | undefined | null>) => {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => v !== undefined && v !== null && v !== "" && p.set(k, String(v)));
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const api = {
  // auth
  login: (username: string, password: string) =>
    request<TokenResponse>("/auth/login", { method: "POST", body: json({ username, password }) }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  me: () => request<User>("/auth/me"),
  wsTicket: () => request<{ ticket: string; expires_in: number }>("/auth/ws-ticket", { method: "POST" }),
  changePassword: (current_password: string, new_password: string) =>
    request<void>("/auth/change-password", { method: "POST", body: json({ current_password, new_password }) }),
  revokeAll: () => request<void>("/auth/revoke-all", { method: "POST" }),

  // users
  users: () => request<User[]>("/users"),
  createUser: (username: string, password: string, role: Role) =>
    request<User>("/users", { method: "POST", body: json({ username, password, role }) }),
  updateUser: (id: string, body: Partial<{ role: Role; is_active: boolean; password: string }>) =>
    request<User>(`/users/${id}`, { method: "PATCH", body: json(body) }),

  // enrollment
  enrollmentTokens: () => request<EnrollmentToken[]>("/enrollment-tokens"),
  createEnrollment: (label: string, max_uses: number, ttl_minutes: number) =>
    request<EnrollmentToken>("/enrollment-tokens", { method: "POST", body: json({ label, max_uses, ttl_minutes }) }),
  revokeEnrollment: (id: string) => request<void>(`/enrollment-tokens/${id}`, { method: "DELETE" }),

  // devices
  devices: () => request<Device[]>("/devices"),
  device: (id: string) => request<Device>(`/devices/${id}`),
  renameDevice: (id: string, display_name: string) =>
    request<Device>(`/devices/${id}`, { method: "PATCH", body: json({ display_name }) }),
  revokeDevice: (id: string) => request<Device>(`/devices/${id}/revoke`, { method: "POST" }),
  authorizeDevice: (id: string) => request<Device>(`/devices/${id}/authorize`, { method: "POST" }),
  deleteDevice: (id: string) => request<void>(`/devices/${id}`, { method: "DELETE" }),
  telemetry: (id: string, limit = 200) => request<TelemetrySample[]>(`/devices/${id}/telemetry${qs({ limit })}`),
  locations: (id: string, session_id?: string) =>
    request<LocationPoint[]>(`/devices/${id}/locations${qs({ session_id })}`),
  commands: (id: string) => request<Command[]>(`/devices/${id}/commands`),
  issueCommand: (id: string, action: DiagnosticAction) =>
    request<Command>(`/devices/${id}/commands`, { method: "POST", body: json({ action }) }),
  fileListings: (id: string) => request<FileListing[]>(`/devices/${id}/file-listings`),
  offerFile: (id: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<MediaItem>(`/devices/${id}/offers`, { method: "POST", body: fd });
  },

  // events / alerts / audit / stats
  events: (p: { device_id?: string; severity?: string; event_type?: string; session_id?: string; simulated?: boolean; limit?: number; offset?: number } = {}) =>
    request<Page<LabEvent>>(`/events${qs(p)}`),
  alerts: (status?: string) => request<Alert[]>(`/alerts${qs({ status })}`),
  ackAlert: (id: string) => request<Alert>(`/alerts/${id}/ack`, { method: "POST" }),
  auditLogs: (p: { action?: string; limit?: number; offset?: number } = {}) => request<Page<AuditEntry>>(`/audit-logs${qs(p)}`),
  overview: () => request<Overview>("/stats/overview"),
  settings: () => request<ServerSettings>("/settings"),
  health: () => request<{ status: string; database: string; redis: string; version: string }>("/health"),

  // sessions
  sessions: (p: { device_id?: string; status?: string; session_type?: SessionType; limit?: number } = {}) =>
    request<MonitoringSession[]>(`/sessions${qs(p)}`),
  createSession: (device_id: string, session_type: SessionType) =>
    request<MonitoringSession>("/sessions", { method: "POST", body: json({ device_id, session_type }) }),
  stopSession: (id: string, reason = "stopped by operator") =>
    request<MonitoringSession>(`/sessions/${id}/stop`, { method: "POST", body: json({ reason }) }),
  stopAllSessions: () => request<MonitoringSession[]>("/sessions/stop-all", { method: "POST" }),
  iceServers: () => request<IceConfig>("/webrtc/ice-servers"),

  // media
  media: (p: { device_id?: string; direction?: string; kind?: string } = {}) => request<MediaItem[]>(`/media${qs(p)}`),
  deleteMedia: (id: string) => request<void>(`/media/${id}`, { method: "DELETE" }),
  mediaBlob: async (id: string, kind: "preview" | "download") => {
    const res = await request<Response>(`/media/${id}/${kind}`, {}, true);
    return res.blob();
  },

  // simulations
  scenarios: () => request<{ scenarios: Scenario[]; disclaimer: string }>("/simulations"),
  runScenario: (id: string, device_id?: string) =>
    request<ScenarioResult>(`/simulations/${id}/run`, { method: "POST", body: json({ device_id: device_id || null }) }),
  mitre: () => request<{ techniques: MitreTechnique[]; note: string }>("/simulations/mitre"),
  cookies: () => request<{ cookies: SyntheticCookie[] }>("/simulations/cookies"),
  shell: (command: string, device_id?: string) =>
    request<{ output: string; cwd: string; prompt: string; severity: string; technique: string | null }>(
      "/simulations/shell",
      { method: "POST", body: json({ command, device_id: device_id || null }) },
    ),
};

export function wsUrl(path: string): string {
  const explicit = import.meta.env.VITE_WS_BASE as string | undefined;
  if (explicit) return `${explicit}${path}`;
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${location.host}${path}`;
}
