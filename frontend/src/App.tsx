import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { AuthProvider, useAuth } from "./hooks/useAuth";
import { LiveProvider } from "./hooks/useLive";
import DeviceInfo from "./pages/DeviceInfo";
import Devices from "./pages/Devices";
import Events from "./pages/Events";
import LiveMonitoring from "./pages/LiveMonitoring";
import Login from "./pages/Login";
import Media from "./pages/Media";
import Overview from "./pages/Overview";
import { MediaSessions, ScreenSharing } from "./pages/SessionPages";
import Settings from "./pages/Settings";
import Simulations from "./pages/Simulations";

function Shell() {
  const { user, loading } = useAuth();
  if (loading) return <div className="flex h-full items-center justify-center text-soc-muted">Loading…</div>;
  if (!user) return <Login />;
  return (
    <LiveProvider enabled={!!user}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Overview />} />
          <Route path="devices" element={<Devices />} />
          <Route path="device-info" element={<DeviceInfo />} />
          <Route path="live" element={<LiveMonitoring />} />
          <Route path="screen" element={<ScreenSharing />} />
          <Route path="media-sessions" element={<MediaSessions />} />
          <Route path="media" element={<Media />} />
          <Route path="events" element={<Events />} />
          <Route path="simulations" element={<Simulations />} />
          <Route path="settings" element={<Settings />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </LiveProvider>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Shell />
      </AuthProvider>
    </BrowserRouter>
  );
}
