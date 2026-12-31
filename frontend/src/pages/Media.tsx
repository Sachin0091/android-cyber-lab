import { useEffect, useRef, useState } from "react";
import { Download, FileText, Film, Send, Trash2 } from "lucide-react";
import { useApi, useAction } from "../hooks/useApi";
import { useAuth } from "../hooks/useAuth";
import { useLiveMessages } from "../hooks/useLive";
import { useDevices } from "../hooks/useLiveData";
import { api } from "../services/api";
import type { MediaItem } from "../services/types";
import { Badge, EmptyState, ErrorBanner, PageHeader, Section, formatBytes, fmtTime } from "../components/ui";

function Thumb({ item }: { item: MediaItem }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (item.kind !== "photo" && item.kind !== "video") return;
    let revoked: string | null = null;
    api.mediaBlob(item.id, "preview").then((b) => {
      revoked = URL.createObjectURL(b);
      setUrl(revoked);
    }).catch(() => setUrl(null));
    return () => {
      if (revoked) URL.revokeObjectURL(revoked);
    };
  }, [item.id, item.kind]);
  if (item.kind === "photo" && url) return <img src={url} alt={item.original_name} className="h-40 w-full rounded-md object-cover" />;
  if (item.kind === "video" && url) return <video src={url} controls className="h-40 w-full rounded-md bg-black object-contain" />;
  return (
    <div className="flex h-40 w-full items-center justify-center rounded-md bg-soc-panel2 text-soc-muted">
      {item.kind === "video" ? <Film size={32} /> : <FileText size={32} />}
    </div>
  );
}

async function download(item: MediaItem) {
  const blob = await api.mediaBlob(item.id, "download");
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = item.original_name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export default function Media() {
  const { can } = useAuth();
  const devices = useDevices();
  const [deviceFilter, setDeviceFilter] = useState("");
  const media = useApi(() => api.media({ device_id: deviceFilter || undefined }), [deviceFilter]);
  const action = useAction();
  const fileRef = useRef<HTMLInputElement>(null);
  const [offerTarget, setOfferTarget] = useState("");

  useLiveMessages(["media.new"], (m) => {
    if (m.type === "media.new" && (!deviceFilter || m.media.device_id === deviceFilter))
      media.setData((prev) => [m.media, ...(prev ?? [])]);
  });

  const items = media.data ?? [];
  const fromDevice = items.filter((i) => i.direction === "from_device");
  const toDevice = items.filter((i) => i.direction === "to_device");
  const byId = new Map((devices.data ?? []).map((d) => [d.id, d]));

  return (
    <div className="space-y-6">
      <PageHeader
        title="Media Management"
        subtitle="Only files the phone user explicitly picked (Android Photo Picker / Storage Access Framework) appear here."
        actions={
          <select className="input w-64" value={deviceFilter} onChange={(e) => setDeviceFilter(e.target.value)} aria-label="Filter by device">
            <option value="">All devices</option>
            {(devices.data ?? []).map((d) => <option key={d.id} value={d.id}>{d.lab_identifier}</option>)}
          </select>
        }
      />
      <ErrorBanner error={media.error || action.error} />

      <Section title={`User-selected photos, videos & files (${fromDevice.length})`}>
        {fromDevice.length === 0 ? (
          <EmptyState title="Nothing shared yet">On the phone open Media → “Pick photos & videos” or Files → pick a folder, then tap Upload.</EmptyState>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
            {fromDevice.map((m) => (
              <div key={m.id} className="rounded-lg border border-soc-border bg-soc-panel2 p-3">
                <Thumb item={m} />
                <div className="mt-2 truncate text-sm font-medium text-slate-200" title={m.original_name}>{m.original_name}</div>
                <div className="mt-1 flex flex-wrap gap-1">
                  <Badge tone="cyan">{m.kind}</Badge>
                  <Badge>{m.mime_type}</Badge>
                  <Badge tone="green">uploaded</Badge>
                  <Badge tone="violet">{m.source === "photo_picker" ? "Photo Picker" : "SAF"}</Badge>
                </div>
                <dl className="mt-2 grid grid-cols-2 gap-x-2 text-xs text-soc-muted">
                  <dt>Size</dt><dd className="text-right text-slate-300">{formatBytes(m.size_bytes)}</dd>
                  {m.meta.width && (<><dt>Resolution</dt><dd className="text-right text-slate-300">{m.meta.width}×{m.meta.height}</dd></>)}
                  {m.meta.duration_ms && (<><dt>Duration</dt><dd className="text-right text-slate-300">{(m.meta.duration_ms / 1000).toFixed(1)} s</dd></>)}
                  <dt>Device</dt><dd className="text-right text-slate-300">{byId.get(m.device_id)?.lab_identifier ?? "—"}</dd>
                  <dt>Received</dt><dd className="text-right text-slate-300">{fmtTime(m.created_at)}</dd>
                  <dt>SHA-256</dt><dd className="truncate text-right font-mono text-slate-300" title={m.sha256}>{m.sha256.slice(0, 12)}…</dd>
                </dl>
                {can("operate") && (
                  <div className="mt-3 flex gap-2">
                    <button className="btn-ghost flex-1 justify-center" onClick={() => void action.run(() => download(m))}><Download size={14} /> Download</button>
                    <button className="btn-ghost" aria-label="Delete" onClick={() => void action.run(async () => { await api.deleteMedia(m.id); await media.reload(); })}><Trash2 size={14} /></button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </Section>

      {can("operate") && (
        <Section title="Offer a file to a device">
          <p className="mb-3 text-xs text-soc-muted">
            The file appears in the phone's Files tab. The phone user decides whether to save it and where (Storage Access Framework).
          </p>
          <div className="flex flex-wrap items-end gap-3">
            <select className="input w-64" value={offerTarget} onChange={(e) => setOfferTarget(e.target.value)} aria-label="Target device">
              <option value="">Select device…</option>
              {(devices.data ?? []).filter((d) => d.status === "authorized").map((d) => <option key={d.id} value={d.id}>{d.lab_identifier}</option>)}
            </select>
            <input ref={fileRef} type="file" className="text-sm text-soc-muted" accept="image/*,video/*,application/pdf,text/plain" />
            <button className="btn-primary" disabled={!offerTarget || action.busy}
              onClick={() => void action.run(async () => {
                const f = fileRef.current?.files?.[0];
                if (!f) throw new Error("Choose a file first");
                await api.offerFile(offerTarget, f);
                if (fileRef.current) fileRef.current.value = "";
                await media.reload();
              })}>
              <Send size={14} /> Offer to device
            </button>
          </div>
          {toDevice.length > 0 && (
            <table className="mt-4 w-full">
              <thead><tr><th className="th">File</th><th className="th">Device</th><th className="th">Size</th><th className="th">Status</th><th className="th">Offered</th></tr></thead>
              <tbody className="divide-y divide-soc-border">
                {toDevice.map((m) => (
                  <tr key={m.id}>
                    <td className="td">{m.original_name}</td>
                    <td className="td">{byId.get(m.device_id)?.lab_identifier}</td>
                    <td className="td">{formatBytes(m.size_bytes)}</td>
                    <td className="td"><Badge tone={m.status === "delivered" ? "green" : "amber"}>{m.status === "delivered" ? "saved on device" : "waiting for user"}</Badge></td>
                    <td className="td">{fmtTime(m.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Section>
      )}
    </div>
  );
}
