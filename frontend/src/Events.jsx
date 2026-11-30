import React, { useCallback, useEffect, useState } from "react";
import QRCode from "qrcode";
import { Loader2, Plus, Copy, Download, QrCode, Users, Image as ImageIcon, Check } from "lucide-react";
import { authHeaders } from "./auth";

const API = `${(process.env.REACT_APP_BACKEND_URL || "").replace(/\/+$/, "")}/api`;

async function api(path, opts = {}) {
  const res = await fetch(`${API}${path}`, {
    ...opts,
    headers: { "Content-Type": "application/json", ...authHeaders(), ...(opts.headers || {}) },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

// <input type="datetime-local"> works in local time; convert both ways.
function toLocalInput(d) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
function fmt(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

function StatusBadge({ ev }) {
  const label = !ev.active ? "Switched off" : ev.open ? "Live" : ev.closed_reason.includes("ended") ? "Ended" : "Not started";
  const cls = ev.open ? "bg-heda-olive-tint text-heda-olive-dark" : "bg-heda-cream text-heda-mute";
  return <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${cls}`}>{label}</span>;
}

function EventCard({ ev, onChanged }) {
  const link = `${window.location.origin}/try/${ev.code}`;
  const [qr, setQr] = useState("");
  const [copied, setCopied] = useState(false);
  const [perPerson, setPerPerson] = useState(ev.per_person_limit);
  const [total, setTotal] = useState(ev.total_limit);
  const [endsAt, setEndsAt] = useState(ev.ends_at ? toLocalInput(new Date(ev.ends_at)) : "");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    QRCode.toDataURL(link, { width: 360, margin: 1, color: { dark: "#22221B", light: "#FFFFFF" } }).then(setQr).catch(() => {});
  }, [link]);

  const patch = async (body, okMsg) => {
    setBusy(true);
    setMsg("");
    try {
      await api(`/events/${ev.id}`, { method: "PATCH", body: JSON.stringify(body) });
      setMsg(okMsg);
      onChanged();
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  };

  const downloadQr = async () => {
    const big = await QRCode.toDataURL(link, { width: 1200, margin: 2, color: { dark: "#22221B", light: "#FFFFFF" } });
    const a = document.createElement("a");
    a.href = big;
    a.download = `venio-qr-${ev.name.replace(/\s+/g, "-").toLowerCase()}.png`;
    a.click();
  };

  const downloadLeads = async () => {
    try {
      const rows = await api(`/events/${ev.id}/guests`);
      const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
      const csv = ["Name,Mobile,Renders,Joined", ...rows.map((r) => [r.name, r.phone, r.renders, fmt(r.joined_at)].map(esc).join(","))].join("\n");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
      a.download = `venio-leads-${ev.name.replace(/\s+/g, "-").toLowerCase()}.csv`;
      a.click();
    } catch (e) {
      setMsg(e.message);
    }
  };

  return (
    <div data-testid="event-card" className="rounded-2xl border border-heda-line bg-heda-paper p-4 md:p-5">
      <div className="flex flex-col gap-4 sm:flex-row">
        <div className="shrink-0 self-center sm:self-start">
          {qr ? (
            <img src={qr} alt="QR code" className="h-40 w-40 rounded-xl border border-heda-line bg-white p-1" />
          ) : (
            <div className="flex h-40 w-40 items-center justify-center rounded-xl border border-heda-line">
              <QrCode className="text-heda-mute" />
            </div>
          )}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-display text-[17px] font-bold text-heda-ink">{ev.name}</h3>
            <StatusBadge ev={ev} />
          </div>
          <div className="mt-1 text-[12px] text-heda-mute">
            {fmt(ev.starts_at)} → {fmt(ev.ends_at)}
          </div>
          <div className="mt-2 flex flex-wrap gap-3 text-[12.5px] text-heda-ink/85">
            <span className="inline-flex items-center gap-1"><Users size={13} /> {ev.guests} {ev.guests === 1 ? "visitor" : "visitors"}</span>
            <span className="inline-flex items-center gap-1"><ImageIcon size={13} /> {ev.renders} / {ev.total_limit} renders</span>
          </div>
          <div className="mt-3 flex items-center gap-2">
            <input readOnly value={link} className="min-w-0 flex-1 rounded-lg border border-heda-line bg-heda-cream/40 px-2.5 py-1.5 text-[12px] text-heda-ink" />
            <button
              onClick={() => {
                navigator.clipboard?.writeText(link);
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              }}
              className="inline-flex items-center gap-1 rounded-full border border-heda-line px-3 py-1.5 text-[12px] font-medium hover:border-heda-gold"
            >
              {copied ? <Check size={12} /> : <Copy size={12} />} {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <button onClick={downloadQr} className="inline-flex items-center gap-1.5 rounded-full bg-heda-ink px-3.5 py-1.5 text-[12px] font-semibold text-white">
              <Download size={12} /> Download QR to print
            </button>
            <button onClick={downloadLeads} className="inline-flex items-center gap-1.5 rounded-full border border-heda-line px-3.5 py-1.5 text-[12px] font-medium hover:border-heda-gold">
              <Download size={12} /> Visitor list (CSV)
            </button>
            <button
              disabled={busy}
              onClick={() => patch({ active: !ev.active }, ev.active ? "Link switched off." : "Link switched on.")}
              className={[
                "inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12px] font-semibold disabled:opacity-40",
                ev.active ? "border border-red-200 text-red-700 hover:bg-red-50" : "bg-heda-gold text-white",
              ].join(" ")}
            >
              {ev.active ? "Switch off link" : "Switch on link"}
            </button>
          </div>
        </div>
      </div>
      <div className="mt-4 flex flex-wrap items-end gap-3 border-t border-heda-line pt-3 text-[12px]">
        <label className="flex flex-col gap-1 text-heda-mute">
          Renders per person
          <input type="number" min={1} max={50} value={perPerson} onChange={(e) => setPerPerson(e.target.value)} className="w-24 rounded-lg border border-heda-line px-2 py-1.5 text-heda-ink" />
        </label>
        <label className="flex flex-col gap-1 text-heda-mute">
          Total renders (budget)
          <input type="number" min={1} max={5000} value={total} onChange={(e) => setTotal(e.target.value)} className="w-28 rounded-lg border border-heda-line px-2 py-1.5 text-heda-ink" />
        </label>
        <label className="flex flex-col gap-1 text-heda-mute">
          Ends
          <input type="datetime-local" value={endsAt} onChange={(e) => setEndsAt(e.target.value)} className="rounded-lg border border-heda-line px-2 py-1.5 text-heda-ink" />
        </label>
        <button
          disabled={busy}
          onClick={() =>
            patch(
              { per_person_limit: Number(perPerson), total_limit: Number(total), ends_at: endsAt ? new Date(endsAt).toISOString() : undefined },
              "Saved."
            )
          }
          className="rounded-full bg-heda-gold px-4 py-1.5 font-semibold text-white disabled:opacity-40"
        >
          Save
        </button>
        {msg && <span className="text-heda-ink/80">{msg}</span>}
      </div>
    </div>
  );
}

export default function Events() {
  const [events, setEvents] = useState(null);
  const [err, setErr] = useState("");
  const [showForm, setShowForm] = useState(false);
  const today = new Date();
  const endDefault = new Date(today);
  endDefault.setHours(22, 0, 0, 0);
  const [form, setForm] = useState({
    name: `Stall · ${today.toLocaleDateString(undefined, { day: "numeric", month: "short" })}`,
    per_person_limit: 3,
    total_limit: 200,
    ends_at: toLocalInput(endDefault),
    collect_contact: true,
  });
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setEvents(await api("/events"));
      setErr("");
    } catch (e) {
      setErr(e.message);
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  const create = async () => {
    setBusy(true);
    setErr("");
    try {
      await api("/events", {
        method: "POST",
        body: JSON.stringify({
          name: form.name,
          per_person_limit: Number(form.per_person_limit),
          total_limit: Number(form.total_limit),
          ends_at: new Date(form.ends_at).toISOString(),
          collect_contact: form.collect_contact,
        }),
      });
      setShowForm(false);
      load();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div data-testid="events-view">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-xl text-[12.5px] text-heda-mute">
          A public QR link for an event day. Visitors scan it on their own phone — no login — and can only make renders
          and download them. Each phone (and mobile number) gets a fixed number of renders.
        </p>
        <button
          data-testid="new-event-btn"
          onClick={() => setShowForm((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-full bg-heda-gold px-4 py-2 text-[13px] font-semibold text-white"
        >
          <Plus size={14} /> New event link
        </button>
      </div>

      {showForm && (
        <div className="mb-5 grid grid-cols-1 gap-3 rounded-2xl border border-heda-line bg-heda-paper p-4 sm:grid-cols-2">
          <label className="flex flex-col gap-1 text-[12px] text-heda-mute sm:col-span-2">
            Event name (visitors see this)
            <input value={form.name} maxLength={60} onChange={(e) => setForm({ ...form, name: e.target.value })} className="rounded-lg border border-heda-line px-3 py-2 text-[14px] text-heda-ink" />
          </label>
          <label className="flex flex-col gap-1 text-[12px] text-heda-mute">
            Renders per person
            <input type="number" min={1} max={50} value={form.per_person_limit} onChange={(e) => setForm({ ...form, per_person_limit: e.target.value })} className="rounded-lg border border-heda-line px-3 py-2 text-[14px] text-heda-ink" />
          </label>
          <label className="flex flex-col gap-1 text-[12px] text-heda-mute">
            Total renders for the event (your budget cap)
            <input type="number" min={1} max={5000} value={form.total_limit} onChange={(e) => setForm({ ...form, total_limit: e.target.value })} className="rounded-lg border border-heda-line px-3 py-2 text-[14px] text-heda-ink" />
          </label>
          <label className="flex flex-col gap-1 text-[12px] text-heda-mute">
            Link stops working at
            <input type="datetime-local" value={form.ends_at} onChange={(e) => setForm({ ...form, ends_at: e.target.value })} className="rounded-lg border border-heda-line px-3 py-2 text-[14px] text-heda-ink" />
          </label>
          <label className="flex items-center gap-2 self-end pb-2 text-[13px] text-heda-ink">
            <input type="checkbox" checked={form.collect_contact} onChange={(e) => setForm({ ...form, collect_contact: e.target.checked })} />
            Ask for name &amp; mobile (leads)
          </label>
          <div className="sm:col-span-2">
            <button disabled={busy} onClick={create} className="inline-flex items-center gap-1.5 rounded-full bg-heda-ink px-4 py-2 text-[13px] font-semibold text-white disabled:opacity-40">
              {busy ? <Loader2 size={13} className="animate-spin" /> : <QrCode size={13} />} Create link &amp; QR
            </button>
          </div>
        </div>
      )}

      {err && <div className="mb-4 rounded-xl bg-red-50 px-4 py-2.5 text-[13px] text-red-700">{err}</div>}
      {!events ? (
        <div className="flex justify-center py-12">
          <Loader2 className="animate-spin text-heda-gold" />
        </div>
      ) : events.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-heda-line p-8 text-center text-[13px] text-heda-mute">
          No event links yet. Create one for your stall day.
        </div>
      ) : (
        <div className="space-y-4">
          {events.map((ev) => (
            <EventCard key={ev.id} ev={ev} onChanged={load} />
          ))}
        </div>
      )}
    </div>
  );
}
