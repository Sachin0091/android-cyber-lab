import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { formatBytes } from "../components/ui";
import { rateQuality } from "../services/webrtc";

// ---------------------------------------------------------------- fakes
class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  static OPEN = 1;
  readyState = 1;
  sent: string[] = [];
  onopen?: () => void;
  onmessage?: (e: { data: string }) => void;
  onclose?: () => void;
  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
    setTimeout(() => this.onopen?.(), 0);
  }
  send(d: string) {
    this.sent.push(d);
  }
  close() {
    this.onclose?.();
  }
  push(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) });
  }
}

const now = new Date().toISOString();
const device = {
  id: "11111111-1111-1111-1111-111111111111", lab_identifier: "LAB-PIXEL8", display_name: "Pixel 8", manufacturer: "Google",
  model: "Pixel 8", android_version: "15", sdk_int: 35, app_version: "1.0.0", status: "authorized", registered_at: now,
  last_heartbeat_at: now, last_ip: "10.0.0.5", battery_level: 81, charging: true, network_type: "wifi",
  storage_free_bytes: 10 * 1024 ** 3, storage_total_bytes: 128 * 1024 ** 3, permissions: { camera: "granted" }, telemetry: {}, online: true,
};
const event = {
  id: "e1", device_id: device.id, session_id: null, event_type: "permission.granted", severity: "medium",
  description: "Permission 'camera' granted on LAB-PIXEL8", data: {}, source: "device", simulated: false, mitre_technique: null, created_at: now,
};

type Route = [RegExp, (init?: RequestInit) => unknown];
let calls: { url: string; init?: RequestInit }[] = [];
let routes: Route[] = [];

function mockFetch() {
  calls = [];
  routes = [
    [/\/auth\/login$/, () => ({ access_token: "tok", expires_at: now, user: { id: "u1", username: "admin", role: "admin", is_active: true, created_at: now, last_login_at: now } })],
    [/\/auth\/me$/, () => ({ id: "u1", username: "admin", role: "admin", is_active: true, created_at: now, last_login_at: now })],
    [/\/auth\/ws-ticket$/, () => ({ ticket: "t", expires_in: 60 })],
    [/\/stats\/overview$/, () => ({
      total_devices: 3, online_devices: 2, online_device_ids: [device.id], active_sessions: 1, active_by_type: { screen: 1 },
      total_events: 42, open_high_alerts: 5,
      events_timeline: [{ hour: "10:00", info: 1, low: 0, medium: 2, high: 1, critical: 0 }],
      severity_distribution: [{ severity: "medium", count: 2 }], category_distribution: [{ category: "permission", count: 2 }],
      recent_events: [event],
    })],
    [/\/devices$/, () => [device]],
    [/\/events\?/, () => ({ total: 1, items: [event] })],
    [/\/alerts/, () => []],
    [/\/simulations\/shell$/, () => ({ output: "u0_a312", cwd: "/sdcard", prompt: "u0_a312@sim:/sdcard $", severity: "medium", technique: "T1623.001" })],
    [/\/simulations\/camera_abuse\/run$/, () => ({
      run_id: "abc123", scenario: "camera_abuse", title: "Camera permission abuse", simulated: true, disclaimer: "Synthetic demonstration.",
      timeline: [{ step: 1, at: now, phase: "Privilege", title: "App requests CAMERA", technique: "T1512", severity: "low", observable: "o", detection: "d", mitigation: "m", event_id: "x" }],
    })],
    [/\/simulations\/mitre$/, () => ({ techniques: [{ id: "T1512", name: "Video Capture", tactic: "Collection", lab_module: "Camera", demonstration: "d", observable_event: "o", detection: "d", mitigation: "m" }], note: "edu" })],
    [/\/simulations$/, () => ({ scenarios: [{ id: "camera_abuse", title: "Camera permission abuse", summary: "s", techniques: ["T1512"], steps: 1 }], disclaimer: "" })],
    [/\/telemetry/, () => []],
    [/\/sessions/, () => []],
  ];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const r = routes.find(([re]) => re.test(url));
    const body = r ? r[1](init) : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
}

beforeEach(() => {
  sessionStorage.clear();
  FakeWebSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeWebSocket);
  mockFetch();
});
afterEach(() => {
  vi.unstubAllGlobals();
  window.history.pushState({}, "", "/");
});

// ---------------------------------------------------------------- tests
describe("utilities", () => {
  it("formats bytes", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(10 * 1024 ** 3)).toBe("10 GB");
    expect(formatBytes(null)).toBe("—");
  });
  it("rates WebRTC quality", () => {
    expect(rateQuality({ kbps: 0, rttMs: 10, packetsLost: 0 }, 0)).toBe("unknown");
    expect(rateQuality({ kbps: 900, rttMs: 40, packetsLost: 0 }, 0)).toBe("excellent");
    expect(rateQuality({ kbps: 900, rttMs: 400, packetsLost: 0 }, 0)).toBe("fair");
    expect(rateQuality({ kbps: 900, rttMs: 40, packetsLost: 50 }, 0.2)).toBe("poor");
  });
});

describe("dashboard", () => {
  it("logs in against the real login endpoint and renders the overview", async () => {
    render(<App />);
    await userEvent.type(await screen.findByLabelText("Username"), "admin");
    await userEvent.type(screen.getByLabelText("Password"), "secret");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
    const login = calls.find((c) => c.url.endsWith("/api/v1/auth/login"))!;
    expect(JSON.parse(String(login.init?.body))).toEqual({ username: "admin", password: "secret" });
    await waitFor(() => expect(screen.getByTestId("stat-Registered devices")).toHaveTextContent("3"));
    expect(screen.getByTestId("stat-High-severity alerts")).toHaveTextContent("5");
    expect(screen.getByText(event.description)).toBeInTheDocument();
    // realtime socket opened with a one-time ticket, never a JWT
    await waitFor(() => expect(FakeWebSocket.instances.length).toBeGreaterThan(0));
    expect(FakeWebSocket.instances[0].url).toContain("/ws/dashboard?ticket=t");
    expect(FakeWebSocket.instances[0].url).not.toContain("tok");
    // authenticated requests carry the bearer token
    const authed = calls.find((c) => c.url.endsWith("/stats/overview"))!;
    expect(new Headers(authed.init?.headers).get("Authorization")).toBe("Bearer tok");
  });

  it("shows login errors from the API", async () => {
    routes.unshift([/\/auth\/login$/, () => { throw new Error("x"); }]);
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      url.endsWith("/auth/login")
        ? new Response(JSON.stringify({ detail: "Invalid username or password" }), { status: 401 })
        : new Response("[]", { status: 200 })));
    render(<App />);
    await userEvent.type(await screen.findByLabelText("Username"), "admin");
    await userEvent.type(screen.getByLabelText("Password"), "bad");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid username or password");
  });

  it("renders device table and live telemetry updates", async () => {
    sessionStorage.setItem("asl.token", "tok");
    window.history.pushState({}, "", "/devices");
    render(<App />);
    expect(await screen.findByText("LAB-PIXEL8")).toBeInTheDocument();
    expect(screen.getByText("81%", { exact: false })).toBeInTheDocument();
    await waitFor(() => expect(FakeWebSocket.instances.length).toBeGreaterThan(0));
    FakeWebSocket.instances[0].push({ type: "device.telemetry", device_id: device.id, telemetry: { battery_level: 42 } });
    expect(await screen.findByText("42%", { exact: false })).toBeInTheDocument();
  });

  it("renders security events table", async () => {
    sessionStorage.setItem("asl.token", "tok");
    window.history.pushState({}, "", "/events");
    render(<App />);
    const table = await screen.findByTestId("events-table");
    expect(await within(table).findByText("permission.granted")).toBeInTheDocument();
  });

  it("runs a simulation and the mock terminal via the backend", async () => {
    sessionStorage.setItem("asl.token", "tok");
    window.history.pushState({}, "", "/simulations");
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: /Run simulation/ }));
    expect(await screen.findByText(/run abc123/)).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("/simulations/camera_abuse/run") && c.init?.method === "POST")).toBe(true);
    const input = screen.getByLabelText("Simulated shell command");
    await userEvent.type(input, "whoami{enter}");
    expect(await within(screen.getByTestId("mock-terminal")).findByText("u0_a312")).toBeInTheDocument();
    const shellCall = calls.find((c) => c.url.endsWith("/simulations/shell"))!;
    expect(JSON.parse(String(shellCall.init?.body)).command).toBe("whoami");
    expect(screen.getByText("Video Capture")).toBeInTheDocument();
  });
});
