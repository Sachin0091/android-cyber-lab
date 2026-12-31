export type Role = "admin" | "analyst" | "viewer";
export type Severity = "info" | "low" | "medium" | "high" | "critical";
export type SessionType = "screen" | "camera" | "microphone" | "location";
export type DiagnosticAction =
  | "get_android_version"
  | "get_battery_status"
  | "get_storage_status"
  | "get_device_model"
  | "get_network_info"
  | "check_app_status";

export interface User {
  id: string;
  username: string;
  role: Role;
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface TokenResponse {
  access_token: string;
  expires_at: string;
  user: User;
}

export interface Device {
  id: string;
  lab_identifier: string;
  display_name: string;
  manufacturer: string;
  model: string;
  android_version: string;
  sdk_int: number;
  app_version: string;
  status: "authorized" | "revoked";
  registered_at: string;
  last_heartbeat_at: string | null;
  last_ip: string | null;
  battery_level: number | null;
  charging: boolean | null;
  network_type: string | null;
  storage_free_bytes: number | null;
  storage_total_bytes: number | null;
  permissions: Record<string, string>;
  telemetry: Record<string, unknown>;
  online: boolean;
}

export interface LabEvent {
  id: string;
  device_id: string | null;
  session_id: string | null;
  event_type: string;
  severity: Severity;
  description: string;
  data: Record<string, unknown>;
  source: string;
  simulated: boolean;
  mitre_technique: string | null;
  created_at: string;
}

export interface Alert {
  id: string;
  event_id: string | null;
  device_id: string | null;
  rule: string;
  title: string;
  severity: Severity;
  status: string;
  simulated: boolean;
  created_at: string;
  acknowledged_by: string | null;
}

export interface MonitoringSession {
  id: string;
  device_id: string;
  session_type: SessionType;
  status: "pending" | "active" | "stopped" | "denied" | "expired" | "failed";
  initiated_by: string;
  requested_by: string | null;
  created_at: string;
  started_at: string | null;
  ended_at: string | null;
  expires_at: string;
  end_reason: string | null;
  stopped_by: string | null;
}

export interface Command {
  id: string;
  device_id: string;
  action: DiagnosticAction;
  status: string;
  result: Record<string, unknown> | null;
  created_by: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface MediaItem {
  id: string;
  device_id: string;
  direction: "from_device" | "to_device";
  kind: "photo" | "video" | "document" | "file";
  source: string;
  original_name: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  status: string;
  meta: Record<string, number>;
  uploaded_by: string | null;
  created_at: string;
}

export interface FileListing {
  id: string;
  device_id: string;
  directory_name: string;
  entries: { name: string; size_bytes: number; mime_type: string; last_modified: string | null; is_directory: boolean }[];
  created_at: string;
}

export interface LocationPoint {
  id?: number;
  device_id: string;
  session_id: string;
  latitude: number;
  longitude: number;
  accuracy_m: number | null;
  recorded_at: string;
}

export interface TelemetrySample {
  battery_level: number | null;
  charging: boolean | null;
  network_type: string | null;
  storage_free_bytes: number | null;
  created_at: string;
}

export interface AuditEntry {
  id: number;
  actor_type: string;
  actor_id: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  outcome: string;
  ip: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface EnrollmentToken {
  id: string;
  label: string;
  created_at: string;
  expires_at: string;
  max_uses: number;
  uses: number;
  revoked: boolean;
  token?: string | null;
}

export interface Page<T> {
  total: number;
  items: T[];
}

export interface Overview {
  total_devices: number;
  online_devices: number;
  online_device_ids: string[];
  active_sessions: number;
  active_by_type: Record<string, number>;
  total_events: number;
  open_high_alerts: number;
  events_timeline: ({ hour: string } & Record<Severity, number>)[];
  severity_distribution: { severity: Severity; count: number }[];
  category_distribution: { category: string; count: number }[];
  recent_events: LabEvent[];
}

export interface Scenario {
  id: string;
  title: string;
  summary: string;
  techniques: string[];
  steps: number;
}

export interface TimelineStep {
  step: number;
  at: string;
  phase: string;
  title: string;
  technique: string;
  severity: Severity;
  observable: string;
  detection: string;
  mitigation: string;
  event_id: string;
}

export interface SyntheticCookie {
  domain: string;
  name: string;
  value: string;
  http_only: boolean;
  secure: boolean;
  same_site: string;
  expires_days: number;
  storage_path: string;
  exposed_to: string[];
  risk_score: number;
  recommendation: string;
}

export interface ScenarioResult {
  run_id: string;
  scenario: string;
  title: string;
  simulated: true;
  disclaimer: string;
  timeline: TimelineStep[];
  cookies?: SyntheticCookie[];
  track?: { lat: number; lon: number; minute: number }[];
  beacons?: { seq: number; t: number; bytes_out: number; bytes_in: number }[];
  listing?: { path: string; size_bytes: number }[];
}

export interface MitreTechnique {
  id: string;
  name: string;
  tactic: string;
  lab_module: string;
  demonstration: string;
  observable_event: string;
  detection: string;
  mitigation: string;
}

export interface IceConfig {
  ice_servers: RTCIceServer[];
  ttl_seconds: number;
  expires_at: number | null;
}

export interface ServerSettings {
  app_name: string;
  version: string;
  environment: string;
  public_base_url: string;
  access_token_minutes: number;
  device_token_minutes: number;
  ws_ticket_seconds: number;
  session_max_minutes: number;
  session_consent_seconds: number;
  device_offline_seconds: number;
  max_upload_mb: number;
  rate_limits: Record<string, number>;
  stun_configured: boolean;
  turn_configured: boolean;
  turn_urls: string[];
  connected_devices_this_instance: number;
  connected_dashboards_this_instance: number;
}

export type LiveMessage =
  | { type: "hello"; conn_id: string; user: string; role: Role }
  | { type: "event.new"; event: LabEvent }
  | { type: "alert.new"; alert: Alert }
  | { type: "session.update"; session: MonitoringSession }
  | { type: "device.status"; device_id: string; online: boolean }
  | { type: "device.telemetry"; device_id: string; telemetry: Record<string, unknown> }
  | { type: "device.registered"; device: Device }
  | { type: "command.update"; command: Command }
  | { type: "media.new"; media: MediaItem }
  | ({ type: "location.update" } & LocationPoint)
  | { type: "webrtc.offer"; session_id: string; sdp: string }
  | { type: "webrtc.ice"; session_id: string; candidate: RTCIceCandidateInit }
  | { type: "webrtc.joined"; session_id: string }
  | { type: "webrtc.error"; session_id: string; error: string }
  | { type: "pong" }
  | { type: "error"; error: string };
