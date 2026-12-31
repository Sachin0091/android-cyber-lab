import { useMemo, useState } from "react";
import { Play, Square } from "lucide-react";
import { useAction } from "../hooks/useApi";
import { useAuth } from "../hooks/useAuth";
import { useDevices, useSessions } from "../hooks/useLiveData";
import { api } from "../services/api";
import type { SessionType } from "../services/types";
import SessionPlayer from "./SessionPlayer";
import { EmptyState, ErrorBanner, Section, SessionStatusBadge, fmtTime, timeAgo } from "./ui";

const LABELS: Record<SessionType, string> = {
  screen: "Screen sharing",
  camera: "Camera",
  microphone: "Microphone",
  location: "Location sharing",
};

/**
 * Request / watch / stop consent-gated media sessions of the given types.
 * A request only *asks* the phone; the phone user must tap Allow (and, for screen
 * capture, also approve Android's MediaProjection dialog) before anything streams.
 */
export default function SessionWorkspace({ types }: { types: SessionType[] }) {
  const { can } = useAuth();
  const operate = can("operate");
  const devices = useDevices();
  const sessions = useSessions(types);
  const [deviceId, setDeviceId] = useState("");
  const action = useAction();

  const online = useMemo(() => (devices.data ?? []).filter((d) => d.online && d.status === "authorized"), [devices.data]);
  const byId = useMemo(() => new Map((devices.data ?? []).map((d) => [d.id, d])), [devices.data]);
  const list = sessions.data ?? [];
  const active = list.filter((s) => s.status === "active");
  const pending = list.filter((s) => s.status === "pending");
  const history = list.filter((s) => s.status !== "active" && s.status !== "pending");
  const target = deviceId || online[0]?.id || "";

  const request = (t: SessionType) =>
    action.run(async () => {
      if (!target) throw new Error("Select an online device first");
      await api.createSession(target, t);
    });

  return (
    <div className="space-y-6">
      {operate && (
        <Section title="Request a session">
          <ErrorBanner error={action.error} />
          <div className="flex flex-wrap items-end gap-3">
            <div className="min-w-64">
              <label className="label" htmlFor="device-select">Target device (online)</label>
              <select id="device-select" className="input" value={target} onChange={(e) => setDeviceId(e.target.value)}>
                {online.length === 0 && <option value="">No online devices</option>}
                {online.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.lab_identifier} · {d.manufacturer} {d.model}
                  </option>
                ))}
              </select>
            </div>
            {types
              .filter((t) => t !== "location" || types.length === 1)
              .map((t) => (
                <button key={t} className="btn-primary" disabled={!target || action.busy} onClick={() => void request(t)}>
                  <Play size={14} /> Request {LABELS[t].toLowerCase()}
                </button>
              ))}
          </div>
          <p className="mt-3 text-xs text-soc-muted">
            The phone shows an approval prompt. Nothing is captured until the person holding the device taps <b>Allow</b>
            {types.includes("screen") && " and confirms Android's screen-capture dialog"}. A persistent notification stays
            visible for the whole session, and either side can stop it at any time.
          </p>
        </Section>
      )}

      {pending.length > 0 && (
        <Section title="Awaiting on-device consent">
          <ul className="space-y-2">
            {pending.map((s) => (
              <li key={s.id} className="flex items-center justify-between rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm">
                <span>
                  {LABELS[s.session_type]} on <b>{byId.get(s.device_id)?.lab_identifier ?? s.device_id}</b> — requested by{" "}
                  {s.requested_by} {timeAgo(s.created_at)}
                </span>
                {operate && (
                  <button className="btn-ghost" onClick={() => void action.run(() => api.stopSession(s.id, "request cancelled"))}>
                    <Square size={13} /> Cancel
                  </button>
                )}
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title={`Active sessions (${active.length})`}>
        {active.length === 0 ? (
          <EmptyState title="No active sessions">Approved sessions stream here in real time over WebRTC.</EmptyState>
        ) : (
          <div className="grid gap-4 xl:grid-cols-2">
            {active.map((s) => (
              <div key={s.id}>
                <div className="mb-2 text-sm text-slate-300">
                  {LABELS[s.session_type]} · <b>{byId.get(s.device_id)?.lab_identifier}</b> · expires {fmtTime(s.expires_at)}
                </div>
                {s.session_type === "location" ? (
                  <div className="rounded-lg border border-soc-border p-4 text-sm text-soc-muted">
                    Location session active — see Live Monitoring for the track.
                  </div>
                ) : (
                  <SessionPlayer session={s} canOperate={operate} />
                )}
              </div>
            ))}
          </div>
        )}
      </Section>

      <Section title="Session history">
        {history.length === 0 ? (
          <EmptyState title="No past sessions" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr>
                  <th className="th">Type</th>
                  <th className="th">Device</th>
                  <th className="th">Status</th>
                  <th className="th">Initiated by</th>
                  <th className="th">Started</th>
                  <th className="th">Ended</th>
                  <th className="th">Reason</th>
                  <th className="th">Session ID</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-soc-border">
                {history.map((s) => (
                  <tr key={s.id}>
                    <td className="td">{LABELS[s.session_type]}</td>
                    <td className="td">{byId.get(s.device_id)?.lab_identifier ?? "—"}</td>
                    <td className="td"><SessionStatusBadge status={s.status} /></td>
                    <td className="td">{s.requested_by ?? s.initiated_by}</td>
                    <td className="td">{fmtTime(s.started_at)}</td>
                    <td className="td">{fmtTime(s.ended_at)}</td>
                    <td className="td text-soc-muted">{s.end_reason}</td>
                    <td className="td font-mono text-xs text-soc-muted">{s.id.slice(0, 8)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
    </div>
  );
}
