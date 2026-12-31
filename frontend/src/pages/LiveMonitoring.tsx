import { useEffect, useState } from "react";
import { api } from "../services/api";
import { MapPin } from "lucide-react";
import { useLive, useLiveMessages } from "../hooks/useLive";
import { useDevices, useSessions } from "../hooks/useLiveData";
import type { LocationPoint } from "../services/types";
import SessionWorkspace from "../components/SessionWorkspace";
import { Badge, EmptyState, PageHeader, Section, SeverityBadge, StatusDot, timeAgo } from "../components/ui";

function Track({ points }: { points: LocationPoint[] }) {
  if (points.length === 0) return <EmptyState title="No location updates yet" />;
  const lats = points.map((p) => p.latitude);
  const lons = points.map((p) => p.longitude);
  const [minLat, maxLat, minLon, maxLon] = [Math.min(...lats), Math.max(...lats), Math.min(...lons), Math.max(...lons)];
  const pad = 0.0005;
  const x = (lon: number) => ((lon - minLon + pad) / (maxLon - minLon + 2 * pad)) * 400;
  const y = (lat: number) => 200 - ((lat - minLat + pad) / (maxLat - minLat + 2 * pad)) * 200;
  const last = points[points.length - 1];
  return (
    <div>
      <svg viewBox="0 0 400 200" className="h-48 w-full rounded-lg bg-soc-panel2" role="img" aria-label="Location track">
        <polyline fill="none" stroke="#22d3ee" strokeWidth="2" points={points.map((p) => `${x(p.longitude)},${y(p.latitude)}`).join(" ")} />
        <circle cx={x(last.longitude)} cy={y(last.latitude)} r="5" fill="#f43f5e" />
      </svg>
      <div className="mt-2 flex items-center justify-between text-xs text-soc-muted">
        <span>
          Last fix {last.latitude.toFixed(5)}, {last.longitude.toFixed(5)} ±{Math.round(last.accuracy_m ?? 0)} m · {timeAgo(last.recorded_at)}
        </span>
        <a className="text-cyan-300 underline" target="_blank" rel="noreferrer noopener"
          href={`https://www.openstreetmap.org/?mlat=${last.latitude}&mlon=${last.longitude}#map=17/${last.latitude}/${last.longitude}`}>
          Open in OpenStreetMap
        </a>
      </div>
    </div>
  );
}

export default function LiveMonitoring() {
  const devices = useDevices();
  const sessions = useSessions();
  const { liveEvents, status } = useLive();
  const [points, setPoints] = useState<Record<string, LocationPoint[]>>({});

  useLiveMessages(["location.update"], (m) => {
    if (m.type !== "location.update") return;
    setPoints((prev) => ({ ...prev, [m.session_id]: [...(prev[m.session_id] ?? []), m].slice(-500) }));
  });

  const active = (sessions.data ?? []).filter((s) => s.status === "active");
  const locationSessions = active.filter((s) => s.session_type === "location");
  const locKey = locationSessions.map((s) => s.id).join(",");

  useEffect(() => {
    // backfill points recorded before this page was opened
    locationSessions.forEach((s) => {
      void api.locations(s.device_id, s.id).then((pts) =>
        setPoints((prev) => ({ ...prev, [s.id]: [...pts, ...(prev[s.id] ?? [])].filter((p, i, a) => a.findIndex((q) => q.recorded_at === p.recorded_at) === i) })),
      );
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [locKey]);
  const list = devices.data ?? [];

  return (
    <div className="space-y-6">
      <PageHeader title="Live Monitoring" subtitle="Real-time telemetry, active consented sessions and the live event stream"
        actions={<Badge tone={status === "open" ? "green" : "amber"}>stream {status}</Badge>} />

      <div className="grid gap-4 md:grid-cols-4">
        {(["screen", "camera", "microphone", "location"] as const).map((t) => (
          <div key={t} className="card">
            <div className="text-xs uppercase tracking-wide text-soc-muted">{t} sessions</div>
            <div className="mt-1 flex items-center gap-2 text-2xl font-semibold text-white">
              {active.filter((s) => s.session_type === t).length}
              {active.some((s) => s.session_type === t) && <span className="h-2 w-2 animate-pulse rounded-full bg-rose-500" />}
            </div>
          </div>
        ))}
      </div>

      <Section title="Live telemetry">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {list.map((d) => (
            <div key={d.id} className="rounded-lg border border-soc-border bg-soc-panel2 p-3">
              <div className="flex items-center justify-between">
                <span className="font-mono text-sm text-cyan-300">{d.lab_identifier}</span>
                <StatusDot online={d.online} />
              </div>
              <div className="mt-2 grid grid-cols-3 gap-2 text-center text-xs">
                <div><div className="text-soc-muted">Battery</div><div className="text-lg text-white">{d.battery_level ?? "—"}%</div></div>
                <div><div className="text-soc-muted">Network</div><div className="text-lg text-white">{d.network_type ?? "—"}</div></div>
                <div><div className="text-soc-muted">Heartbeat</div><div className="text-sm text-white">{timeAgo(d.last_heartbeat_at)}</div></div>
              </div>
              <div className="mt-2 flex flex-wrap gap-1">
                {active.filter((s) => s.device_id === d.id).map((s) => <Badge key={s.id} tone="rose">● {s.session_type}</Badge>)}
              </div>
            </div>
          ))}
          {list.length === 0 && <EmptyState title="No devices" />}
        </div>
      </Section>

      <div className="grid gap-4 xl:grid-cols-2">
        <Section title="Location sharing sessions">
          {locationSessions.length === 0 ? (
            <EmptyState title="No active location session">Request one below; the phone user must approve it.</EmptyState>
          ) : (
            locationSessions.map((s) => (
              <div key={s.id} className="mb-4">
                <div className="mb-1 flex items-center gap-2 text-sm"><MapPin size={14} className="text-rose-400" />
                  {list.find((d) => d.id === s.device_id)?.lab_identifier}</div>
                <Track points={points[s.id] ?? []} />
              </div>
            ))
          )}
        </Section>
        <Section title="Live event stream">
          <ul className="max-h-80 divide-y divide-soc-border overflow-y-auto" aria-live="polite">
            {liveEvents.length === 0 && <li className="py-6 text-center text-sm text-soc-muted">Waiting for events…</li>}
            {liveEvents.map((e) => (
              <li key={e.id} className="flex items-start gap-2 py-1.5 text-sm">
                <SeverityBadge severity={e.severity} />
                <span className="flex-1">{e.description}</span>
                <span className="text-xs text-soc-muted">{timeAgo(e.created_at)}</span>
              </li>
            ))}
          </ul>
        </Section>
      </div>

      <SessionWorkspace types={["location"]} />
    </div>
  );
}
