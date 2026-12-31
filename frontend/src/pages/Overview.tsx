import { useRef } from "react";
import { Activity, AlertOctagon, ListChecks, Radio, Smartphone } from "lucide-react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApi } from "../hooks/useApi";
import { useLive, useLiveMessages } from "../hooks/useLive";
import { api } from "../services/api";
import type { Severity } from "../services/types";
import { ErrorBanner, PageHeader, SEVERITY_COLORS, Section, SeverityBadge, StatCard, timeAgo } from "../components/ui";

const SEVS: Severity[] = ["info", "low", "medium", "high", "critical"];
const tooltipStyle = { background: "#0f1623", border: "1px solid #1f2a3c", borderRadius: 8, fontSize: 12 };

export default function Overview() {
  const q = useApi(() => api.overview(), []);
  const { liveEvents } = useLive();
  const debounce = useRef<number | undefined>(undefined);
  useLiveMessages(["event.new", "session.update", "device.status", "alert.new", "device.registered"], () => {
    window.clearTimeout(debounce.current);
    debounce.current = window.setTimeout(() => void q.reload(), 800);
  });
  const d = q.data;
  const recent = [...liveEvents, ...(d?.recent_events ?? [])].filter((e, i, arr) => arr.findIndex((x) => x.id === e.id) === i).slice(0, 12);

  return (
    <div>
      <PageHeader title="Overview" subtitle="Real-time posture of the Android Security Lab" />
      <ErrorBanner error={q.error} />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCard label="Registered devices" value={d?.total_devices ?? "—"} icon={<Smartphone />} />
        <StatCard label="Online devices" value={d?.online_devices ?? "—"} icon={<Radio />} tone="green" />
        <StatCard label="Active sessions" value={d?.active_sessions ?? "—"} icon={<Activity />} tone="violet"
          hint={d ? Object.entries(d.active_by_type).map(([k, v]) => `${k}: ${v}`).join(" · ") || "none" : undefined} />
        <StatCard label="Security events" value={d?.total_events ?? "—"} icon={<ListChecks />} tone="amber" />
        <StatCard label="High-severity alerts" value={d?.open_high_alerts ?? "—"} icon={<AlertOctagon />} tone="rose" hint="open" />
      </div>

      <div className="mt-6 grid gap-4 xl:grid-cols-3">
        <Section title="Events · last 24 h" className="xl:col-span-2">
          <div className="h-64">
            <ResponsiveContainer>
              <AreaChart data={d?.events_timeline ?? []}>
                <CartesianGrid stroke="#1f2a3c" strokeDasharray="3 3" />
                <XAxis dataKey="hour" stroke="#64748b" fontSize={11} />
                <YAxis stroke="#64748b" fontSize={11} allowDecimals={false} />
                <Tooltip contentStyle={tooltipStyle} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                {SEVS.map((s) => (
                  <Area key={s} type="monotone" dataKey={s} stackId="1" stroke={SEVERITY_COLORS[s]} fill={SEVERITY_COLORS[s]} fillOpacity={0.35} />
                ))}
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </Section>
        <Section title="Severity distribution">
          <div className="h-64">
            <ResponsiveContainer>
              <PieChart>
                <Pie data={d?.severity_distribution ?? []} dataKey="count" nameKey="severity" innerRadius={55} outerRadius={90} paddingAngle={2}>
                  {(d?.severity_distribution ?? []).map((s) => (
                    <Cell key={s.severity} fill={SEVERITY_COLORS[s.severity]} />
                  ))}
                </Pie>
                <Tooltip contentStyle={tooltipStyle} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </Section>
      </div>

      <div className="mt-6 grid gap-4 xl:grid-cols-3">
        <Section title="Recent device activity" className="xl:col-span-2">
          <ul className="divide-y divide-soc-border">
            {recent.length === 0 && <li className="py-6 text-center text-sm text-soc-muted">No activity yet</li>}
            {recent.map((e) => (
              <li key={e.id} className="flex items-start gap-3 py-2">
                <SeverityBadge severity={e.severity} />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm text-slate-200">{e.description}</div>
                  <div className="text-xs text-soc-muted">
                    {e.event_type} {e.mitre_technique && `· ${e.mitre_technique}`} {e.simulated && "· simulated"}
                  </div>
                </div>
                <span className="shrink-0 text-xs text-soc-muted">{timeAgo(e.created_at)}</span>
              </li>
            ))}
          </ul>
        </Section>
        <Section title="Event categories (24 h)">
          <div className="h-64">
            <ResponsiveContainer>
              <BarChart data={d?.category_distribution ?? []} layout="vertical">
                <XAxis type="number" stroke="#64748b" fontSize={11} allowDecimals={false} />
                <YAxis type="category" dataKey="category" stroke="#64748b" fontSize={11} width={80} />
                <Tooltip contentStyle={tooltipStyle} />
                <Bar dataKey="count" fill="#22d3ee" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Section>
      </div>
    </div>
  );
}
