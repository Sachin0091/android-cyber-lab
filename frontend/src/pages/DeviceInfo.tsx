import { useSearchParams } from "react-router-dom";
import { CheckCircle2, CircleSlash, HelpCircle, Play, XCircle } from "lucide-react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApi, useAction } from "../hooks/useApi";
import { useAuth } from "../hooks/useAuth";
import { useLiveMessages } from "../hooks/useLive";
import { useDevices } from "../hooks/useLiveData";
import { api } from "../services/api";
import type { Command, Device, DiagnosticAction } from "../services/types";
import { Badge, EmptyState, ErrorBanner, PageHeader, Section, SeverityBadge, StatusDot, formatBytes, fmtTime, parseTime, timeAgo } from "../components/ui";

const ACTIONS: { id: DiagnosticAction; label: string }[] = [
  { id: "get_android_version", label: "Android version" },
  { id: "get_battery_status", label: "Battery status" },
  { id: "get_storage_status", label: "Storage status" },
  { id: "get_device_model", label: "Device model" },
  { id: "get_network_info", label: "Network info" },
  { id: "check_app_status", label: "App status" },
];

const PERM_LABELS: Record<string, string> = {
  camera: "Camera",
  microphone: "Microphone",
  location_fine: "Precise location",
  location_coarse: "Approximate location",
  notifications: "Notifications",
  read_media_images: "Photos (full)",
  read_media_video: "Videos (full)",
  read_media_visual_user_selected: "Photos (selected only)",
};

function PermIcon({ state }: { state?: string }) {
  if (state === "granted") return <CheckCircle2 size={16} className="text-emerald-400" />;
  if (state === "denied") return <XCircle size={16} className="text-rose-400" />;
  if (state === "unavailable") return <CircleSlash size={16} className="text-slate-500" />;
  return <HelpCircle size={16} className="text-slate-500" />;
}

function Kv({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-soc-border/60 py-1.5 text-sm last:border-0">
      <span className="text-soc-muted">{k}</span>
      <span className="text-right text-slate-200">{v}</span>
    </div>
  );
}

function DeviceDetail({ device }: { device: Device }) {
  const { can } = useAuth();
  const telemetry = useApi(() => api.telemetry(device.id, 300), [device.id]);
  const commands = useApi(() => api.commands(device.id), [device.id]);
  const events = useApi(() => api.events({ device_id: device.id, limit: 25 }), [device.id]);
  const listings = useApi(() => api.fileListings(device.id), [device.id]);
  const action = useAction();

  useLiveMessages(["command.update"], (m) => {
    if (m.type !== "command.update" || m.command.device_id !== device.id) return;
    commands.setData((prev) => {
      const list: Command[] = prev ?? [];
      return list.some((c) => c.id === m.command.id) ? list.map((c) => (c.id === m.command.id ? m.command : c)) : [m.command, ...list];
    });
  });
  useLiveMessages(["event.new"], (m) => {
    if (m.type === "event.new" && m.event.device_id === device.id)
      events.setData((prev) => (prev ? { total: prev.total + 1, items: [m.event, ...prev.items].slice(0, 25) } : prev));
  });

  const chart = (telemetry.data ?? []).map((t) => ({
    time: parseTime(t.created_at)?.toLocaleTimeString() ?? "",
    battery: t.battery_level,
    freeGb: t.storage_free_bytes ? +(t.storage_free_bytes / 1024 ** 3).toFixed(2) : null,
  }));
  const t = device.telemetry as Record<string, unknown>;

  return (
    <div className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-3">
        <Section title="Hardware & OS">
          <Kv k="Identifier" v={<span className="font-mono">{device.lab_identifier}</span>} />
          <Kv k="Manufacturer" v={device.manufacturer} />
          <Kv k="Model" v={device.model} />
          <Kv k="Android version" v={`${device.android_version} (API ${device.sdk_int})`} />
          <Kv k="App version" v={device.app_version} />
          <Kv k="Authorization" v={<Badge tone={device.status === "authorized" ? "green" : "rose"}>{device.status}</Badge>} />
        </Section>
        <Section title="Live state">
          <Kv k="Connection" v={<StatusDot online={device.online} />} />
          <Kv k="Battery" v={`${device.battery_level ?? "—"}% ${device.charging ? "(charging)" : ""}`} />
          <Kv k="Network" v={device.network_type ?? "—"} />
          <Kv k="Storage free" v={`${formatBytes(device.storage_free_bytes)} / ${formatBytes(device.storage_total_bytes)}`} />
          <Kv k="Last heartbeat" v={`${timeAgo(device.last_heartbeat_at)}`} />
          <Kv k="Last IP" v={<span className="font-mono">{device.last_ip ?? "—"}</span>} />
          {t.app_state !== undefined && <Kv k="App state" v={String(t.app_state)} />}
        </Section>
        <Section title="Runtime permissions">
          {Object.keys(PERM_LABELS).map((p) => (
            <div key={p} className="flex items-center justify-between border-b border-soc-border/60 py-1.5 text-sm last:border-0">
              <span className="text-soc-muted">{PERM_LABELS[p]}</span>
              <span className="inline-flex items-center gap-1.5 text-slate-200">
                <PermIcon state={device.permissions[p]} /> {device.permissions[p] ?? "unknown"}
              </span>
            </div>
          ))}
        </Section>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Section title="Battery & storage telemetry">
          {chart.length < 2 ? (
            <EmptyState title="Not enough telemetry yet">Heartbeats arrive every 30 s while the app is connected.</EmptyState>
          ) : (
            <div className="h-56">
              <ResponsiveContainer>
                <LineChart data={chart}>
                  <CartesianGrid stroke="#1f2a3c" strokeDasharray="3 3" />
                  <XAxis dataKey="time" stroke="#64748b" fontSize={10} minTickGap={40} />
                  <YAxis yAxisId="b" stroke="#64748b" fontSize={10} domain={[0, 100]} />
                  <YAxis yAxisId="s" orientation="right" stroke="#64748b" fontSize={10} />
                  <Tooltip contentStyle={{ background: "#0f1623", border: "1px solid #1f2a3c", fontSize: 12 }} />
                  <Line yAxisId="b" dataKey="battery" name="Battery %" stroke="#22d3ee" dot={false} />
                  <Line yAxisId="s" dataKey="freeGb" name="Free GB" stroke="#a78bfa" dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </Section>

        <Section title="Predefined diagnostics">
          <ErrorBanner error={action.error} />
          {can("operate") && (
            <div className="mb-3 flex flex-wrap gap-2">
              {ACTIONS.map((a) => (
                <button key={a.id} className="btn-ghost" disabled={action.busy || device.status !== "authorized"}
                  onClick={() => void action.run(() => api.issueCommand(device.id, a.id))}>
                  <Play size={12} /> {a.label}
                </button>
              ))}
            </div>
          )}
          <p className="mb-2 text-xs text-soc-muted">Only these fixed, read-only actions exist. Arbitrary shell commands are not supported by design.</p>
          <div className="max-h-56 space-y-2 overflow-y-auto">
            {(commands.data ?? []).map((c) => (
              <div key={c.id} className="rounded-lg border border-soc-border bg-soc-panel2 p-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-slate-200">{c.action}</span>
                  <span className="flex items-center gap-2">
                    <Badge tone={c.status === "completed" ? "green" : c.status === "failed" ? "rose" : "amber"}>{c.status}</Badge>
                    <span className="text-soc-muted">{timeAgo(c.created_at)}</span>
                  </span>
                </div>
                {c.result && <pre className="mt-1 overflow-x-auto whitespace-pre-wrap text-soc-muted">{JSON.stringify(c.result, null, 2)}</pre>}
              </div>
            ))}
          </div>
        </Section>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Section title="Device activity">
          <ul className="max-h-80 divide-y divide-soc-border overflow-y-auto">
            {(events.data?.items ?? []).map((e) => (
              <li key={e.id} className="flex items-start gap-2 py-2 text-sm">
                <SeverityBadge severity={e.severity} />
                <span className="flex-1">{e.description}</span>
                <span className="text-xs text-soc-muted">{timeAgo(e.created_at)}</span>
              </li>
            ))}
          </ul>
        </Section>
        <Section title="Shared directory listings (SAF)">
          {(listings.data ?? []).length === 0 ? (
            <EmptyState title="No listings shared">The phone user can pick a folder in the Files tab and choose “Share listing”.</EmptyState>
          ) : (
            (listings.data ?? []).slice(0, 3).map((l) => (
              <div key={l.id} className="mb-3">
                <div className="mb-1 text-sm text-slate-300">📁 {l.directory_name} <span className="text-xs text-soc-muted">· {fmtTime(l.created_at)}</span></div>
                <table className="w-full text-xs">
                  <tbody className="divide-y divide-soc-border">
                    {l.entries.slice(0, 50).map((e, i) => (
                      <tr key={i}>
                        <td className="py-1 pr-2">{e.is_directory ? "📁" : "📄"} {e.name}</td>
                        <td className="py-1 pr-2 text-soc-muted">{e.mime_type}</td>
                        <td className="py-1 text-right text-soc-muted">{e.is_directory ? "" : formatBytes(e.size_bytes)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))
          )}
        </Section>
      </div>
    </div>
  );
}

export default function DeviceInfo() {
  const [params, setParams] = useSearchParams();
  const devices = useDevices();
  const list = devices.data ?? [];
  const id = params.get("id") ?? list[0]?.id;
  const device = list.find((d) => d.id === id);

  return (
    <div>
      <PageHeader
        title="Device Information"
        subtitle="Hardware metadata, permissions, telemetry and diagnostics"
        actions={
          <select className="input w-72" value={id ?? ""} onChange={(e) => setParams({ id: e.target.value })} aria-label="Select device">
            {list.map((d) => (
              <option key={d.id} value={d.id}>{d.lab_identifier} · {d.model}</option>
            ))}
          </select>
        }
      />
      <ErrorBanner error={devices.error} />
      {device ? <DeviceDetail key={device.id} device={device} /> : <EmptyState title="No device selected" />}
    </div>
  );
}
