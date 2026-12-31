import { useState, type FormEvent } from "react";
import { Copy, KeyRound, OctagonX, Plus, ShieldOff, UserPlus } from "lucide-react";
import { useApi, useAction } from "../hooks/useApi";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";
import type { EnrollmentToken, Role } from "../services/types";
import { Badge, EmptyState, ErrorBanner, PageHeader, Section, fmtTime, timeAgo } from "../components/ui";

function ServerConfig() {
  const s = useApi(() => api.settings(), []);
  const h = useApi(() => api.health(), []);
  const d = s.data;
  return (
    <Section title="Server configuration">
      <ErrorBanner error={s.error} />
      {d && (
        <div className="grid gap-x-8 text-sm md:grid-cols-2">
          {[
            ["Environment", d.environment],
            ["Version", d.version],
            ["Public URL", d.public_base_url],
            ["Health", h.data ? `${h.data.status} (db ${h.data.database}, redis ${h.data.redis})` : "…"],
            ["Operator token lifetime", `${d.access_token_minutes} min`],
            ["Device token lifetime", `${d.device_token_minutes} min`],
            ["WS ticket lifetime", `${d.ws_ticket_seconds} s (single use)`],
            ["Max session duration", `${d.session_max_minutes} min`],
            ["Consent timeout", `${d.session_consent_seconds} s`],
            ["Offline after", `${d.device_offline_seconds} s without heartbeat`],
            ["Upload limit", `${d.max_upload_mb} MB`],
            ["Rate limits / min", Object.entries(d.rate_limits).map(([k, v]) => `${k.replace("_per_minute", "")}: ${v}`).join(", ")],
            ["STUN", d.stun_configured ? "configured" : "not configured"],
            ["TURN", d.turn_configured ? d.turn_urls.join(", ") : "not configured (same-network only)"],
          ].map(([k, v]) => (
            <div key={k} className="flex justify-between border-b border-soc-border/60 py-1.5">
              <span className="text-soc-muted">{k}</span>
              <span className="text-right">{v}</span>
            </div>
          ))}
        </div>
      )}
    </Section>
  );
}

function DeviceAuthorization() {
  const tokens = useApi(() => api.enrollmentTokens(), []);
  const action = useAction();
  const [label, setLabel] = useState("Lab phone");
  const [uses, setUses] = useState(1);
  const [ttl, setTtl] = useState(60);
  const [created, setCreated] = useState<EnrollmentToken | null>(null);

  const create = (e: FormEvent) => {
    e.preventDefault();
    void action.run(async () => {
      const t = await api.createEnrollment(label, uses, ttl);
      setCreated(t);
      await tokens.reload();
    });
  };

  return (
    <Section title="Device authorization (enrollment codes)">
      <ErrorBanner error={action.error || tokens.error} />
      <form onSubmit={create} className="flex flex-wrap items-end gap-3">
        <div><label className="label" htmlFor="enr-label">Label</label><input id="enr-label" className="input" value={label} onChange={(e) => setLabel(e.target.value)} maxLength={120} /></div>
        <div><label className="label" htmlFor="enr-uses">Max uses</label><input id="enr-uses" type="number" min={1} max={50} className="input w-24" value={uses} onChange={(e) => setUses(+e.target.value)} /></div>
        <div><label className="label" htmlFor="enr-ttl">Valid (min)</label><input id="enr-ttl" type="number" min={5} max={10080} className="input w-28" value={ttl} onChange={(e) => setTtl(+e.target.value)} /></div>
        <button className="btn-primary" disabled={action.busy}><Plus size={14} /> Create code</button>
      </form>
      {created?.token && (
        <div className="mt-4 rounded-lg border border-cyan-500/40 bg-cyan-500/10 p-3">
          <div className="text-xs text-cyan-200">Enter this code in the Android app. It is shown only once.</div>
          <div className="mt-1 flex items-center gap-3">
            <code className="text-2xl tracking-widest text-white" data-testid="enrollment-code">{created.token}</code>
            <button className="btn-ghost" onClick={() => void navigator.clipboard?.writeText(created.token ?? "")}><Copy size={14} /> Copy</button>
          </div>
        </div>
      )}
      <table className="mt-4 w-full">
        <thead><tr><th className="th">Label</th><th className="th">Uses</th><th className="th">Expires</th><th className="th">Status</th><th className="th" /></tr></thead>
        <tbody className="divide-y divide-soc-border">
          {(tokens.data ?? []).map((t) => {
            const expired = new Date(t.expires_at.endsWith("Z") || t.expires_at.includes("+") ? t.expires_at : t.expires_at + "Z") < new Date();
            const st = t.revoked ? "revoked" : expired ? "expired" : t.uses >= t.max_uses ? "used" : "active";
            return (
              <tr key={t.id}>
                <td className="td">{t.label}</td>
                <td className="td">{t.uses}/{t.max_uses}</td>
                <td className="td">{fmtTime(t.expires_at)}</td>
                <td className="td"><Badge tone={st === "active" ? "green" : "slate"}>{st}</Badge></td>
                <td className="td text-right">
                  {st === "active" && (
                    <button className="btn-ghost" onClick={() => void action.run(async () => { await api.revokeEnrollment(t.id); await tokens.reload(); })}>
                      <ShieldOff size={13} /> Revoke
                    </button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-soc-muted">Revoke an enrolled phone from Device Management; its tokens stop working immediately.</p>
    </Section>
  );
}

function Users() {
  const { user: me } = useAuth();
  const users = useApi(() => api.users(), []);
  const action = useAction();
  const [form, setForm] = useState({ username: "", password: "", role: "analyst" as Role });

  return (
    <Section title="User management">
      <ErrorBanner error={action.error || users.error} />
      <form className="mb-4 flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          void action.run(async () => {
            await api.createUser(form.username, form.password, form.role);
            setForm({ username: "", password: "", role: "analyst" });
            await users.reload();
          });
        }}>
        <div><label className="label" htmlFor="nu-name">Username</label><input id="nu-name" className="input" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required minLength={3} /></div>
        <div><label className="label" htmlFor="nu-pass">Password (≥10)</label><input id="nu-pass" type="password" className="input" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required minLength={10} /></div>
        <div><label className="label" htmlFor="nu-role">Role</label>
          <select id="nu-role" className="input" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
            <option value="admin">admin</option><option value="analyst">analyst</option><option value="viewer">viewer</option>
          </select>
        </div>
        <button className="btn-primary" disabled={action.busy}><UserPlus size={14} /> Add user</button>
      </form>
      <table className="w-full">
        <thead><tr><th className="th">User</th><th className="th">Role</th><th className="th">Status</th><th className="th">Last login</th><th className="th" /></tr></thead>
        <tbody className="divide-y divide-soc-border">
          {(users.data ?? []).map((u) => (
            <tr key={u.id}>
              <td className="td">{u.username}</td>
              <td className="td">
                <select className="input w-32" value={u.role} disabled={u.id === me?.id}
                  onChange={(e) => void action.run(async () => { await api.updateUser(u.id, { role: e.target.value as Role }); await users.reload(); })}>
                  <option value="admin">admin</option><option value="analyst">analyst</option><option value="viewer">viewer</option>
                </select>
              </td>
              <td className="td"><Badge tone={u.is_active ? "green" : "rose"}>{u.is_active ? "active" : "disabled"}</Badge></td>
              <td className="td">{timeAgo(u.last_login_at)}</td>
              <td className="td text-right">
                {u.id !== me?.id && (
                  <button className="btn-ghost" onClick={() => void action.run(async () => { await api.updateUser(u.id, { is_active: !u.is_active }); await users.reload(); })}>
                    {u.is_active ? "Disable" : "Enable"}
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  );
}

function SecuritySettings() {
  const { logout } = useAuth();
  const action = useAction();
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <Section title="Security settings & session termination">
      <ErrorBanner error={action.error} />
      {msg && <div className="mb-3 text-sm text-emerald-300">{msg}</div>}
      <form className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          void action.run(async () => {
            await api.changePassword(cur, next);
            setMsg("Password changed — all sessions were signed out.");
            await logout();
          });
        }}>
        <div><label className="label" htmlFor="cp-cur">Current password</label><input id="cp-cur" type="password" className="input" value={cur} onChange={(e) => setCur(e.target.value)} required /></div>
        <div><label className="label" htmlFor="cp-new">New password (≥10)</label><input id="cp-new" type="password" className="input" value={next} onChange={(e) => setNext(e.target.value)} required minLength={10} /></div>
        <button className="btn-ghost" disabled={action.busy}><KeyRound size={14} /> Change password</button>
      </form>
      <div className="mt-4 flex flex-wrap gap-3">
        <button className="btn-ghost" onClick={() => void action.run(async () => { await api.revokeAll(); await logout(); })}>
          <ShieldOff size={14} /> Sign out all my sessions
        </button>
        <button className="btn-danger"
          onClick={() => {
            if (confirm("Stop ALL pending and active monitoring sessions on every device?"))
              void action.run(async () => { const r = await api.stopAllSessions(); setMsg(`Stopped ${r.length} session(s).`); });
          }}>
          <OctagonX size={14} /> Emergency stop: terminate all monitoring sessions
        </button>
      </div>
    </Section>
  );
}

function AuditLogs() {
  const [filter, setFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const logs = useApi(() => api.auditLogs({ action: filter || undefined, limit: 50, offset }), [filter, offset]);
  return (
    <Section title={`Audit logs (${logs.data?.total ?? 0})`}
      actions={<input className="input w-60" placeholder="Filter action prefix…" value={filter} onChange={(e) => { setOffset(0); setFilter(e.target.value); }} aria-label="Audit filter" />}>
      <ErrorBanner error={logs.error} />
      {(logs.data?.items ?? []).length === 0 ? <EmptyState title="No audit entries" /> : (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead><tr><th className="th">Time</th><th className="th">Actor</th><th className="th">Action</th><th className="th">Target</th><th className="th">Outcome</th><th className="th">IP</th><th className="th">Details</th></tr></thead>
            <tbody className="divide-y divide-soc-border">
              {(logs.data?.items ?? []).map((l) => (
                <tr key={l.id}>
                  <td className="td whitespace-nowrap">{fmtTime(l.created_at)}</td>
                  <td className="td">{l.actor_type}:{l.actor_id}</td>
                  <td className="td font-mono">{l.action}</td>
                  <td className="td">{l.target_type ? `${l.target_type}:${(l.target_id ?? "").slice(0, 12)}` : ""}</td>
                  <td className="td"><Badge tone={l.outcome === "success" ? "green" : "rose"}>{l.outcome}</Badge></td>
                  <td className="td font-mono">{l.ip}</td>
                  <td className="td max-w-xs truncate font-mono text-soc-muted" title={JSON.stringify(l.details)}>{JSON.stringify(l.details)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="mt-2 flex justify-end gap-2">
        <button className="btn-ghost" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>Prev</button>
        <button className="btn-ghost" disabled={offset + 50 >= (logs.data?.total ?? 0)} onClick={() => setOffset(offset + 50)}>Next</button>
      </div>
    </Section>
  );
}

export default function Settings() {
  const { can } = useAuth();
  return (
    <div className="space-y-6">
      <PageHeader title="Settings" subtitle="Server configuration, users, device authorization, security and audit" />
      <ServerConfig />
      <SecuritySettings />
      {can("admin") ? (
        <>
          <DeviceAuthorization />
          <Users />
          <AuditLogs />
        </>
      ) : (
        <div className="card text-sm text-soc-muted">User management, device authorization and audit logs require the admin role.</div>
      )}
    </div>
  );
}
