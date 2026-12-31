import { NavLink, Outlet } from "react-router-dom";
import {
  Activity,
  Bug,
  Camera,
  Cpu,
  Images,
  LayoutDashboard,
  LogOut,
  MonitorSmartphone,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
} from "lucide-react";
import { useAuth } from "../hooks/useAuth";
import { useLive } from "../hooks/useLive";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/devices", label: "Devices", icon: Smartphone },
  { to: "/device-info", label: "Device Information", icon: Cpu },
  { to: "/live", label: "Live Monitoring", icon: Activity },
  { to: "/screen", label: "Screen Sharing", icon: MonitorSmartphone },
  { to: "/media-sessions", label: "Camera & Microphone", icon: Camera },
  { to: "/media", label: "Media Management", icon: Images },
  { to: "/events", label: "Security Events", icon: ShieldAlert },
  { to: "/simulations", label: "Attack Simulation", icon: Bug },
  { to: "/settings", label: "Settings", icon: Settings },
];

export default function Layout() {
  const { user, logout } = useAuth();
  const { status } = useLive();
  return (
    <div className="flex h-full">
      <aside className="hidden w-64 shrink-0 flex-col border-r border-soc-border bg-soc-panel2 md:flex">
        <div className="flex items-center gap-2 px-5 py-5">
          <ShieldCheck className="text-cyan-400" />
          <div>
            <div className="text-sm font-semibold text-white">Android Security Lab</div>
            <div className="text-[11px] uppercase tracking-widest text-soc-muted">SOC Console</div>
          </div>
        </div>
        <nav className="flex-1 space-y-0.5 px-3">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition ${
                  isActive ? "bg-cyan-500/10 text-cyan-300" : "text-slate-400 hover:bg-white/5 hover:text-slate-200"
                }`
              }
            >
              <Icon size={17} /> {label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-soc-border p-4 text-xs text-soc-muted">
          Educational lab · consent-based monitoring only
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-soc-border bg-soc-panel2/80 px-6 py-3 backdrop-blur">
          <nav className="flex gap-1 overflow-x-auto md:hidden">
            {NAV.map(({ to, icon: Icon, end, label }) => (
              <NavLink key={to} to={to} end={end} aria-label={label} className={({ isActive }) => `rounded-md p-2 ${isActive ? "text-cyan-300" : "text-slate-400"}`}>
                <Icon size={18} />
              </NavLink>
            ))}
          </nav>
          <div className="hidden items-center gap-2 text-xs md:flex">
            <span className={`h-2 w-2 rounded-full ${status === "open" ? "bg-emerald-400" : status === "connecting" ? "bg-amber-400" : "bg-rose-500"}`} />
            <span className="text-soc-muted">Realtime: {status === "open" ? "connected" : status}</span>
          </div>
          <div className="flex items-center gap-3 text-sm">
            <span className="text-slate-300">{user?.username}</span>
            <span className="rounded bg-white/5 px-2 py-0.5 text-xs uppercase text-soc-muted">{user?.role}</span>
            <button className="btn-ghost" onClick={() => void logout()} aria-label="Sign out">
              <LogOut size={15} /> Sign out
            </button>
          </div>
        </header>
        <main className="flex-1 overflow-y-auto px-6 py-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
