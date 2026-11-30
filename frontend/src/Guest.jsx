import React, { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { Loader2, Sparkles } from "lucide-react";
import App from "./App";
import { setGuestToken } from "./auth";

const API = `${(process.env.REACT_APP_BACKEND_URL || "").replace(/\/+$/, "")}/api`;

// One id per phone/browser, so a visitor keeps the same allowance if they reopen the link.
function getDeviceId() {
  const KEY = "venio_device_id";
  let id = null;
  try {
    id = localStorage.getItem(KEY);
  } catch {
    /* private mode */
  }
  if (!id) {
    id =
      (window.crypto && window.crypto.randomUUID && window.crypto.randomUUID()) ||
      `d-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
    try {
      localStorage.setItem(KEY, id);
    } catch {
      /* ignore */
    }
  }
  return id;
}

function Shell({ children }) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-heda-cream px-5 py-10">
      <img src="/venio-logo.png" alt="Venio" className="mb-8 h-11 w-auto" />
      <div className="w-full max-w-sm rounded-3xl bg-heda-paper p-6 shadow-[0_10px_30px_-20px_rgba(0,0,0,0.2)] ring-1 ring-heda-line/70">
        {children}
      </div>
    </div>
  );
}

export default function Guest() {
  const { code } = useParams();
  const tokenKey = `venio_guest_${code}`;
  const [phase, setPhase] = useState("loading"); // loading | welcome | closed | app
  const [event, setEvent] = useState(null);
  const [pass, setPass] = useState(null); // {name, event_name, used, limit, remaining}
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const refreshPass = useCallback(async () => {
    try {
      const r = await fetch(`${API}/guest/me`, {
        headers: { Authorization: `Bearer ${localStorage.getItem(tokenKey)}` },
      });
      if (r.ok) setPass(await r.json());
    } catch {
      /* keep last known */
    }
  }, [tokenKey]);

  useEffect(() => {
    (async () => {
      // 1) Returning visitor with a pass for this event?
      const saved = (() => {
        try {
          return localStorage.getItem(tokenKey);
        } catch {
          return null;
        }
      })();
      if (saved) {
        try {
          const r = await fetch(`${API}/guest/me`, { headers: { Authorization: `Bearer ${saved}` } });
          if (r.ok) {
            setGuestToken(saved);
            setPass(await r.json());
            setPhase("app");
            return;
          }
          if (r.status === 403) {
            const d = await r.json().catch(() => ({}));
            setEvent({ reason: d.detail });
            setPhase("closed");
            return;
          }
        } catch {
          /* fall through to fresh start */
        }
      }
      // 2) New visitor — load the event
      try {
        const r = await fetch(`${API}/guest/event/${encodeURIComponent(code)}`);
        const d = await r.json().catch(() => ({}));
        if (!r.ok) {
          setEvent({ reason: d.detail || "This link isn't valid." });
          setPhase("closed");
          return;
        }
        setEvent(d);
        setPhase(d.open ? "welcome" : "closed");
      } catch {
        setEvent({ reason: "Couldn't connect. Check your internet and reopen the link." });
        setPhase("closed");
      }
    })();
    return () => setGuestToken(null);
  }, [code, tokenKey]);

  const start = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const r = await fetch(`${API}/guest/start`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code, device_id: getDeviceId(), name, phone }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Couldn't start. Please try again.");
      try {
        localStorage.setItem(tokenKey, d.token);
      } catch {
        /* private mode — pass lives for this tab only */
      }
      setGuestToken(d.token);
      setPass(d);
      setPhase("app");
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  };

  if (phase === "loading") {
    return (
      <div className="flex min-h-screen items-center justify-center bg-heda-cream">
        <Loader2 size={28} className="animate-spin text-heda-gold" />
      </div>
    );
  }

  if (phase === "closed") {
    return (
      <Shell>
        <div className="text-center">
          <div className="font-display text-[18px] font-bold text-heda-ink">Thanks for visiting</div>
          <p className="mt-2 text-[13.5px] text-heda-mute">{event?.reason || "This link is no longer active."}</p>
        </div>
      </Shell>
    );
  }

  if (phase === "welcome") {
    return (
      <Shell>
        <div className="mb-1 flex items-center gap-2">
          <Sparkles size={18} className="text-heda-gold" />
          <h1 className="font-display text-[20px] font-bold text-heda-ink">See your materials in a real room</h1>
        </div>
        <p className="mb-5 text-[13px] leading-snug text-heda-mute">
          {event?.name ? `${event.name} · ` : ""}Photograph the samples you like and get a designer render in about a
          minute. You get {event?.per_person_limit} free render{event?.per_person_limit === 1 ? "" : "s"}.
        </p>
        <form onSubmit={start} className="space-y-3">
          {event?.collect_contact && (
            <>
              <input
                data-testid="guest-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Your name"
                autoComplete="name"
                className="w-full rounded-xl border border-heda-line bg-heda-cream/40 px-4 py-3 text-[15px] outline-none focus:border-heda-gold"
              />
              <input
                data-testid="guest-phone"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="Mobile number"
                inputMode="tel"
                autoComplete="tel"
                className="w-full rounded-xl border border-heda-line bg-heda-cream/40 px-4 py-3 text-[15px] outline-none focus:border-heda-gold"
              />
            </>
          )}
          {err && <div className="rounded-lg bg-red-50 px-3 py-2 text-[12.5px] text-red-700">{err}</div>}
          <button
            data-testid="guest-start"
            type="submit"
            disabled={busy}
            className="flex w-full items-center justify-center gap-2 rounded-2xl bg-heda-gold px-6 py-3.5 text-[15px] font-semibold text-white shadow-sm hover:bg-heda-gold-soft disabled:opacity-50"
          >
            {busy ? <Loader2 size={16} className="animate-spin" /> : <Sparkles size={16} />} Start designing
          </button>
          {event?.collect_contact && (
            <p className="text-center text-[11px] text-heda-mute">We'll only use your number to follow up about your design.</p>
          )}
        </form>
      </Shell>
    );
  }

  return <App guest={pass} onGuestRefresh={refreshPass} />;
}
