import React, { useEffect, useState } from "react";
import { Loader2, X } from "lucide-react";
import { authHeaders } from "./auth";

const API = `${(process.env.REACT_APP_BACKEND_URL || "").replace(/\/+$/, "")}/api`;

/**
 * "My designs" for QR guests — only their own renders (the server filters by
 * the guest pass). Tapping one loads it into the preview, where they can
 * download or edit it.
 */
export default function GuestGallery({ open, onClose, onPick }) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");
  const [opening, setOpening] = useState(null);

  useEffect(() => {
    if (!open) return;
    setItems(null);
    setError("");
    fetch(`${API}/renders?limit=60`, { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : Promise.reject(r)))
      .then((d) => setItems(d.items || []))
      .catch(() => setError("Couldn't load your designs. Please try again."));
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const pick = async (it) => {
    setOpening(it.id);
    try {
      const r = await fetch(`${API}/renders/${it.id}`, { headers: authHeaders() });
      if (!r.ok) throw new Error();
      const d = await r.json();
      onPick({ id: d.id, image: d.image, scene_id: d.scene_id });
    } catch {
      setError("Couldn't open that design. Please try again.");
    } finally {
      setOpening(null);
    }
  };

  return (
    <div
      data-testid="guest-gallery"
      className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 sm:items-center"
      onClick={onClose}
    >
      <div
        className="max-h-[85vh] w-full overflow-y-auto rounded-t-3xl bg-heda-paper p-5 sm:max-w-2xl sm:rounded-3xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between">
          <h2 className="font-display text-[18px] font-bold text-heda-ink">My designs</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-full p-1.5 text-heda-mute hover:bg-heda-cream hover:text-heda-ink"
          >
            <X size={18} />
          </button>
        </div>
        {error && <p className="mb-3 text-[12.5px] text-red-700">{error}</p>}
        {items === null && !error && (
          <div className="flex justify-center py-10 text-heda-mute">
            <Loader2 size={20} className="animate-spin" />
          </div>
        )}
        {items && items.length === 0 && (
          <p className="py-10 text-center text-[13px] text-heda-mute">
            Your designs will appear here once you create one.
          </p>
        )}
        {items && items.length > 0 && (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            {items.map((it) => (
              <button
                key={it.id}
                type="button"
                data-testid={`guest-gallery-item-${it.id}`}
                onClick={() => pick(it)}
                className="group relative overflow-hidden rounded-2xl border border-heda-line bg-heda-cream text-left"
              >
                <img src={it.thumbnail} alt={it.scene_name || "Design"} className="aspect-[4/3] w-full object-cover" />
                <div className="px-2.5 py-1.5 text-[11.5px] text-heda-ink/80">
                  {it.scene_name || "Design"}
                </div>
                {opening === it.id && (
                  <div className="absolute inset-0 flex items-center justify-center bg-white/60">
                    <Loader2 size={18} className="animate-spin text-heda-ink" />
                  </div>
                )}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
