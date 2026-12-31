import { useEffect, useRef, useState, type FormEvent } from "react";
import { Bug, Play, Terminal } from "lucide-react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { useApi, useAction } from "../hooks/useApi";
import { useAuth } from "../hooks/useAuth";
import { useDevices } from "../hooks/useLiveData";
import { api } from "../services/api";
import type { ScenarioResult } from "../services/types";
import { Badge, EmptyState, ErrorBanner, PageHeader, SEVERITY_COLORS, Section, SeverityBadge, SimBanner, formatBytes, parseTime } from "../components/ui";

const tooltipStyle = { background: "#0f1623", border: "1px solid #1f2a3c", fontSize: 12 };

function MockTerminal({ deviceId }: { deviceId: string }) {
  const [lines, setLines] = useState<{ prompt?: string; text: string; tone?: string }[]>([
    { text: "Isolated reverse-shell SIMULATOR. Nothing you type is executed anywhere — outputs are canned." },
    { text: "Type 'help' for the supported command set." },
  ]);
  const [prompt, setPrompt] = useState("u0_a312@sim:/sdcard $");
  const [cmd, setCmd] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // braces matter: newer Chromium returns a Promise from scrollIntoView, which must not become the effect cleanup
    void endRef.current?.scrollIntoView({ block: "nearest" });
  }, [lines]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const c = cmd;
    setCmd("");
    if (c.trim() === "clear") {
      setLines([]);
      return;
    }
    setBusy(true);
    setLines((l) => [...l, { prompt, text: c }]);
    try {
      const r = await api.shell(c, deviceId || undefined);
      if (r.output) setLines((l) => [...l, { text: r.output, tone: r.severity === "high" ? "text-rose-300" : undefined }]);
      if (r.technique) setLines((l) => [...l, { text: `  ↳ logged as simulated ${r.technique} (${r.severity})`, tone: "text-violet-300" }]);
      setPrompt(r.prompt);
    } catch (err) {
      setLines((l) => [...l, { text: String(err), tone: "text-rose-300" }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-lg border border-soc-border bg-black p-3 font-mono text-xs" data-testid="mock-terminal">
      <div className="h-64 overflow-y-auto">
        {lines.map((l, i) => (
          <div key={i} className={`whitespace-pre-wrap ${l.tone ?? "text-emerald-300"}`}>
            {l.prompt && <span className="text-cyan-300">{l.prompt} </span>}
            {l.text}
          </div>
        ))}
        <div ref={endRef} />
      </div>
      <form onSubmit={submit} className="mt-2 flex items-center gap-2 border-t border-soc-border pt-2">
        <span className="text-cyan-300">{prompt}</span>
        <input className="flex-1 bg-transparent text-emerald-300 outline-none" value={cmd} onChange={(e) => setCmd(e.target.value)}
          maxLength={200} disabled={busy} aria-label="Simulated shell command" autoComplete="off" spellCheck={false} />
      </form>
    </div>
  );
}

function C2Visualization({ result, deviceId }: { result: ScenarioResult | null; deviceId: string }) {
  const telemetry = useApi(() => (deviceId ? api.telemetry(deviceId, 60) : Promise.resolve([])), [deviceId]);
  const real = (telemetry.data ?? [])
    .map((t) => parseTime(t.created_at)?.getTime() ?? 0)
    .map((t, i, arr) => (i === 0 ? null : { seq: i, interval: (t - arr[i - 1]) / 1000 }))
    .filter((x): x is { seq: number; interval: number } => !!x && x.interval < 600);
  const sim = (result?.beacons ?? []).map((b, i, arr) => ({ seq: b.seq, interval: i === 0 ? b.t : +(b.t - arr[i - 1].t).toFixed(1), bytes: b.bytes_out }));
  return (
    <div className="space-y-4">
      <svg viewBox="0 0 720 120" className="w-full" role="img" aria-label="C2 communication path">
        {[
          { x: 10, label: "Android app", sub: "beacon / telemetry" },
          { x: 190, label: "HTTPS + WSS", sub: "TLS 1.3 · JWT" },
          { x: 370, label: "Caddy proxy", sub: "rate limit · TLS" },
          { x: 550, label: "FastAPI C2-like API", sub: "auth · audit" },
        ].map((n, i) => (
          <g key={n.label}>
            <rect x={n.x} y={30} width={160} height={56} rx={10} fill="#0f1623" stroke="#22d3ee" strokeOpacity={0.5} />
            <text x={n.x + 80} y={54} textAnchor="middle" fill="#e2e8f0" fontSize={13}>{n.label}</text>
            <text x={n.x + 80} y={72} textAnchor="middle" fill="#8b98ad" fontSize={10}>{n.sub}</text>
            {i < 3 && <line x1={n.x + 160} y1={58} x2={n.x + 190} y2={58} stroke="#22d3ee" markerEnd="url(#arr)" />}
          </g>
        ))}
        <defs><marker id="arr" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#22d3ee" /></marker></defs>
      </svg>
      <div className="grid gap-4 lg:grid-cols-2">
        <div>
          <div className="mb-1 text-xs text-soc-muted">Synthetic RAT beacon intervals (30 s ±10 % jitter) — low jitter is a detection signal</div>
          <div className="h-48">
            {sim.length ? (
              <ResponsiveContainer>
                <ScatterChart>
                  <CartesianGrid stroke="#1f2a3c" />
                  <XAxis dataKey="seq" name="beacon" stroke="#64748b" fontSize={10} />
                  <YAxis dataKey="interval" name="interval s" stroke="#64748b" fontSize={10} domain={[20, 40]} />
                  <ZAxis dataKey="bytes" range={[20, 120]} />
                  <Tooltip contentStyle={tooltipStyle} />
                  <Scatter data={sim} fill="#a78bfa" />
                </ScatterChart>
              </ResponsiveContainer>
            ) : <EmptyState title="Run the C2 scenario to generate synthetic beacons" />}
          </div>
        </div>
        <div>
          <div className="mb-1 text-xs text-soc-muted">REAL lab heartbeat intervals of the selected device (authenticated, documented beaconing)</div>
          <div className="h-48">
            {real.length ? (
              <ResponsiveContainer>
                <LineChart data={real}>
                  <CartesianGrid stroke="#1f2a3c" />
                  <XAxis dataKey="seq" stroke="#64748b" fontSize={10} />
                  <YAxis stroke="#64748b" fontSize={10} />
                  <Tooltip contentStyle={tooltipStyle} />
                  <Line dataKey="interval" stroke="#22d3ee" dot={false} />
                </LineChart>
              </ResponsiveContainer>
            ) : <EmptyState title="Select a device with heartbeat history" />}
          </div>
        </div>
      </div>
    </div>
  );
}

function PermissionTimeline({ deviceId }: { deviceId: string }) {
  const events = useApi(() => api.events({ event_type: "permission", device_id: deviceId || undefined, limit: 200 }), [deviceId]);
  const sims = useApi(() => api.events({ event_type: "simulation.permission_timeline", limit: 50 }), []);
  const all = [...(events.data?.items ?? []), ...(sims.data?.items ?? [])].sort(
    (a, b) => (parseTime(a.created_at)?.getTime() ?? 0) - (parseTime(b.created_at)?.getTime() ?? 0),
  );
  if (!all.length) return <EmptyState title="No permission events yet">Grant/revoke a permission on the phone or run the permission timeline scenario.</EmptyState>;
  return (
    <ol className="relative max-h-80 overflow-y-auto border-l border-soc-border pl-5">
      {all.map((e) => (
        <li key={e.id} className="mb-3">
          <span className="absolute -left-1.5 mt-1.5 h-3 w-3 rounded-full" style={{ background: SEVERITY_COLORS[e.severity] }} />
          <div className="text-xs text-soc-muted">{parseTime(e.created_at)?.toLocaleString()} {e.simulated ? "· simulated" : "· real device"}</div>
          <div className="text-sm text-slate-200">{e.description}</div>
          {e.mitre_technique && <Badge tone="violet">{e.mitre_technique}</Badge>}
        </li>
      ))}
    </ol>
  );
}

export default function Simulations() {
  const { can } = useAuth();
  const scenarios = useApi(() => api.scenarios(), []);
  const mitre = useApi(() => api.mitre(), []);
  const devices = useDevices();
  const [deviceId, setDeviceId] = useState("");
  const [result, setResult] = useState<ScenarioResult | null>(null);
  const [c2, setC2] = useState<ScenarioResult | null>(null);
  const action = useAction();

  const run = (id: string) =>
    action.run(async () => {
      const r = await api.runScenario(id, deviceId || undefined);
      setResult(r);
      if (id === "c2_communication") setC2(r);
    });

  return (
    <div className="space-y-6">
      <PageHeader title="Attack Simulation Center" subtitle="Educational, synthetic demonstrations mapped to MITRE ATT&CK for Mobile"
        actions={
          <select className="input w-72" value={deviceId} onChange={(e) => setDeviceId(e.target.value)} aria-label="Simulation target">
            <option value="">Target: SIM-LAB-DEVICE (virtual)</option>
            {(devices.data ?? []).map((d) => <option key={d.id} value={d.id}>Tag events on {d.lab_identifier}</option>)}
          </select>
        } />
      <SimBanner />
      <ErrorBanner error={scenarios.error || action.error} />

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {(scenarios.data?.scenarios ?? []).map((s, i) => (
          <div key={s.id} className="card flex flex-col">
            <div className="flex items-center gap-2 text-xs text-soc-muted"><Bug size={14} className="text-violet-300" /> Demo {i + 1}</div>
            <div className="mt-1 font-semibold text-white">{s.title}</div>
            <p className="mt-1 flex-1 text-xs text-soc-muted">{s.summary}</p>
            <div className="mt-2 flex flex-wrap gap-1">{s.techniques.map((t) => <Badge key={t} tone="violet">{t}</Badge>)}</div>
            {can("operate") && (
              <button className="btn-primary mt-3 justify-center" disabled={action.busy} onClick={() => void run(s.id)}>
                <Play size={14} /> Run simulation
              </button>
            )}
          </div>
        ))}
      </div>

      {result && (
        <Section title={`Result · ${result.title} · run ${result.run_id}`}>
          <p className="mb-3 text-xs text-violet-200">{result.disclaimer}</p>
          <ol className="space-y-2">
            {result.timeline.map((s) => (
              <li key={s.step} className="grid gap-2 rounded-lg border border-soc-border bg-soc-panel2 p-3 md:grid-cols-[auto_1fr]">
                <div className="flex items-start gap-2">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-violet-500/20 text-xs text-violet-200">{s.step}</span>
                  <SeverityBadge severity={s.severity} />
                </div>
                <div>
                  <div className="text-sm text-white">{s.title} <Badge tone="violet">{s.technique}</Badge> <Badge>{s.phase}</Badge></div>
                  <div className="mt-1 grid gap-1 text-xs md:grid-cols-3">
                    <div><span className="text-soc-muted">Observable: </span>{s.observable}</div>
                    <div><span className="text-soc-muted">Detection: </span>{s.detection}</div>
                    <div><span className="text-soc-muted">Mitigation: </span>{s.mitigation}</div>
                  </div>
                </div>
              </li>
            ))}
          </ol>
          {result.cookies && (
            <div className="mt-4 overflow-x-auto">
              <div className="mb-2 text-sm font-semibold text-slate-300">Synthetic cookie jar</div>
              <table className="w-full text-xs">
                <thead><tr><th className="th">Domain</th><th className="th">Name</th><th className="th">Value (synthetic)</th><th className="th">Flags</th><th className="th">Exposed to</th><th className="th">Risk</th></tr></thead>
                <tbody className="divide-y divide-soc-border">
                  {result.cookies.map((c) => (
                    <tr key={c.domain + c.name}>
                      <td className="td">{c.domain}</td>
                      <td className="td font-mono">{c.name}</td>
                      <td className="td font-mono text-soc-muted">{c.value.slice(0, 22)}…</td>
                      <td className="td space-x-1">
                        <Badge tone={c.http_only ? "green" : "rose"}>HttpOnly {c.http_only ? "✓" : "✗"}</Badge>
                        <Badge tone={c.secure ? "green" : "rose"}>Secure {c.secure ? "✓" : "✗"}</Badge>
                        <Badge tone={c.same_site === "None" ? "rose" : "green"}>SameSite={c.same_site}</Badge>
                      </td>
                      <td className="td">{c.exposed_to.join("; ")}</td>
                      <td className="td"><Badge tone={c.risk_score >= 7 ? "rose" : c.risk_score >= 4 ? "amber" : "green"}>{c.risk_score}/10</Badge></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {result.listing && (
            <div className="mt-4 text-xs">
              <div className="mb-2 text-sm font-semibold text-slate-300">Synthetic enumerated files (what broad storage access would expose)</div>
              {result.listing.map((f) => <div key={f.path} className="font-mono">{f.path} <span className="text-soc-muted">({formatBytes(f.size_bytes)})</span></div>)}
            </div>
          )}
          {result.track && (
            <div className="mt-4">
              <div className="mb-2 text-sm font-semibold text-slate-300">Synthetic location track (20 fixes)</div>
              <svg viewBox="0 0 400 160" className="h-40 w-full rounded bg-soc-panel2">
                {(() => {
                  const t = result.track!;
                  const la = t.map((p) => p.lat), lo = t.map((p) => p.lon);
                  const [a, b, c, d] = [Math.min(...la), Math.max(...la), Math.min(...lo), Math.max(...lo)];
                  const pts = t.map((p) => `${((p.lon - c) / (d - c || 1)) * 380 + 10},${150 - ((p.lat - a) / (b - a || 1)) * 140}`);
                  return <polyline fill="none" stroke="#f43f5e" strokeWidth={2} points={pts.join(" ")} />;
                })()}
              </svg>
            </div>
          )}
        </Section>
      )}

      <div className="grid gap-4 xl:grid-cols-2">
        <Section title="Reverse shell simulation (isolated mock terminal)" actions={<Terminal size={16} className="text-soc-muted" />}>
          {can("operate") ? <MockTerminal deviceId={deviceId} /> : <EmptyState title="Analyst role required" />}
        </Section>
        <Section title="Permission abuse timeline">
          <PermissionTimeline deviceId={deviceId} />
        </Section>
      </div>

      <Section title="C2 communication visualization">
        <C2Visualization result={c2} deviceId={deviceId || devices.data?.[0]?.id || ""} />
      </Section>

      <Section title="MITRE ATT&CK for Mobile mapping">
        <p className="mb-3 text-xs text-soc-muted">{mitre.data?.note}</p>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead><tr><th className="th">Technique</th><th className="th">Lab module</th><th className="th">Demonstration</th><th className="th">Observable event</th><th className="th">Detection opportunity</th><th className="th">Mitigation</th></tr></thead>
            <tbody className="divide-y divide-soc-border">
              {(mitre.data?.techniques ?? []).map((t) => (
                <tr key={t.id} className="align-top">
                  <td className="td"><div className="font-mono text-violet-300">{t.id}</div><div>{t.name}</div><div className="text-soc-muted">{t.tactic}</div></td>
                  <td className="td">{t.lab_module}</td>
                  <td className="td text-soc-muted">{t.demonstration}</td>
                  <td className="td font-mono">{t.observable_event}</td>
                  <td className="td text-soc-muted">{t.detection}</td>
                  <td className="td text-soc-muted">{t.mitigation}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
    </div>
  );
}
