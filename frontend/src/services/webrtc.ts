/**
 * Receive-only WebRTC viewer for an approved device session.
 *
 * Signaling flow (relayed by FastAPI over the authenticated dashboard WebSocket):
 *   dashboard -> webrtc.join          (server checks session is ACTIVE, records us as the viewer)
 *   device    -> webrtc.offer         (device creates the offer containing its capture track)
 *   dashboard -> webrtc.answer
 *   both      -> webrtc.ice           (trickle ICE; STUN + short-lived TURN from /webrtc/ice-servers)
 * Media flows peer-to-peer (or via TURN) over DTLS-SRTP - never over the WebSocket.
 */
import { api } from "./api";

export type ViewerState = "idle" | "joining" | "negotiating" | "connected" | "reconnecting" | "failed" | "closed";

export interface ViewerStats {
  kbps: number;
  fps: number | null;
  width: number | null;
  height: number | null;
  packetsLost: number;
  jitterMs: number | null;
  rttMs: number | null;
  candidateType: string | null;
  quality: "excellent" | "good" | "fair" | "poor" | "unknown";
}

type Send = (msg: Record<string, unknown>) => void;

export function rateQuality(s: Pick<ViewerStats, "rttMs" | "packetsLost" | "kbps">, lossRate: number): ViewerStats["quality"] {
  if (s.kbps === 0) return "unknown";
  const rtt = s.rttMs ?? 0;
  if (lossRate > 0.08 || rtt > 600) return "poor";
  if (lossRate > 0.03 || rtt > 300) return "fair";
  if (lossRate > 0.01 || rtt > 150) return "good";
  return "excellent";
}

export class WebRtcViewer {
  private pc: RTCPeerConnection | null = null;
  private iceServers: RTCIceServer[] = [];
  private pendingCandidates: RTCIceCandidateInit[] = [];
  private statsTimer: number | null = null;
  private lastBytes = 0;
  private lastPackets = 0;
  private lastLost = 0;
  private lastTs = 0;
  private closed = false;
  private rejoinTimer: number | null = null;

  constructor(
    public readonly sessionId: string,
    private send: Send,
    private onStream: (stream: MediaStream) => void,
    private onState: (state: ViewerState, detail?: string) => void,
    private onStats: (stats: ViewerStats) => void,
  ) {}

  async start() {
    this.closed = false;
    this.onState("joining");
    try {
      const cfg = await api.iceServers();
      this.iceServers = cfg.ice_servers;
    } catch {
      this.iceServers = [];
    }
    this.send({ type: "webrtc.join", session_id: this.sessionId });
  }

  private createPc(): RTCPeerConnection {
    this.pc?.close();
    const pc = new RTCPeerConnection({ iceServers: this.iceServers, bundlePolicy: "max-bundle" });
    pc.ontrack = (ev) => {
      const stream = ev.streams[0] ?? new MediaStream([ev.track]);
      this.onStream(stream);
    };
    pc.onicecandidate = (ev) => {
      if (ev.candidate) {
        this.send({ type: "webrtc.ice", session_id: this.sessionId, candidate: ev.candidate.toJSON() });
      }
    };
    pc.onconnectionstatechange = () => {
      const st = pc.connectionState;
      if (st === "connected") {
        this.onState("connected");
        this.startStats();
      } else if (st === "disconnected") {
        this.onState("reconnecting", "network interruption - waiting for ICE to recover");
        this.scheduleRejoin(6000);
      } else if (st === "failed") {
        this.onState("reconnecting", "ICE failed - requesting a fresh offer");
        this.scheduleRejoin(500);
      }
    };
    this.pc = pc;
    return pc;
  }

  private scheduleRejoin(ms: number) {
    if (this.closed || this.rejoinTimer) return;
    this.rejoinTimer = window.setTimeout(() => {
      this.rejoinTimer = null;
      if (this.closed) return;
      if (this.pc && this.pc.connectionState === "connected") return;
      this.send({ type: "webrtc.join", session_id: this.sessionId });
    }, ms);
  }

  async handleOffer(sdp: string) {
    if (this.closed) return;
    this.onState("negotiating");
    const pc = this.createPc();
    await pc.setRemoteDescription({ type: "offer", sdp });
    for (const c of this.pendingCandidates.splice(0)) {
      await pc.addIceCandidate(c).catch(() => undefined);
    }
    const answer = await pc.createAnswer();
    await pc.setLocalDescription(answer);
    this.send({ type: "webrtc.answer", session_id: this.sessionId, sdp: answer.sdp ?? "" });
  }

  async handleIce(candidate: RTCIceCandidateInit) {
    if (!this.pc || !this.pc.remoteDescription) {
      this.pendingCandidates.push(candidate);
      return;
    }
    await this.pc.addIceCandidate(candidate).catch(() => undefined);
  }

  private startStats() {
    if (this.statsTimer) return;
    this.statsTimer = window.setInterval(() => void this.collectStats(), 2000);
  }

  private async collectStats() {
    if (!this.pc) return;
    const report = await this.pc.getStats();
    let bytes = 0, packets = 0, lost = 0, fps: number | null = null, w: number | null = null, h: number | null = null;
    let jitter: number | null = null, rtt: number | null = null, candType: string | null = null;
    const byId = new Map<string, RTCStats & Record<string, unknown>>();
    report.forEach((s) => byId.set(s.id, s as RTCStats & Record<string, unknown>));
    report.forEach((raw) => {
      const s = raw as RTCStats & Record<string, number | string | boolean | undefined>;
      if (s.type === "inbound-rtp") {
        bytes += Number(s.bytesReceived ?? 0);
        packets += Number(s.packetsReceived ?? 0);
        lost += Number(s.packetsLost ?? 0);
        if (s.kind === "video") {
          fps = (s.framesPerSecond as number) ?? fps;
          w = (s.frameWidth as number) ?? w;
          h = (s.frameHeight as number) ?? h;
        }
        if (s.jitter !== undefined) jitter = Number(s.jitter) * 1000;
      }
      if (s.type === "candidate-pair" && (s.nominated || s.selected) && s.state === "succeeded") {
        if (s.currentRoundTripTime !== undefined) rtt = Number(s.currentRoundTripTime) * 1000;
        const local = byId.get(String(s.localCandidateId));
        candType = (local?.candidateType as string) ?? null;
      }
    });
    const now = performance.now();
    const dt = this.lastTs ? (now - this.lastTs) / 1000 : 0;
    const kbps = dt > 0 ? Math.max(0, ((bytes - this.lastBytes) * 8) / 1000 / dt) : 0;
    const dPackets = packets - this.lastPackets;
    const dLost = lost - this.lastLost;
    const lossRate = dPackets + dLost > 0 ? Math.max(0, dLost) / (dPackets + Math.max(0, dLost)) : 0;
    this.lastBytes = bytes;
    this.lastPackets = packets;
    this.lastLost = lost;
    this.lastTs = now;
    const stats: ViewerStats = {
      kbps: Math.round(kbps),
      fps,
      width: w,
      height: h,
      packetsLost: lost,
      jitterMs: jitter !== null ? Math.round(jitter) : null,
      rttMs: rtt !== null ? Math.round(rtt) : null,
      candidateType: candType,
      quality: "unknown",
    };
    stats.quality = rateQuality(stats, lossRate);
    this.onStats(stats);
  }

  close(notify = true) {
    this.closed = true;
    if (this.rejoinTimer) window.clearTimeout(this.rejoinTimer);
    if (this.statsTimer) window.clearInterval(this.statsTimer);
    this.statsTimer = null;
    this.pc?.close();
    this.pc = null;
    if (notify) this.send({ type: "webrtc.leave", session_id: this.sessionId });
    this.onState("closed");
  }
}
