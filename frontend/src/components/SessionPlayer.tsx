import { useEffect, useRef, useState } from "react";
import { Mic, Signal, Square, Wifi } from "lucide-react";
import { useLive, useLiveMessages } from "../hooks/useLive";
import { api } from "../services/api";
import type { MonitoringSession } from "../services/types";
import { WebRtcViewer, type ViewerState, type ViewerStats } from "../services/webrtc";
import { Badge, timeAgo } from "./ui";

const qualityTone = { excellent: "green", good: "green", fair: "amber", poor: "rose", unknown: "slate" } as const;

/** Plays the WebRTC stream of one ACTIVE, device-approved session. */
export default function SessionPlayer({ session, canOperate, onStopped }: { session: MonitoringSession; canOperate: boolean; onStopped?: () => void }) {
  const { send, status } = useLive();
  const videoRef = useRef<HTMLVideoElement>(null);
  const audioRef = useRef<HTMLAudioElement>(null);
  const viewerRef = useRef<WebRtcViewer | null>(null);
  const [state, setState] = useState<ViewerState>("idle");
  const [detail, setDetail] = useState<string | undefined>();
  const [stats, setStats] = useState<ViewerStats | null>(null);
  const [hasStream, setHasStream] = useState(false);
  const [stopping, setStopping] = useState(false);
  const isAudio = session.session_type === "microphone";

  useEffect(() => {
    if (status !== "open" || session.status !== "active" || !canOperate) return;
    const v = new WebRtcViewer(
      session.id,
      send,
      (stream) => {
        setHasStream(true);
        const el = isAudio ? audioRef.current : videoRef.current;
        if (el) {
          el.srcObject = stream;
          void el.play().catch(() => undefined);
        }
      },
      (s, d) => {
        setState(s);
        setDetail(d);
      },
      setStats,
    );
    viewerRef.current = v;
    void v.start();
    return () => {
      v.close(true);
      viewerRef.current = null;
    };
  }, [session.id, session.status, status, send, isAudio, canOperate]);

  useLiveMessages(["webrtc.offer", "webrtc.ice", "webrtc.error"], (m) => {
    const v = viewerRef.current;
    if (!v || !("session_id" in m) || m.session_id !== session.id) return;
    if (m.type === "webrtc.offer") void v.handleOffer(m.sdp);
    else if (m.type === "webrtc.ice") void v.handleIce(m.candidate);
    else if (m.type === "webrtc.error") {
      setState("failed");
      setDetail(m.error);
    }
  });

  const stop = async () => {
    setStopping(true);
    try {
      await api.stopSession(session.id);
      onStopped?.();
    } finally {
      setStopping(false);
    }
  };

  return (
    <div className="overflow-hidden rounded-xl border border-soc-border bg-black/60">
      <div className="relative flex aspect-video items-center justify-center bg-black">
        {isAudio ? (
          <div className="flex flex-col items-center gap-3 text-cyan-300">
            <Mic size={48} className={state === "connected" ? "animate-pulse" : "opacity-40"} />
            <span className="text-sm text-soc-muted">{state === "connected" ? "Receiving approved microphone audio" : "Waiting for audio…"}</span>
            <audio ref={audioRef} controls autoPlay className="w-64" />
          </div>
        ) : (
          <video ref={videoRef} autoPlay playsInline muted className="h-full w-full object-contain" data-testid="session-video" />
        )}
        {!hasStream && !isAudio && (
          <div className="absolute inset-0 flex items-center justify-center text-sm text-soc-muted">
            {state === "idle" ? "Not connected" : state === "failed" ? detail ?? "Connection failed" : `${state}…`}
          </div>
        )}
        <div className="absolute left-3 top-3 flex gap-2 rounded-lg bg-black/75 p-1.5">
          <Badge tone="rose">● LIVE · consented</Badge>
          <Badge tone="slate">{session.session_type}</Badge>
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-soc-border bg-soc-panel px-4 py-3 text-xs">
        <div className="flex flex-wrap items-center gap-3 text-soc-muted">
          <span className="inline-flex items-center gap-1">
            <Wifi size={14} /> {state}
            {detail && state !== "failed" ? ` – ${detail}` : ""}
          </span>
          {stats && (
            <>
              <Badge tone={qualityTone[stats.quality]}>
                <Signal size={12} /> {stats.quality}
              </Badge>
              <span>{stats.kbps} kbps</span>
              {stats.fps !== null && <span>{Math.round(stats.fps)} fps</span>}
              {stats.width && <span>{stats.width}×{stats.height}</span>}
              {stats.rttMs !== null && <span>RTT {stats.rttMs} ms</span>}
              <span>lost {stats.packetsLost}</span>
              {stats.candidateType && <span>path: {stats.candidateType === "relay" ? "TURN relay" : stats.candidateType}</span>}
            </>
          )}
          <span>started {timeAgo(session.started_at)}</span>
        </div>
        {canOperate && (
          <button className="btn-danger" onClick={() => void stop()} disabled={stopping}>
            <Square size={14} /> Stop session
          </button>
        )}
      </div>
    </div>
  );
}
