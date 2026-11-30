import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Loader2,
  Save,
  RotateCcw,
  Eye,
  History,
  Plus,
  Trash2,
  ArrowUp,
  ArrowDown,
  X,
  Undo2,
} from "lucide-react";
import { authHeaders } from "./auth";

const API = `${(process.env.REACT_APP_BACKEND_URL || "").replace(/\/+$/, "")}/api`;

function formatDateTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

async function api(path, opts = {}) {
  const res = await fetch(`${API}${path}`, {
    ...opts,
    headers: { "Content-Type": "application/json", ...authHeaders(), ...(opts.headers || {}) },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

/* ------------------------------ NAV ------------------------------ */
function NavItem({ active, label, modified, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={[
        "flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-[13px] transition",
        active ? "bg-heda-ink text-white" : "text-heda-ink/85 hover:bg-heda-cream",
      ].join(" ")}
    >
      <span className="truncate">{label}</span>
      {modified && (
        <span
          title="Edited — differs from default"
          className={["h-2 w-2 shrink-0 rounded-full", active ? "bg-heda-gold-soft" : "bg-heda-gold"].join(" ")}
        />
      )}
    </button>
  );
}

/* ---------------------------- PREVIEW ---------------------------- */
function PreviewModal({ open, onClose, scenes, styles, initialScene, initialSite }) {
  const [sceneId, setSceneId] = useState(initialScene || "wardrobe");
  const [site, setSite] = useState(!!initialSite);
  const [styleIds, setStyleIds] = useState([]);
  const [propSet, setPropSet] = useState(0);
  const [text, setText] = useState("");
  const [chars, setChars] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (open) {
      setSceneId(initialScene || "wardrobe");
      setSite(!!initialSite);
    }
  }, [open, initialScene, initialSite]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    (async () => {
      setBusy(true);
      setErr("");
      try {
        const d = await api("/prompts/preview", {
          method: "POST",
          body: JSON.stringify({ scene_id: sceneId, styles: styleIds, site, pins: site, products: 2, prop_set: propSet }),
        });
        if (!cancelled) {
          setText(d.prompt);
          setChars(d.chars);
        }
      } catch (e) {
        if (!cancelled) setErr(e.message);
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, sceneId, site, styleIds, propSet]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-3" onClick={onClose}>
      <div
        className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl bg-heda-paper shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-heda-line px-5 py-3">
          <div>
            <div className="font-display text-[16px] font-bold text-heda-ink">Full prompt preview</div>
            <div className="text-[11.5px] text-heda-mute">
              Exactly what the AI receives (with 2 sample images). No AI call, no cost.
            </div>
          </div>
          <button onClick={onClose} className="rounded-full p-2 text-heda-mute hover:bg-heda-cream">
            <X size={16} />
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-2 border-b border-heda-line bg-heda-cream/40 px-5 py-2.5 text-[12px]">
          <select
            value={sceneId}
            onChange={(e) => setSceneId(e.target.value)}
            disabled={site}
            className="rounded-lg border border-heda-line bg-heda-paper px-2 py-1.5 disabled:opacity-40"
          >
            {scenes.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
          <label className="inline-flex items-center gap-1.5 rounded-lg border border-heda-line bg-heda-paper px-2 py-1.5">
            <input type="checkbox" checked={site} onChange={(e) => setSite(e.target.checked)} /> On-site photo with pins
          </label>
          {!site && (
            <select
              value={propSet}
              onChange={(e) => setPropSet(Number(e.target.value))}
              className="rounded-lg border border-heda-line bg-heda-paper px-2 py-1.5"
              title="Which prop set to preview"
            >
              {((scenes.find((x) => x.id === sceneId) || {}).prop_sets || []).map((p, i) => (
                <option key={i} value={i}>
                  Prop set {i + 1}: {p.name}
                </option>
              ))}
            </select>
          )}
          {styles.map((st) => (
            <label
              key={st.id}
              className="inline-flex items-center gap-1 rounded-lg border border-heda-line bg-heda-paper px-2 py-1.5"
            >
              <input
                type="checkbox"
                checked={styleIds.includes(st.id)}
                onChange={(e) => setStyleIds(e.target.checked ? [st.id] : [])}
              />
              {st.label}
            </label>
          ))}
          <span className="ml-auto text-heda-mute">{busy ? "…" : `${chars.toLocaleString()} characters`}</span>
        </div>
        <div className="flex-1 overflow-auto px-5 py-4">
          {err ? (
            <div className="text-sm text-red-700">{err}</div>
          ) : (
            <pre className="whitespace-pre-wrap font-mono text-[11.5px] leading-relaxed text-heda-ink">{text}</pre>
          )}
        </div>
      </div>
    </div>
  );
}

/* ---------------------------- HISTORY ---------------------------- */
function HistoryList({ kind, keyName, onLoad, refreshToken }) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState(null);

  useEffect(() => {
    setItems(null);
  }, [kind, keyName, refreshToken]);

  useEffect(() => {
    if (!open || items) return;
    const q = new URLSearchParams({ kind });
    if (keyName) q.set("key", keyName);
    api(`/prompts/history?${q}`)
      .then((d) => setItems(d.items || []))
      .catch(() => setItems([]));
  }, [open, items, kind, keyName]);

  return (
    <div className="mt-4 rounded-xl border border-heda-line">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-2 px-3 py-2 text-[12.5px] font-semibold text-heda-ink/80"
      >
        <History size={13} /> Version history {open ? "▴" : "▾"}
      </button>
      {open && (
        <div className="border-t border-heda-line px-3 py-2">
          {!items ? (
            <Loader2 size={14} className="animate-spin text-heda-gold" />
          ) : items.length === 0 ? (
            <div className="text-[12px] text-heda-mute">No saved versions yet.</div>
          ) : (
            <ul className="space-y-1.5">
              {items.map((h) => (
                <li key={h.id} className="flex items-center justify-between gap-2 text-[12px]">
                  <span className="text-heda-ink/80">
                    {formatDateTime(h.saved_at)} · {h.saved_by || "—"}
                    {h.note ? <span className="text-heda-mute"> · {h.note}</span> : null}
                  </span>
                  {h.value != null && (
                    <button
                      type="button"
                      onClick={() => onLoad(h.value)}
                      className="shrink-0 rounded-full border border-heda-line px-2.5 py-0.5 text-[11px] font-medium hover:border-heda-gold hover:text-heda-gold"
                    >
                      Load into editor
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

/* --------------------------- TEXT EDITOR --------------------------- */
function TextEditor({ section, maxChars, onSaved, onDirtyChange, onPreview }) {
  const [draft, setDraft] = useState(section.text);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({ kind: "", text: "" });
  const [historyToken, setHistoryToken] = useState(0);

  useEffect(() => {
    setDraft(section.text);
    setMsg({ kind: "", text: "" });
  }, [section.kind, section.key, section.text]);

  const dirty = draft !== section.text;
  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);

  const save = async () => {
    setBusy(true);
    setMsg({ kind: "", text: "" });
    try {
      await api("/prompts", {
        method: "PUT",
        body: JSON.stringify({ kind: section.kind, key: section.key, text: draft }),
      });
      setMsg({ kind: "ok", text: "Saved. The next render uses this." });
      setHistoryToken((t) => t + 1);
      onSaved();
    } catch (e) {
      setMsg({ kind: "err", text: e.message });
    } finally {
      setBusy(false);
    }
  };

  const reset = async () => {
    if (!window.confirm("Reset this prompt to the original default? Your current version stays in Version history.")) return;
    setBusy(true);
    try {
      await api("/prompts/reset", { method: "POST", body: JSON.stringify({ kind: section.kind, key: section.key }) });
      setMsg({ kind: "ok", text: "Reset to default." });
      setHistoryToken((t) => t + 1);
      onSaved();
    } catch (e) {
      setMsg({ kind: "err", text: e.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <h3 className="font-display text-[18px] font-bold text-heda-ink">{section.title}</h3>
        {section.modified ? (
          <span className="rounded-full bg-heda-gold/15 px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-heda-gold">
            Edited
          </span>
        ) : (
          <span className="rounded-full bg-heda-cream px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-heda-mute">
            Default
          </span>
        )}
      </div>
      {section.help && <p className="mb-3 text-[12px] leading-snug text-heda-mute">{section.help}</p>}
      <textarea
        data-testid="prompt-editor"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        spellCheck={false}
        rows={22}
        className="w-full resize-y rounded-xl border border-heda-line bg-heda-cream/30 p-3 font-mono text-[12px] leading-relaxed text-heda-ink outline-none focus:border-heda-gold"
      />
      <div className="mt-1 flex justify-between text-[11px] text-heda-mute">
        <span>{dirty ? "Unsaved changes" : " "}</span>
        <span className={draft.length > maxChars ? "font-semibold text-red-600" : ""}>
          {draft.length.toLocaleString()} / {maxChars.toLocaleString()}
        </span>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button
          data-testid="prompt-save"
          disabled={!dirty || busy}
          onClick={save}
          className="inline-flex items-center gap-1.5 rounded-full bg-heda-gold px-4 py-2 text-[13px] font-semibold text-white shadow-sm hover:bg-heda-gold-soft disabled:opacity-40"
        >
          {busy ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />} Save
        </button>
        <button
          disabled={!dirty || busy}
          onClick={() => setDraft(section.text)}
          className="inline-flex items-center gap-1.5 rounded-full border border-heda-line bg-heda-paper px-3.5 py-2 text-[13px] font-medium text-heda-ink hover:border-heda-gold disabled:opacity-40"
        >
          <Undo2 size={13} /> Undo changes
        </button>
        <button
          onClick={onPreview}
          className="inline-flex items-center gap-1.5 rounded-full border border-heda-line bg-heda-paper px-3.5 py-2 text-[13px] font-medium text-heda-ink hover:border-heda-gold"
        >
          <Eye size={13} /> Preview full prompt
        </button>
        {section.modified && (
          <button
            disabled={busy}
            onClick={reset}
            className="ml-auto inline-flex items-center gap-1.5 rounded-full px-3 py-2 text-[12.5px] font-medium text-heda-mute hover:text-red-700"
          >
            <RotateCcw size={13} /> Reset to default
          </button>
        )}
      </div>
      {dirty && (
        <p className="mt-2 text-[11.5px] text-heda-mute">Preview shows the last <b>saved</b> version — save first to preview your edit.</p>
      )}
      {msg.text && (
        <div
          className={[
            "mt-3 rounded-lg px-3 py-2 text-[12.5px]",
            msg.kind === "ok" ? "bg-heda-olive-tint text-heda-olive" : "bg-red-50 text-red-700",
          ].join(" ")}
        >
          {msg.text}
        </div>
      )}
      <HistoryList
        kind={section.kind}
        keyName={section.key}
        refreshToken={historyToken}
        onLoad={(v) => typeof v === "string" && setDraft(v)}
      />
    </div>
  );
}

/* --------------------------- STYLES EDITOR --------------------------- */
function StylesEditor({ styles, modified, onSaved, onDirtyChange }) {
  const [rows, setRows] = useState(styles);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({ kind: "", text: "" });
  const [historyToken, setHistoryToken] = useState(0);

  useEffect(() => setRows(styles), [styles]);
  const dirty = JSON.stringify(rows) !== JSON.stringify(styles);
  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);

  const update = (i, patch) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const move = (i, d) =>
    setRows((r) => {
      const n = [...r];
      const j = i + d;
      if (j < 0 || j >= n.length) return r;
      [n[i], n[j]] = [n[j], n[i]];
      return n;
    });

  const save = async () => {
    setBusy(true);
    setMsg({ kind: "", text: "" });
    try {
      await api("/prompts", {
        method: "PUT",
        body: JSON.stringify({ kind: "styles", styles: rows.map(({ id, label, prompt }) => ({ id, label, prompt })) }),
      });
      setMsg({ kind: "ok", text: "Saved. Staff see the new style buttons on their next page load." });
      setHistoryToken((t) => t + 1);
      onSaved();
    } catch (e) {
      setMsg({ kind: "err", text: e.message });
    } finally {
      setBusy(false);
    }
  };

  const reset = async () => {
    if (!window.confirm("Reset styles to the defaults (European, Minimal, Maximalist, Japandi, Contemporary Indian, Hotel Luxe)?")) return;
    setBusy(true);
    try {
      await api("/prompts/reset", { method: "POST", body: JSON.stringify({ kind: "styles" }) });
      setHistoryToken((t) => t + 1);
      onSaved();
    } catch (e) {
      setMsg({ kind: "err", text: e.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <div className="mb-1 flex items-center gap-2">
        <h3 className="font-display text-[18px] font-bold text-heda-ink">Design styles</h3>
        <span
          className={[
            "rounded-full px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider",
            modified ? "bg-heda-gold/15 text-heda-gold" : "bg-heda-cream text-heda-mute",
          ].join(" ")}
        >
          {modified ? "Edited" : "Default"}
        </span>
      </div>
      <p className="mb-4 text-[12px] leading-snug text-heda-mute">
        These are the style buttons staff see under &quot;Design Style&quot; (they pick one). The <b>name</b> is the button label;
        the <b>description</b> is what the AI is told when that style is picked. Up to 10 styles.
      </p>
      <div className="space-y-3">
        {rows.map((r, i) => (
          <div key={r.id || `new-${i}`} className="rounded-xl border border-heda-line bg-heda-paper p-3">
            <div className="mb-2 flex items-center gap-2">
              <input
                value={r.label}
                maxLength={30}
                onChange={(e) => update(i, { label: e.target.value })}
                placeholder="Style name, e.g. European"
                className="flex-1 rounded-lg border border-heda-line bg-heda-cream/30 px-3 py-1.5 text-[13.5px] font-semibold outline-none focus:border-heda-gold"
              />
              <button onClick={() => move(i, -1)} disabled={i === 0} className="rounded-full p-1.5 text-heda-mute hover:bg-heda-cream disabled:opacity-30" title="Move up">
                <ArrowUp size={14} />
              </button>
              <button onClick={() => move(i, 1)} disabled={i === rows.length - 1} className="rounded-full p-1.5 text-heda-mute hover:bg-heda-cream disabled:opacity-30" title="Move down">
                <ArrowDown size={14} />
              </button>
              <button
                onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}
                disabled={rows.length <= 1}
                className="rounded-full p-1.5 text-heda-mute hover:bg-red-50 hover:text-red-700 disabled:opacity-30"
                title="Remove style"
              >
                <Trash2 size={14} />
              </button>
            </div>
            <textarea
              value={r.prompt}
              maxLength={800}
              rows={2}
              onChange={(e) => update(i, { prompt: e.target.value })}
              placeholder="What the AI should do for this style — palette, details, mood…"
              className="w-full resize-y rounded-lg border border-heda-line bg-heda-cream/30 p-2.5 text-[12.5px] leading-relaxed outline-none focus:border-heda-gold"
            />
          </div>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button
          disabled={rows.length >= 10}
          onClick={() => setRows((rs) => [...rs, { id: "", label: "", prompt: "" }])}
          className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-heda-gold px-3.5 py-2 text-[13px] font-medium text-heda-gold hover:bg-heda-gold-tint disabled:opacity-40"
        >
          <Plus size={13} /> Add style
        </button>
        <button
          disabled={!dirty || busy}
          onClick={save}
          className="inline-flex items-center gap-1.5 rounded-full bg-heda-gold px-4 py-2 text-[13px] font-semibold text-white shadow-sm hover:bg-heda-gold-soft disabled:opacity-40"
        >
          {busy ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />} Save styles
        </button>
        <button
          disabled={!dirty || busy}
          onClick={() => setRows(styles)}
          className="inline-flex items-center gap-1.5 rounded-full border border-heda-line bg-heda-paper px-3.5 py-2 text-[13px] font-medium hover:border-heda-gold disabled:opacity-40"
        >
          <Undo2 size={13} /> Undo changes
        </button>
        {modified && (
          <button
            disabled={busy}
            onClick={reset}
            className="ml-auto inline-flex items-center gap-1.5 rounded-full px-3 py-2 text-[12.5px] font-medium text-heda-mute hover:text-red-700"
          >
            <RotateCcw size={13} /> Reset to default
          </button>
        )}
      </div>
      {msg.text && (
        <div
          className={[
            "mt-3 rounded-lg px-3 py-2 text-[12.5px]",
            msg.kind === "ok" ? "bg-heda-olive-tint text-heda-olive" : "bg-red-50 text-red-700",
          ].join(" ")}
        >
          {msg.text}
        </div>
      )}
      <HistoryList
        kind="styles"
        refreshToken={historyToken}
        onLoad={(v) => Array.isArray(v) && setRows(v)}
      />
    </div>
  );
}

/* --------------------------- PROP SETS EDITOR --------------------------- */
function PropSetsEditor({ sceneId, sceneName, sets, modified, onSaved, onDirtyChange }) {
  const [rows, setRows] = useState(sets);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({ kind: "", text: "" });
  const [historyToken, setHistoryToken] = useState(0);

  useEffect(() => {
    setRows(sets);
    setMsg({ kind: "", text: "" });
  }, [sets, sceneId]);
  const dirty = JSON.stringify(rows) !== JSON.stringify(sets);
  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);

  const update = (i, patch) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...patch } : x)));

  const save = async () => {
    setBusy(true);
    setMsg({ kind: "", text: "" });
    try {
      await api("/prompts", {
        method: "PUT",
        body: JSON.stringify({ kind: "props", key: sceneId, prop_sets: rows.map(({ name, text }) => ({ name, text })) }),
      });
      setMsg({ kind: "ok", text: "Saved. Renders rotate through these sets from now on." });
      setHistoryToken((t) => t + 1);
      onSaved();
    } catch (e) {
      setMsg({ kind: "err", text: e.message });
    } finally {
      setBusy(false);
    }
  };

  const reset = async () => {
    if (!window.confirm(`Reset the ${sceneName} prop sets to the defaults?`)) return;
    setBusy(true);
    try {
      await api("/prompts/reset", { method: "POST", body: JSON.stringify({ kind: "props", key: sceneId }) });
      setHistoryToken((t) => t + 1);
      onSaved();
    } catch (e) {
      setMsg({ kind: "err", text: e.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-8 border-t border-heda-line pt-6">
      <div className="mb-1 flex items-center gap-2">
        <h3 className="font-display text-[16px] font-bold text-heda-ink">Prop sets</h3>
        <span
          className={[
            "rounded-full px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider",
            modified ? "bg-heda-gold/15 text-heda-gold" : "bg-heda-cream text-heda-mute",
          ].join(" ")}
        >
          {modified ? "Edited" : "Default"}
        </span>
      </div>
      <p className="mb-4 text-[12px] leading-snug text-heda-mute">
        Props + light for this scene. Renders take turns: set 1, then 2, then 3, then back to 1 — so the 3 Variations
        always look different. Keep props off the customer&apos;s material.
      </p>
      <div className="space-y-3">
        {rows.map((r, i) => (
          <div key={i} className="rounded-xl border border-heda-line bg-heda-paper p-3">
            <div className="mb-2 flex items-center gap-2">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-heda-ink text-[11px] font-bold text-white">
                {i + 1}
              </span>
              <input
                value={r.name}
                maxLength={30}
                onChange={(e) => update(i, { name: e.target.value })}
                placeholder="Set name, e.g. Evening"
                className="flex-1 rounded-lg border border-heda-line bg-heda-cream/30 px-3 py-1.5 text-[13px] font-semibold outline-none focus:border-heda-gold"
              />
              <button
                onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}
                disabled={rows.length <= 1}
                className="rounded-full p-1.5 text-heda-mute hover:bg-red-50 hover:text-red-700 disabled:opacity-30"
                title="Remove set"
              >
                <Trash2 size={14} />
              </button>
            </div>
            <textarea
              value={r.text}
              maxLength={1500}
              rows={3}
              onChange={(e) => update(i, { text: e.target.value })}
              placeholder="Light / time of day, then the props — e.g. Evening lamplight. A velvet bench, an olive tree…"
              className="w-full resize-y rounded-lg border border-heda-line bg-heda-cream/30 p-2.5 text-[12.5px] leading-relaxed outline-none focus:border-heda-gold"
            />
          </div>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button
          disabled={rows.length >= 5}
          onClick={() => setRows((rs) => [...rs, { name: "", text: "" }])}
          className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-heda-gold px-3.5 py-2 text-[13px] font-medium text-heda-gold hover:bg-heda-gold-tint disabled:opacity-40"
        >
          <Plus size={13} /> Add set
        </button>
        <button
          disabled={!dirty || busy}
          onClick={save}
          className="inline-flex items-center gap-1.5 rounded-full bg-heda-gold px-4 py-2 text-[13px] font-semibold text-white shadow-sm hover:bg-heda-gold-soft disabled:opacity-40"
        >
          {busy ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />} Save prop sets
        </button>
        <button
          disabled={!dirty || busy}
          onClick={() => setRows(sets)}
          className="inline-flex items-center gap-1.5 rounded-full border border-heda-line bg-heda-paper px-3.5 py-2 text-[13px] font-medium hover:border-heda-gold disabled:opacity-40"
        >
          <Undo2 size={13} /> Undo changes
        </button>
        {modified && (
          <button
            disabled={busy}
            onClick={reset}
            className="ml-auto inline-flex items-center gap-1.5 rounded-full px-3 py-2 text-[12.5px] font-medium text-heda-mute hover:text-red-700"
          >
            <RotateCcw size={13} /> Reset to default
          </button>
        )}
      </div>
      {msg.text && (
        <div
          className={[
            "mt-3 rounded-lg px-3 py-2 text-[12.5px]",
            msg.kind === "ok" ? "bg-heda-olive-tint text-heda-olive" : "bg-red-50 text-red-700",
          ].join(" ")}
        >
          {msg.text}
        </div>
      )}
      <HistoryList kind="props" keyName={sceneId} refreshToken={historyToken} onLoad={(v) => Array.isArray(v) && setRows(v)} />
    </div>
  );
}

/* ------------------------------ PAGE ------------------------------ */
export default function Prompts() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [sel, setSel] = useState({ kind: "scene", key: "wardrobe" });
  const [dirtyText, setDirtyText] = useState(false);
  const [dirtyProps, setDirtyProps] = useState(false);
  const dirty = dirtyText || dirtyProps;
  const [preview, setPreview] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await api("/prompts"));
      setErr("");
    } catch (e) {
      setErr(e.message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const choose = (next) => {
    if (dirty && !window.confirm("You have unsaved changes. Leave without saving?")) return;
    setDirtyText(false);
    setDirtyProps(false);
    setSel(next);
  };

  const section = useMemo(() => {
    if (!data) return null;
    if (sel.kind === "scene") {
      const s = data.scenes.find((x) => x.id === sel.key);
      return s && { kind: "scene", key: s.id, title: `${s.name} scene`, help: data.scene_slots_help, text: s.text, modified: s.modified };
    }
    if (sel.kind === "block") {
      const b = data.blocks.find((x) => x.key === sel.key);
      return b && { kind: "block", key: b.key, title: b.label, help: b.help, text: b.text, modified: b.modified };
    }
    return null;
  }, [data, sel]);

  const onDirtyChange = useCallback((d) => setDirtyText(d), []);
  const onPropsDirtyChange = useCallback((d) => setDirtyProps(d), []);
  const sceneData = sel.kind === "scene" && data ? data.scenes.find((x) => x.id === sel.key) : null;

  if (err) return <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{err}</div>;
  if (!data)
    return (
      <div className="flex justify-center py-16">
        <Loader2 className="animate-spin text-heda-gold" />
      </div>
    );

  return (
    <div data-testid="prompts-view">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <p className="text-[12.5px] text-heda-mute">
          Edit what the AI is told. Changes apply to the <b>next render</b> — no redeploy needed.
        </p>
        {data.updated_at && (
          <span className="text-[11.5px] text-heda-mute">
            Last change {formatDateTime(data.updated_at)}
            {data.updated_by ? ` by ${data.updated_by}` : ""}
          </span>
        )}
      </div>
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[240px_1fr]">
        <aside className="h-fit rounded-2xl border border-heda-line bg-heda-paper p-2 lg:sticky lg:top-28">
          <div className="px-3 pb-1 pt-2 text-[10.5px] font-semibold uppercase tracking-wider text-heda-mute">
            Showroom scenes
          </div>
          {data.scenes.map((s) => (
            <NavItem
              key={s.id}
              label={s.name}
              modified={s.modified}
              active={sel.kind === "scene" && sel.key === s.id}
              onClick={() => choose({ kind: "scene", key: s.id })}
            />
          ))}
          <div className="px-3 pb-1 pt-4 text-[10.5px] font-semibold uppercase tracking-wider text-heda-mute">Styles</div>
          <NavItem
            label="Design styles"
            modified={data.styles_modified}
            active={sel.kind === "styles"}
            onClick={() => choose({ kind: "styles" })}
          />
          <div className="px-3 pb-1 pt-4 text-[10.5px] font-semibold uppercase tracking-wider text-heda-mute">
            Shared rules
          </div>
          {data.blocks.map((b) => (
            <NavItem
              key={b.key}
              label={b.label}
              modified={b.modified}
              active={sel.kind === "block" && sel.key === b.key}
              onClick={() => choose({ kind: "block", key: b.key })}
            />
          ))}
        </aside>
        <section className="rounded-2xl border border-heda-line bg-heda-paper p-4 md:p-6">
          {sel.kind === "styles" ? (
            <StylesEditor styles={data.styles} modified={data.styles_modified} onSaved={load} onDirtyChange={onDirtyChange} />
          ) : section ? (
            <>
              <TextEditor
                section={section}
                maxChars={data.max_chars}
                onSaved={load}
                onDirtyChange={onDirtyChange}
                onPreview={() => setPreview(true)}
              />
              {sceneData && (
                <PropSetsEditor
                  sceneId={sceneData.id}
                  sceneName={sceneData.name}
                  sets={sceneData.prop_sets}
                  modified={sceneData.prop_sets_modified}
                  onSaved={load}
                  onDirtyChange={onPropsDirtyChange}
                />
              )}
            </>
          ) : null}
        </section>
      </div>
      <PreviewModal
        open={preview}
        onClose={() => setPreview(false)}
        scenes={data.scenes}
        styles={data.styles}
        initialScene={sel.kind === "scene" ? sel.key : "wardrobe"}
        initialSite={sel.kind === "block" && (sel.key === "site_rules" || sel.key === "system_site")}
      />
    </div>
  );
}
