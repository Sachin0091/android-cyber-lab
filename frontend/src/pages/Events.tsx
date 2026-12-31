import { useState } from "react";
import { Check, ChevronLeft, ChevronRight, RefreshCw } from "lucide-react";
import { useApi, useAction } from "../hooks/useApi";
import { useAuth } from "../hooks/useAuth";
import { useLiveMessages } from "../hooks/useLive";
import { useDevices } from "../hooks/useLiveData";
import { api } from "../services/api";
import type { Alert } from "../services/types";
import { Badge, EmptyState, ErrorBanner, PageHeader, Section, SeverityBadge, fmtTime, timeAgo } from "../components/ui";

const PAGE = 50;

export default function Events() {
  const { can } = useAuth();
  const devices = useDevices();
  const [severity, setSeverity] = useState("");
  const [eventType, setEventType] = useState("");
  const [deviceId, setDeviceId] = useState("");
  const [simulated, setSimulated] = useState<"" | "true" | "false">("");
  const [offset, setOffset] = useState(0);
  const events = useApi(
    () => api.events({ severity: severity || undefined, event_type: eventType || undefined, device_id: deviceId || undefined,
      simulated: simulated === "" ? undefined : simulated === "true", limit: PAGE, offset }),
    [severity, eventType, deviceId, simulated, offset],
  );
  const alerts = useApi(() => api.alerts("open"), []);
  const action = useAction();
  const byId = new Map((devices.data ?? []).map((d) => [d.id, d.lab_identifier]));

  useLiveMessages(["alert.new"], (m) => {
    if (m.type === "alert.new") alerts.setData((prev) => [m.alert, ...(prev ?? [])]);
  });
  useLiveMessages(["event.new"], () => {
    if (offset === 0) void events.reload();
  });

  const ack = (a: Alert) =>
    action.run(async () => {
      await api.ackAlert(a.id);
      alerts.setData((prev) => (prev ?? []).filter((x) => x.id !== a.id));
    });

  const total = events.data?.total ?? 0;

  return (
    <div className="space-y-6">
      <PageHeader title="Security Events" subtitle="Server-classified events from devices, operators and simulations" />
      <ErrorBanner error={events.error || action.error} />

      <Section title={`Open alerts (${alerts.data?.length ?? 0})`}>
        {(alerts.data ?? []).length === 0 ? (
          <EmptyState title="No open alerts" />
        ) : (
          <ul className="divide-y divide-soc-border">
            {(alerts.data ?? []).map((a) => (
              <li key={a.id} className="flex items-center gap-3 py-2 text-sm">
                <SeverityBadge severity={a.severity} />
                <span className="flex-1">{a.title}</span>
                <Badge>{a.rule}</Badge>
                {a.simulated && <Badge tone="violet">simulated</Badge>}
                <span className="text-xs text-soc-muted">{timeAgo(a.created_at)}</span>
                {can("operate") && (
                  <button className="btn-ghost" onClick={() => void ack(a)}><Check size={13} /> Acknowledge</button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section
        title={`Event log (${total})`}
        actions={<button className="btn-ghost" onClick={() => void events.reload()}><RefreshCw size={13} /> Refresh</button>}
      >
        <div className="mb-3 grid gap-2 md:grid-cols-4">
          <select className="input" value={severity} onChange={(e) => { setOffset(0); setSeverity(e.target.value); }} aria-label="Severity filter">
            <option value="">All severities</option>
            <option value="high,critical">High + critical</option>
            {["info", "low", "medium", "high", "critical"].map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <input className="input" placeholder="Event type prefix (e.g. permission.)" value={eventType}
            onChange={(e) => { setOffset(0); setEventType(e.target.value); }} aria-label="Event type filter" />
          <select className="input" value={deviceId} onChange={(e) => { setOffset(0); setDeviceId(e.target.value); }} aria-label="Device filter">
            <option value="">All devices</option>
            {(devices.data ?? []).map((d) => <option key={d.id} value={d.id}>{d.lab_identifier}</option>)}
          </select>
          <select className="input" value={simulated} onChange={(e) => { setOffset(0); setSimulated(e.target.value as "" | "true" | "false"); }} aria-label="Simulation filter">
            <option value="">Real + simulated</option>
            <option value="false">Real only</option>
            <option value="true">Simulated only</option>
          </select>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="events-table">
            <thead>
              <tr>
                <th className="th">Timestamp</th>
                <th className="th">Device</th>
                <th className="th">Event type</th>
                <th className="th">Severity</th>
                <th className="th">Description</th>
                <th className="th">MITRE</th>
                <th className="th">Session</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-soc-border">
              {(events.data?.items ?? []).map((e) => (
                <tr key={e.id} className={e.simulated ? "bg-violet-500/[0.04]" : ""}>
                  <td className="td whitespace-nowrap text-xs text-soc-muted">{fmtTime(e.created_at)}</td>
                  <td className="td font-mono text-xs">{e.device_id ? byId.get(e.device_id) ?? e.device_id.slice(0, 8) : "—"}</td>
                  <td className="td font-mono text-xs">{e.event_type}</td>
                  <td className="td"><SeverityBadge severity={e.severity} /></td>
                  <td className="td">{e.description} {e.simulated && <Badge tone="violet">sim</Badge>}</td>
                  <td className="td font-mono text-xs">{e.mitre_technique ?? ""}</td>
                  <td className="td font-mono text-xs text-soc-muted">{e.session_id?.slice(0, 8) ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mt-3 flex items-center justify-end gap-2 text-sm text-soc-muted">
          {total > 0 && `${offset + 1}–${Math.min(offset + PAGE, total)} of ${total}`}
          <button className="btn-ghost" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))} aria-label="Previous page"><ChevronLeft size={14} /></button>
          <button className="btn-ghost" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)} aria-label="Next page"><ChevronRight size={14} /></button>
        </div>
      </Section>
    </div>
  );
}
