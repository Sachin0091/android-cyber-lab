import SessionWorkspace from "../components/SessionWorkspace";
import { PageHeader } from "../components/ui";

export function ScreenSharing() {
  return (
    <div>
      <PageHeader
        title="Screen Sharing"
        subtitle="Authorized MediaProjection sessions streamed over WebRTC (DTLS-SRTP). Android's system dialog must approve every session."
      />
      <SessionWorkspace types={["screen"]} />
    </div>
  );
}

export function MediaSessions() {
  return (
    <div>
      <PageHeader
        title="Camera & Microphone Demonstrations"
        subtitle="User-approved CameraX video and microphone audio sessions with visible on-device indicators."
      />
      <SessionWorkspace types={["camera", "microphone"]} />
    </div>
  );
}
