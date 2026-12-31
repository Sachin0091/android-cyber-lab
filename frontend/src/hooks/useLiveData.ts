import { useApi } from "./useApi";
import { useLiveMessages } from "./useLive";
import { api } from "../services/api";
import type { Device, MonitoringSession, SessionType } from "../services/types";

/** Device list kept fresh by realtime status/telemetry pushes. */
export function useDevices() {
  const q = useApi(() => api.devices(), []);
  useLiveMessages(["device.status", "device.telemetry", "device.registered"], (m) => {
    q.setData((prev) => {
      if (!prev) return prev;
      if (m.type === "device.registered") return [m.device, ...prev.filter((d) => d.id !== m.device.id)];
      return prev.map((d): Device => {
        if (m.type === "device.status" && d.id === m.device_id) return { ...d, online: m.online };
        if (m.type === "device.telemetry" && d.id === m.device_id) {
          const t = m.telemetry as Partial<Device> & { last_heartbeat_at?: string };
          return {
            ...d,
            online: true,
            battery_level: t.battery_level ?? d.battery_level,
            charging: t.charging ?? d.charging,
            network_type: t.network_type ?? d.network_type,
            storage_free_bytes: t.storage_free_bytes ?? d.storage_free_bytes,
            storage_total_bytes: t.storage_total_bytes ?? d.storage_total_bytes,
            permissions: (t.permissions as Record<string, string>) ?? d.permissions,
            last_heartbeat_at: t.last_heartbeat_at ?? d.last_heartbeat_at,
            telemetry: { ...d.telemetry, ...m.telemetry },
          };
        }
        return d;
      });
    });
  });
  return q;
}

/** Sessions (optionally filtered by type/device) kept fresh by session.update pushes. */
export function useSessions(types?: SessionType[], deviceId?: string) {
  const key = (types ?? []).join(",");
  const q = useApi(async () => {
    const all = await api.sessions({ device_id: deviceId, limit: 200 });
    return types ? all.filter((s) => types.includes(s.session_type)) : all;
  }, [key, deviceId]);
  useLiveMessages(["session.update"], (m) => {
    if (m.type !== "session.update") return;
    const s = m.session;
    if (types && !types.includes(s.session_type)) return;
    if (deviceId && s.device_id !== deviceId) return;
    q.setData((prev) => {
      const list: MonitoringSession[] = prev ?? [];
      const exists = list.some((x) => x.id === s.id);
      return exists ? list.map((x) => (x.id === s.id ? s : x)) : [s, ...list];
    });
  });
  return q;
}
