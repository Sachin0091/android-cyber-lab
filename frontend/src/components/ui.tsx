import type { ReactNode } from "react";
import { AlertTriangle, Inbox } from "lucide-react";
import type { Severity } from "../services/types";

export function formatBytes(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(v >= 10 || i === 0 ? 0 : 1)} ${units[i]}`;
}

export function parseTime(s: string | null | undefined): Date | null {
  if (!s) return null;
  // backend may return naive UTC timestamps (SQLite) - treat as UTC
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : s + "Z");
}

export function fmtTime(s: string | null | undefined): string {
  const d = parseTime(s);
  return d ? d.toLocaleString() : "—";
}

export function timeAgo(s: string | null | undefined): string {
  const d = parseTime(s);
  if (!d) return "never";
  const sec = Math.round((Date.now() - d.getTime()) / 1000);
  if (sec < 5) return "just now";
  if (sec < 60) return `${sec}s ago`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ago`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}h ago`;
  return `${Math.floor(sec / 86400)}d ago`;
}

export const SEVERITY_COLORS: Record<Severity, string> = {
  info: "#64748b",
  low: "#38bdf8",
  medium: "#f59e0b",
  high: "#f43f5e",
  critical: "#c026d3",
};

const sevClass: Record<Severity, string> = {
  info: "bg-slate-500/15 text-slate-300 ring-slate-500/30",
  low: "bg-sky-500/15 text-sky-300 ring-sky-500/30",
  medium: "bg-amber-500/15 text-amber-300 ring-amber-500/30",
  high: "bg-rose-500/15 text-rose-300 ring-rose-500/30",
  critical: "bg-fuchsia-500/15 text-fuchsia-300 ring-fuchsia-500/30",
};

export function SeverityBadge({ severity }: { severity: Severity }) {
  return (
    <span className={`inline-flex rounded-md px-2 py-0.5 text-xs font-semibold uppercase ring-1 ${sevClass[severity]}`}>
      {severity}
    </span>
  );
}

export function Badge({ children, tone = "slate" }: { children: ReactNode; tone?: "slate" | "cyan" | "green" | "amber" | "rose" | "violet" }) {
  const tones = {
    slate: "bg-slate-500/15 text-slate-300 ring-slate-500/30",
    cyan: "bg-cyan-500/15 text-cyan-300 ring-cyan-500/30",
    green: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30",
    amber: "bg-amber-500/15 text-amber-300 ring-amber-500/30",
    rose: "bg-rose-500/15 text-rose-300 ring-rose-500/30",
    violet: "bg-violet-500/15 text-violet-300 ring-violet-500/30",
  };
  return <span className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium ring-1 ${tones[tone]}`}>{children}</span>;
}

export function StatusDot({ online, label }: { online: boolean; label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm">
      <span className="relative flex h-2.5 w-2.5">
        {online && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />}
        <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${online ? "bg-emerald-400" : "bg-slate-600"}`} />
      </span>
      {label ?? (online ? "Online" : "Offline")}
    </span>
  );
}

export function SessionStatusBadge({ status }: { status: string }) {
  const tone = ({ active: "green", pending: "amber", denied: "rose", failed: "rose", expired: "slate", stopped: "slate" } as const)[
    status as "active"
  ] ?? "slate";
  return <Badge tone={tone}>{status}</Badge>;
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-white">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-soc-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function StatCard({ label, value, icon, tone = "cyan", hint }: { label: string; value: ReactNode; icon: ReactNode; tone?: "cyan" | "green" | "amber" | "rose" | "violet"; hint?: string }) {
  const tones = {
    cyan: "text-cyan-300 bg-cyan-500/10",
    green: "text-emerald-300 bg-emerald-500/10",
    amber: "text-amber-300 bg-amber-500/10",
    rose: "text-rose-300 bg-rose-500/10",
    violet: "text-violet-300 bg-violet-500/10",
  };
  return (
    <div className="card flex items-center gap-4">
      <div className={`rounded-lg p-3 ${tones[tone]}`}>{icon}</div>
      <div>
        <div className="text-xs font-medium uppercase tracking-wide text-soc-muted">{label}</div>
        <div className="text-2xl font-semibold text-white" data-testid={`stat-${label}`}>{value}</div>
        {hint && <div className="text-xs text-soc-muted">{hint}</div>}
      </div>
    </div>
  );
}

export function ErrorBanner({ error }: { error: string | null | undefined }) {
  if (!error) return null;
  return (
    <div role="alert" className="mb-4 flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">
      <AlertTriangle size={16} /> {error}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-10 text-center text-soc-muted">
      <Inbox size={28} />
      <div className="font-medium text-slate-300">{title}</div>
      {children && <div className="max-w-md text-sm">{children}</div>}
    </div>
  );
}

export function SimBanner() {
  return (
    <div className="mb-4 rounded-lg border border-violet-500/40 bg-violet-500/10 px-3 py-2 text-sm text-violet-200">
      <strong>Simulation module.</strong> Everything here uses synthetic data generated by the server. Simulated events are
      flagged and do <em>not</em> indicate a real compromise.
    </div>
  );
}

export function Section({ title, actions, children, className = "" }: { title: string; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}
