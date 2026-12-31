import { Link } from "react-router-dom";
import { BatteryCharging, RefreshCw } from "lucide-react";
import { useAction } from "../hooks/useApi";
import { useAuth } from "../hooks/useAuth";
import { useDevices } from "../hooks/useLiveData";
import { api } from "../services/api";
import { Badge, EmptyState, ErrorBanner, PageHeader, Section, StatusDot, fmtTime, timeAgo } from "../components/ui";

export default function Devices() {
  const { can } = useAuth();
  const devices = useDevices();
  const action = useAction();
  const list = devices.data ?? [];

  return (
    <div>
      <PageHeader
        title="Device Management"
        subtitle="Enrolled lab phones. New phones enrol with a one-time code from Settings → Device authorization."
        actions={<button className="btn-ghost" onClick={() => void devices.reload()}><RefreshCw size={14} /> Refresh</button>}
      />
      <ErrorBanner error={devices.error || action.error} />
      <Section title={`Devices (${list.length})`}>
        {list.length === 0 ? (
          <EmptyState title="No devices enrolled yet">
            Create an enrollment code in <Link className="text-cyan-300 underline" to="/settings">Settings</Link>, then enter it in the
            Android Security Lab app on the phone.
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr>
                  <th className="th">Device identifier</th>
                  <th className="th">Model</th>
                  <th className="th">Android</th>
                  <th className="th">Connection</th>
                  <th className="th">Battery</th>
                  <th className="th">Last heartbeat</th>
                  <th className="th">Registered</th>
                  <th className="th">Authorization</th>
                  {can("admin") && <th className="th">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-soc-border">
                {list.map((d) => (
                  <tr key={d.id} className="hover:bg-white/[0.02]">
                    <td className="td">
                      <Link to={`/device-info?id=${d.id}`} className="font-mono text-cyan-300 hover:underline">{d.lab_identifier}</Link>
                      <div className="text-xs text-soc-muted">{d.display_name}</div>
                    </td>
                    <td className="td">{d.manufacturer} {d.model}</td>
                    <td className="td">{d.android_version} <span className="text-soc-muted">(API {d.sdk_int})</span></td>
                    <td className="td"><StatusDot online={d.online} /></td>
                    <td className="td">
                      {d.battery_level ?? "—"}%{" "}
                      {d.charging && <BatteryCharging size={14} className="inline text-emerald-400" />}
                    </td>
                    <td className="td" title={fmtTime(d.last_heartbeat_at)}>{timeAgo(d.last_heartbeat_at)}</td>
                    <td className="td">{fmtTime(d.registered_at)}</td>
                    <td className="td"><Badge tone={d.status === "authorized" ? "green" : "rose"}>{d.status}</Badge></td>
                    {can("admin") && (
                      <td className="td space-x-2 whitespace-nowrap">
                        {d.status === "authorized" ? (
                          <button className="btn-ghost text-rose-300" disabled={action.busy}
                            onClick={() => void action.run(async () => { await api.revokeDevice(d.id); await devices.reload(); })}>
                            Revoke
                          </button>
                        ) : (
                          <button className="btn-ghost" disabled={action.busy}
                            onClick={() => void action.run(async () => { await api.authorizeDevice(d.id); await devices.reload(); })}>
                            Re-authorize
                          </button>
                        )}
                        <button className="btn-ghost" disabled={action.busy}
                          onClick={() => {
                            if (confirm(`Delete ${d.lab_identifier} and all its data? This cannot be undone.`))
                              void action.run(async () => { await api.deleteDevice(d.id); await devices.reload(); });
                          }}>
                          Delete
                        </button>
                      </td>
                    )}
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
