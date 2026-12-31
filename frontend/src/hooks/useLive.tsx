import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, wsUrl } from "../services/api";
import type { LabEvent, LiveMessage } from "../services/types";

type Handler = (msg: LiveMessage) => void;
export type SocketStatus = "connecting" | "open" | "closed";

interface LiveState {
  status: SocketStatus;
  send: (msg: Record<string, unknown>) => void;
  subscribe: (fn: Handler) => () => void;
  liveEvents: LabEvent[];
}

const LiveContext = createContext<LiveState | null>(null);

export function LiveProvider({ children, enabled }: { children: ReactNode; enabled: boolean }) {
  const [status, setStatus] = useState<SocketStatus>("closed");
  const [liveEvents, setLiveEvents] = useState<LabEvent[]>([]);
  const wsRef = useRef<WebSocket | null>(null);
  const handlers = useRef(new Set<Handler>());

  useEffect(() => {
    if (!enabled) return;
    let stopped = false;
    let retry = 0;
    let pingTimer: number | undefined;
    let reconnectTimer: number | undefined;

    const connect = async () => {
      if (stopped) return;
      setStatus("connecting");
      try {
        const { ticket } = await api.wsTicket();
        const ws = new WebSocket(wsUrl(`/ws/dashboard?ticket=${encodeURIComponent(ticket)}`));
        wsRef.current = ws;
        ws.onopen = () => {
          retry = 0;
          setStatus("open");
          pingTimer = window.setInterval(() => ws.readyState === 1 && ws.send(JSON.stringify({ type: "ping" })), 25000);
        };
        ws.onmessage = (ev) => {
          let msg: LiveMessage;
          try {
            msg = JSON.parse(ev.data);
          } catch {
            return;
          }
          if (msg.type === "event.new") setLiveEvents((prev) => [msg.event, ...prev].slice(0, 200));
          handlers.current.forEach((h) => h(msg));
        };
        ws.onclose = () => {
          window.clearInterval(pingTimer);
          setStatus("closed");
          if (!stopped) {
            retry = Math.min(retry + 1, 6);
            reconnectTimer = window.setTimeout(connect, 1000 * 2 ** retry * (0.75 + Math.random() * 0.5));
          }
        };
      } catch {
        setStatus("closed");
        retry = Math.min(retry + 1, 6);
        if (!stopped) reconnectTimer = window.setTimeout(connect, 1000 * 2 ** retry);
      }
    };
    void connect();
    return () => {
      stopped = true;
      window.clearInterval(pingTimer);
      window.clearTimeout(reconnectTimer);
      wsRef.current?.close();
    };
  }, [enabled]);

  const send = useCallback((msg: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
  }, []);

  const subscribe = useCallback((fn: Handler) => {
    handlers.current.add(fn);
    return () => {
      handlers.current.delete(fn);
    };
  }, []);

  return <LiveContext.Provider value={{ status, send, subscribe, liveEvents }}>{children}</LiveContext.Provider>;
}

export function useLive(): LiveState {
  const ctx = useContext(LiveContext);
  if (!ctx) throw new Error("useLive outside LiveProvider");
  return ctx;
}

/** Subscribe to live messages of given types for the lifetime of the component. */
export function useLiveMessages(types: LiveMessage["type"][], fn: Handler) {
  const { subscribe } = useLive();
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const key = types.join(",");
  useEffect(
    () =>
      subscribe((m) => {
        if (key.split(",").includes(m.type)) fnRef.current(m);
      }),
    [subscribe, key],
  );
}
