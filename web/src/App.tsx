import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, AppConfig, Asset, Character, Episode, Job, Line, Location, Project, Shot, SoundPlan, DirectorPlan, DirectorShot, Short, Speaker, SystemInfo, VoiceOptions, DubRow } from "./api";

// ---------------------------------------------------------------------------
// Tiny hash router: #/  #/project/1  #/episode/2  #/settings
// ---------------------------------------------------------------------------
function useRoute(): [string[], (to: string) => void] {
  const parse = () => window.location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const [route, setRoute] = useState(parse);
  useEffect(() => {
    const on = () => setRoute(parse());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return [route, (to: string) => { window.location.hash = to; }];
}

// Shared job list, polled while anything is running.
function useJobs() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [tick, setTick] = useState(0);
  const refresh = useCallback(() => setTick((t) => t + 1), []);
  useEffect(() => {
    let alive = true;
    api.get<Job[]>("/jobs?limit=60").then((j) => alive && setJobs(j)).catch(() => {});
    return () => { alive = false; };
  }, [tick]);
  const active = jobs.some((j) => j.status === "queued" || j.status === "running");
  useEffect(() => {
    const t = setInterval(refresh, active ? 2000 : 10000);
    return () => clearInterval(t);
  }, [active, refresh]);
  return { jobs, refresh, active };
}

type JobsCtx = ReturnType<typeof useJobs>;

export default function App() {
  const [route, go] = useRoute();
  const jobsCtx = useJobs();
  const [showJobs, setShowJobs] = useState(false);
  const [error, setError] = useState("");
  const running = jobsCtx.jobs.filter((j) => j.status === "running" || j.status === "queued").length;
  const failedRecent = jobsCtx.jobs.filter((j) => j.status === "failed").length;

  const notify = useCallback((e: unknown) => setError(e instanceof Error ? e.message : String(e)), []);

  let page;
  if (route[0] === "project" && route[1]) page = <ProjectPage id={+route[1]} go={go} notify={notify} jobs={jobsCtx} />;
  else if (route[0] === "episode" && route[1]) page = <EpisodePage id={+route[1]} go={go} notify={notify} jobs={jobsCtx} />;
  else if (route[0] === "settings") page = <SettingsPage notify={notify} />;
  else page = <Home go={go} notify={notify} />;

  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="#/">🎬 Anime Studio</a>
        <nav>
          <a href="#/">Series</a>
          <a href="#/settings">Settings</a>
        </nav>
        <button className={`jobs-btn ${running ? "busy" : ""}`} onClick={() => setShowJobs(!showJobs)}>
          {running ? `⏳ ${running} working` : "Jobs"}{failedRecent ? ` · ⚠ ${failedRecent}` : ""}
        </button>
      </header>
      {error && (
        <div className="error-bar" onClick={() => setError("")}>
          ⚠ {error} <span className="muted">(click to close)</span>
        </div>
      )}
      <main>{page}</main>
      {showJobs && <JobsDrawer ctx={jobsCtx} onClose={() => setShowJobs(false)} notify={notify} />}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Home: list of series
// ---------------------------------------------------------------------------
function Home({ go, notify }: { go: (s: string) => void; notify: (e: unknown) => void }) {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [name, setName] = useState("");
  useEffect(() => { api.get<Project[]>("/projects").then(setProjects).catch(notify); }, [notify]);
  const create = async () => {
    try {
      const p = await api.post<Project>("/projects", { name: name || "New series" });
      go(`/project/${p.id}`);
    } catch (e) { notify(e); }
  };
  return (
    <div className="page">
      <h1>Your series</h1>
      {projects === null ? <p>Loading…</p> : (
        <div className="cards">
          {projects.map((p) => (
            <a key={p.id} className="card link-card" href={`#/project/${p.id}`}>
              <h3>{p.name}</h3>
              <p className="muted">{p.characters.length} characters · {p.episodes.length} episodes</p>
            </a>
          ))}
        </div>
      )}
      <div className="row gap">
        <input placeholder="New series name" value={name} onChange={(e) => setName(e.target.value)} />
        <button onClick={create}>+ New series</button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Project page: characters, voices, episodes
// ---------------------------------------------------------------------------
function ProjectPage({ id, go, notify, jobs }: { id: number; go: (s: string) => void; notify: (e: unknown) => void; jobs: JobsCtx }) {
  const [p, setP] = useState<Project | null>(null);
  const [voices, setVoices] = useState<string[]>([]);
  const load = useCallback(() => api.get<Project>(`/projects/${id}`).then(setP).catch(notify), [id, notify]);
  useEffect(() => { load(); api.get<string[]>("/voices").then(setVoices).catch(() => {}); }, [load]);
  // reload when a master-picture job finishes
  // Reload the series page whenever a character or place job finishes, so new pictures show at once
  const doneCount = jobs.jobs.filter((j) => ["character_master", "character_turnaround", "character_expressions", "train_face",
    "location_plate", "location_ambience"].includes(j.type) && (j.status === "done" || j.status === "failed")).length;
  useEffect(() => { load(); }, [doneCount, load]);

  if (!p) return <div className="page">Loading…</div>;
  return (
    <div className="page">
      <h1>{p.name}</h1>

      <section>
        <h2>1 · Characters</h2>
        <p className="muted">
          Every shot uses these master pictures as references, so faces stay the same. Upload the masters you already
          made, or click “Generate”. Characters without a picture (like the hidden-face Stranger) use their text only.
        </p>
        <div className="cards">
          {p.characters.map((c) => <CharacterCard key={c.id} c={c} reload={load} notify={notify} jobs={jobs} />)}
        </div>
        <AddCharacter projectId={p.id} reload={load} notify={notify} />
      </section>

      <section>
        <h2>1b · Locations</h2>
        <p className="muted">
          <b>What this does:</b> every place in your story (the dorm room, the train, the auditorium…) gets one fixed
          description and one empty picture of it, with no people. Every shot in that place uses this picture as its
          background reference, so the same room looks the same in every shot. Places are found in your shot
          descriptions by themselves. <b>Button:</b> “Make picture” (the one-click episode makes missing ones by itself).
          <b> Cost:</b> one picture per place, made once (about 1 minute of GPU, roughly 1 cent).
        </p>
        <div className="row gap wrap">
          <button className="primary" onClick={() => api.post(`/projects/${p.id}/plates`).then(jobs.refresh).catch(notify)}
            title="Makes every missing place picture, and remakes the ones made before the no-people fix">Make missing / old place pictures</button>
          <button onClick={() => confirm("Make every place picture again?") && api.post(`/projects/${p.id}/plates?redo=true`).then(jobs.refresh).catch(notify)}>
            Make all place pictures again</button>
        </div>
        <div className="cards">
          {(p.locations || []).map((loc) => <LocationCard key={loc.id} loc={loc} reload={load} notify={notify} jobs={jobs} />)}
        </div>
        <AddLocation projectId={p.id} reload={load} notify={notify} />
      </section>

      <section>
        <h2>2 · Voices and languages</h2>
        <VoicesSection p={p} voices={voices} reload={load} notify={notify} />
      </section>

      <section>
        <h2>3 · Episodes</h2>
        <div className="cards">
          {p.episodes.map((e) => (
            <a key={e.id} className="card link-card" href={`#/episode/${e.id}`}>
              <h3>Episode {e.number}</h3>
              <p>{e.title}</p>
              <p className="muted">{e.shots} shots</p>
            </a>
          ))}
        </div>
        <ImportPack projectId={p.id} onDone={(eid) => go(`/episode/${eid}`)} notify={notify} />
      </section>

      <section>
        <h2>Look of the series</h2>
        <StyleEditor p={p} reload={load} notify={notify} />
      </section>
    </div>
  );
}

const CAMERA_CHOICES: [string, string][] = [
  ["static", "Still camera (only the people move)"], ["push_in", "Slow push in"], ["pull_back", "Pull back (reveal the place)"],
  ["pan_left", "Pan left"], ["pan_right", "Pan right"], ["orbit", "Orbit around"], ["tracking", "Follow the person"],
  ["handheld", "Handheld (fights, tension)"], ["crane_up", "Rise up (crane)"], ["tilt_up", "Tilt up"],
  ["dolly_zoom", "Dolly zoom (shock moment)"],
];

function LocationCard({ loc, reload, notify, jobs }: { loc: Location; reload: () => void; notify: (e: unknown) => void; jobs: JobsCtx }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(loc.name);
  const [desc, setDesc] = useState(loc.description);
  const [amb, setAmb] = useState(loc.ambience || "");
  useEffect(() => { setName(loc.name); setDesc(loc.description); setAmb(loc.ambience || ""); }, [loc]);
  const busy = jobs.jobs.some((j) => j.type === "location_plate" && j.params?.location_id === loc.id && (j.status === "queued" || j.status === "running"));
  return (
    <div className="card char-card">
      <div className="thumb">{loc.plate_url ? <img src={loc.plate_url} alt={loc.name} /> : <div className="empty">No picture yet</div>}</div>
      <h3>{loc.name} <span className="chip">{loc.key}</span></h3>
      <div className="row gap wrap">
        <button disabled={busy} title="Make the empty picture of this place (no people)"
          onClick={() => api.post(`/locations/${loc.id}/plate`).then(jobs.refresh).catch(notify)}>
          {busy ? "Making…" : loc.plate_url ? "Make again" : "Make picture"}</button>
        <button title="Make this place's quiet background sound (looped under its shots)"
          onClick={() => api.post(`/locations/${loc.id}/ambience`).then(jobs.refresh).catch(notify)}>
          {loc.ambience_url ? "Room sound again" : "Make room sound"}</button>
        <button className="ghost" onClick={() => setOpen(!open)}>{open ? "Close" : "Edit details"}</button>
      </div>
      {loc.ambience_url && <audio controls src={loc.ambience_url} preload="none" />}
      {open && (
        <div className="stack">
          <label>Name</label>
          <input value={name} onChange={(e) => setName(e.target.value)} />
          <label>How this place always looks (furniture, colours, light). Changing it clears the picture.</label>
          <textarea rows={4} value={desc} onChange={(e) => setDesc(e.target.value)} />
          <label>Room sound (what you hear there). Changing it clears the sound.</label>
          <input value={amb} onChange={(e) => setAmb(e.target.value)} />
          <button className="primary" onClick={() => api.patch(`/locations/${loc.id}`, { name, description: desc, ambience: amb })
            .then(() => { setOpen(false); reload(); }).catch(notify)}>Save</button>
        </div>
      )}
    </div>
  );
}

function AddLocation({ projectId, reload, notify }: { projectId: number; reload: () => void; notify: (e: unknown) => void }) {
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  return (
    <div className="row gap wrap">
      <input placeholder="New place (e.g. Rooftop)" value={name} onChange={(e) => setName(e.target.value)} />
      <input placeholder="How it looks" value={desc} onChange={(e) => setDesc(e.target.value)} style={{ minWidth: 320 }} />
      <button disabled={!name.trim()} onClick={() => api.post(`/projects/${projectId}/locations`, { name, description: desc })
        .then(() => { setName(""); setDesc(""); reload(); }).catch(notify)}>+ Add place</button>
    </div>
  );
}

const SHEET_SLOTS: Record<"turnaround" | "expressions", string[]> = {
  turnaround: ["Front", "Side", "Back", "Face"],
  expressions: ["neutral", "happy smiling", "laughing", "sad with teary eyes", "angry", "surprised",
    "embarrassed and blushing", "determined"],
};

/** Put your own picture (for example made in Meta AI) into one view or one expression box. */
function SheetUpload({ c, reload, notify }: { c: Character; reload: () => void; notify: (e: unknown) => void }) {
  const [sheet, setSheet] = useState<"turnaround" | "expressions">("turnaround");
  const [slot, setSlot] = useState("Front");
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLInputElement>(null);
  return (
    <div className="row gap wrap muted" title="Pictures you made yourself replace that one box; the other boxes stay as they are">
      <span>Use my own picture for</span>
      <select value={sheet} onChange={(e) => { const k = e.target.value as "turnaround" | "expressions"; setSheet(k); setSlot(SHEET_SLOTS[k][0]); }}>
        <option value="turnaround">View</option>
        <option value="expressions">Expression</option>
      </select>
      <select value={slot} onChange={(e) => setSlot(e.target.value)}>
        {SHEET_SLOTS[sheet].map((s) => <option key={s} value={s}>{s.split(" with ")[0].split(" and ")[0]}</option>)}
      </select>
      <button disabled={busy} onClick={() => ref.current?.click()}>{busy ? "Uploading…" : "Upload picture"}</button>
      <input ref={ref} type="file" accept="image/*" hidden onChange={async (e) => {
        const f = e.target.files?.[0];
        e.target.value = "";
        if (!f) return;
        setBusy(true);
        try {
          await api.upload(`/characters/${c.id}/sheet-picture?sheet=${sheet}&slot=${encodeURIComponent(slot)}`, f);
          reload();
        } catch (err) { notify(err); } finally { setBusy(false); }
      }} />
    </div>
  );
}

function CharacterCard({ c, reload, notify, jobs }: { c: Character; reload: () => void; notify: (e: unknown) => void; jobs: JobsCtx }) {
  const [open, setOpen] = useState(false);
  const [desc, setDesc] = useState(c.description);
  const [masters, setMasters] = useState<Asset[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);
  const busy = jobs.jobs.some((j) => j.type === "character_master" && j.params?.character_id === c.id && (j.status === "queued" || j.status === "running"));
  const busySheet = jobs.jobs.some((j) => j.type === "character_turnaround" && j.params?.character_id === c.id && (j.status === "queued" || j.status === "running"));
  const busyExpr = jobs.jobs.some((j) => j.type === "character_expressions" && j.params?.character_id === c.id && (j.status === "queued" || j.status === "running"));
  const loadMasters = () => api.get<Asset[]>(`/characters/${c.id}/masters`).then(setMasters).catch(notify);
  useEffect(() => { if (open) loadMasters(); }, [open, c.master_asset_id]);

  return (
    <div className="card char-card">
      <div className="thumb">{c.master_url ? <img src={c.master_url} alt={c.name} /> : <div className="empty">No master picture</div>}</div>
      <h3>{c.name} <span className="chip">{c.key}</span>
        {c.master_placeholder && <span className="chip test" title="Made in Test mode. Click Generate (GPU mode) or Upload to replace it.">test picture</span>}
        {c.master_toy && <span className="chip test" title="Made with the old cartoon look. It is never used as a face reference. Pick a realistic picture under Edit details, or press Generate.">old cartoon look</span>}
        {c.master_url && !c.master_placeholder && (c.approved
          ? <span className="chip ok" title="This face is used in every shot">✓ approved</span>
          : <span className="chip test" title="The one-click episode waits until you approve this face">needs your OK</span>)}
        {c.face_model === "ready" && <span className="chip ok" title={`Trained face ${c.face_model_file}, saved on this PC and uploaded to new pods by itself`}>trained face</span>}
        {c.face_model === "training" && <span className="chip">training face…</span>}
        {c.face_model === "failed" && <span className="chip test">face training failed</span>}</h3>
      {c.approved_face_url && c.approved_face_url !== c.master_url &&
        <div className="muted row gap"><img src={c.approved_face_url} alt="approved face" style={{ height: 48, borderRadius: 4 }} />
          Generate keeps this approved face</div>}
      <div className="row gap wrap">
        {c.master_url && !c.master_placeholder && !c.approved && !busy &&
          <button className="primary" onClick={() => api.patch(`/characters/${c.id}`, { approved: true }).then(reload).catch(notify)}>✓ Approve face</button>}
        <button onClick={() => fileRef.current?.click()}>Upload</button>
        <button disabled={busy} title={c.has_approved_face ? "Makes this character again with the SAME approved face (better quality, new details)" : "Makes this character's face"}
          onClick={() => api.post(`/characters/${c.id}/generate-master`).then(jobs.refresh).catch(notify)}>
          {busy ? "Generating…" : c.has_approved_face ? "Generate (same face)" : "Generate"}
        </button>
        {c.has_approved_face && <button disabled={busy} className="ghost" title="Invents a completely new face (the approved one is ignored)"
          onClick={() => confirm(`Make a completely NEW face for ${c.name}? The approved face will not be used.`) &&
            api.post(`/characters/${c.id}/generate-master`, { new_face: true }).then(jobs.refresh).catch(notify)}>New face</button>}
        {c.master_url && <button disabled={busySheet} title="Makes front, side and back views plus a face close-up (replaces pictures you uploaded for the views)"
          onClick={() => api.post(`/characters/${c.id}/turnaround`).then(jobs.refresh).catch(notify)}>
          {busySheet ? "Making views…" : "Front/side/back views"}</button>}
        {c.master_url && <button disabled={busyExpr} title="Makes the same face in eight expressions (replaces pictures you uploaded for the expressions)"
          onClick={() => api.post(`/characters/${c.id}/expressions`).then(jobs.refresh).catch(notify)}>
          {busyExpr ? "Making expressions…" : "Expressions"}</button>}
        {c.approved && c.face_model !== "training" && <button title="Train this face once on the GPU pod (1 to 2 hours). Usually starts by itself."
          onClick={() => api.post(`/characters/${c.id}/train-face`).then(jobs.refresh).catch(notify)}>
          {c.face_model === "ready" ? "Train face again" : "Train face"}</button>}
        <button className="ghost" onClick={() => setOpen(!open)}>{open ? "Close" : "Edit details"}</button>
      </div>
      {c.master_url && <SheetUpload c={c} reload={reload} notify={notify} />}
      {c.turnaround_url && <a href={c.turnaround_url} target="_blank" rel="noreferrer">
        <img className="turnaround" src={c.turnaround_url} alt={`${c.name} front, side and back`} /></a>}
      {c.expressions_url && <a href={c.expressions_url} target="_blank" rel="noreferrer">
        <img className="turnaround" src={c.expressions_url} alt={`${c.name} expressions`} /></a>}
      <input ref={fileRef} type="file" accept="image/*" hidden onChange={async (e) => {
        const f = e.target.files?.[0];
        if (f) { try { await api.upload(`/characters/${c.id}/master`, f); reload(); } catch (err) { notify(err); } }
      }} />
      {open && (
        <div className="stack">
          <label>Description used in every prompt</label>
          <textarea rows={6} value={desc} onChange={(e) => setDesc(e.target.value)} />
          <button onClick={() => api.patch(`/characters/${c.id}`, { description: desc }).then(reload).catch(notify)}>Save</button>
          <SheetEditor c={c} reload={reload} notify={notify} />
          {masters.length > 0 && <label>All master pictures (click to use)</label>}
          <div className="variants">
            {masters.map((a) => (
              <img key={a.id} src={a.url} className={a.id === c.master_asset_id ? "picked" : ""}
                   onClick={() => api.put(`/characters/${c.id}/master`, { asset_id: a.id }).then(reload).catch(notify)} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function SheetEditor({ c, reload, notify }: { c: Character; reload: () => void; notify: (e: unknown) => void }) {
  const [fields, setFields] = useState<{ key: string; label: string; hint: string }[]>([]);
  const [sheet, setSheet] = useState<Record<string, string>>(c.sheet ?? {});
  useEffect(() => { api.get<{ key: string; label: string; hint: string }[]>("/sheet-fields").then(setFields).catch(() => {}); }, []);
  useEffect(() => { setSheet(c.sheet ?? {}); }, [c.sheet]);
  return (
    <div className="stack sheet">
      <div className="row between wrap">
        <b>Character sheet (locked in every frame)</b>
        <button className="ghost" onClick={() => api.post(`/characters/${c.id}/suggest-sheet`).then(reload).catch(notify)}>Fill suggested details</button>
      </div>
      <div className="sheet-grid">
        {fields.map((f) => (
          <label key={f.key}>{f.label}
            {f.key === "other_outfits" || f.key === "outfit"
              ? <textarea rows={2} placeholder={f.hint} value={sheet[f.key] ?? ""} onChange={(e) => setSheet({ ...sheet, [f.key]: e.target.value })} />
              : <input placeholder={f.hint} value={sheet[f.key] ?? ""} onChange={(e) => setSheet({ ...sheet, [f.key]: e.target.value })} />}
          </label>
        ))}
      </div>
      <button onClick={() => api.patch(`/characters/${c.id}`, { sheet }).then(reload).catch(notify)}>Save sheet</button>
      <div className="muted">After changing the sheet, press Generate for a new master picture, check it, then Approve.</div>
    </div>
  );
}

function AddCharacter({ projectId, reload, notify }: { projectId: number; reload: () => void; notify: (e: unknown) => void }) {
  const [key, setKey] = useState("");
  const [name, setName] = useState("");
  return (
    <div className="row gap wrap">
      <input placeholder="Short key (e.g. RIN)" value={key} onChange={(e) => setKey(e.target.value)} />
      <input placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
      <button onClick={() => api.post(`/projects/${projectId}/characters`, { key, name, aliases: [name] })
        .then(() => { setKey(""); setName(""); reload(); }).catch(notify)}>+ Add character</button>
    </div>
  );
}

function VoicesSection({ p, voices, reload, notify }: { p: Project; voices: string[]; reload: () => void; notify: (e: unknown) => void }) {
  const [opts, setOpts] = useState<VoiceOptions | null>(null);
  const [lang, setLang] = useState("en");
  useEffect(() => { api.get<VoiceOptions>("/voice-options").then(setOpts).catch(notify); }, [notify]);
  if (!opts) return <p>Loading…</p>;
  const dubLangs = p.languages ?? [];
  const toggleLang = (code: string) => {
    const next = dubLangs.includes(code) ? dubLangs.filter((x) => x !== code) : [...dubLangs, code];
    api.patch(`/projects/${p.id}`, { languages: next }).then(reload).catch(notify);
  };
  return (
    <>
      <p className="muted">
        With the voice server on your GPU pod, voices are made by Qwen3-TTS (English, Mandarin) and Indic Parler-TTS
        (Hindi, Tamil, Telugu, Bengali), with an acting note for every line. Both are Apache 2.0, free for monetized
        videos. Without it, English uses Kokoro on your PC. Changing a voice re-records that speaker's lines next time.
      </p>
      <div className="row gap wrap">
        <b>Dub this series into:</b>
        {Object.entries(opts.languages).filter(([c]) => c !== "en").map(([c, name]) => (
          <label key={c} className="check"><input type="checkbox" checked={dubLangs.includes(c)} onChange={() => toggleLang(c)} /> {name}</label>
        ))}
      </div>
      <div className="tabs">
        {["en", ...dubLangs].map((c) => (
          <button key={c} className={lang === c ? "on" : ""} onClick={() => setLang(c)}>{opts.languages[c]}</button>
        ))}
      </div>
      <table className="table">
        <thead><tr><th>Speaker</th><th>Voice ({opts.languages[lang]})</th><th>Gender</th>{lang === "en" && <th>PC voice (Kokoro) and speed</th>}<th>Try it</th></tr></thead>
        <tbody>
          {p.speakers.map((s) => <SpeakerRow key={s.id + lang} s={s} lang={lang} opts={opts} voices={voices} reload={reload} notify={notify} />)}
        </tbody>
      </table>
    </>
  );
}

function SpeakerRow({ s, lang, opts, voices, reload, notify }: {
  s: Speaker; lang: string; opts: VoiceOptions; voices: string[]; reload: () => void; notify: (e: unknown) => void;
}) {
  const [voice, setVoice] = useState(s.voice);
  const [speed, setSpeed] = useState(s.speed);
  const [url, setUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const current = s.voices?.[lang];
  const engine = opts.engines[lang];
  const pool: Record<string, string> = engine === "qwen" ? opts.qwen : (opts.indic[lang] ?? {});
  const save = (v: string, sp: number) => api.patch(`/speakers/${s.id}`, { voice: v, speed: sp }).catch(notify);
  const setServerVoice = (name: string) =>
    api.patch(`/speakers/${s.id}`, { voices: { ...(s.voices ?? {}), [lang]: { engine, speaker: name } } }).then(reload).catch(notify);
  return (
    <tr>
      <td><b>{s.name}</b></td>
      <td>
        <select value={current?.speaker ?? ""} onChange={(e) => setServerVoice(e.target.value)}>
          {engine === "indic" && <option value="">A described {s.gender ?? "male"} voice</option>}
          {Object.entries(pool).map(([n, g]) => <option key={n} value={n}>{n.replace("_", " ")} ({g})</option>)}
        </select>
      </td>
      <td>
        <select value={s.gender ?? "male"} onChange={(e) => api.patch(`/speakers/${s.id}`, { gender: e.target.value }).then(reload).catch(notify)}>
          <option value="male">male</option><option value="female">female</option>
        </select>
      </td>
      {lang === "en" && (
        <td className="row gap">
          <select value={voice} onChange={(e) => { setVoice(e.target.value); save(e.target.value, speed); }}>
            {voices.map((v) => <option key={v}>{v}</option>)}
          </select>
          <input type="number" step={0.05} min={0.6} max={1.4} value={speed} style={{ width: 70 }}
                 onChange={(e) => setSpeed(+e.target.value)} onBlur={() => save(voice, speed)} />
        </td>
      )}
      <td className="row gap">
        <button disabled={busy} onClick={async () => {
          setBusy(true);
          try { const r = await api.post<{ url: string }>(`/speakers/${s.id}/preview`, { lang }); setUrl(r.url + "?t=" + Date.now()); }
          catch (e) { notify(e); } finally { setBusy(false); }
        }}>{busy ? "…" : "▶ Preview"}</button>
        {url && <audio src={url} controls autoPlay />}
      </td>
    </tr>
  );
}

function ImportPack({ projectId, onDone, notify }: { projectId: number; onDone: (eid: number) => void; notify: (e: unknown) => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async (body: File | string) => {
    setBusy(true);
    try {
      let r: { episode_id: number };
      if (typeof body === "string") {
        const fd = new FormData();
        fd.append("text", body);
        r = await api.post(`/projects/${projectId}/import`, fd);
      } else r = await api.upload(`/projects/${projectId}/import`, body);
      onDone(r.episode_id);
    } catch (e) { notify(e); } finally { setBusy(false); }
  };
  return (
    <details className="card">
      <summary>+ Add an episode from a production pack</summary>
      <p className="muted">Export your production pack doc as Markdown (.md) and upload it, or paste its text below.</p>
      <input type="file" accept=".md,.txt" onChange={(e) => e.target.files?.[0] && send(e.target.files[0])} />
      <textarea rows={6} placeholder="…or paste the production pack here" value={text} onChange={(e) => setText(e.target.value)} />
      <button disabled={busy || !text} onClick={() => send(text)}>{busy ? "Importing…" : "Import"}</button>
    </details>
  );
}

function StyleEditor({ p, reload, notify }: { p: Project; reload: () => void; notify: (e: unknown) => void }) {
  const [style, setStyle] = useState(p.style_suffix);
  const [video, setVideo] = useState(p.video_style);
  const [look, setLook] = useState(p.look ?? "");
  const [saved, setSaved] = useState("");
  const saveStyle = (newLook = look) => {
    setSaved("Saving…");
    api.patch<Project>(`/projects/${p.id}`, { style_suffix: style, video_style: video, look: newLook })
      .then((r) => { setLook(r.look ?? ""); setSaved(`✓ Saved${r.look ? " (" + (looks.find((l) => l.key === r.look)?.name ?? r.look) + ")" : ""}. Now press Generate on each character.`); reload(); })
      .catch((e) => { setSaved("✗ Not saved"); notify(e); });
  };
  const [looks, setLooks] = useState<{ key: string; name: string }[]>([]);
  useEffect(() => { api.get<{ key: string; name: string }[]>("/looks").then(setLooks).catch(() => {}); }, []);
  return (
    <div className="stack">
      <label>Look</label>
      <select value={look} onChange={(e) => { setLook(e.target.value); saveStyle(e.target.value); }}>
        {looks.map((l) => <option key={l.key} value={l.key}>{l.name}</option>)}
      </select>
      <div className="muted">The look replaces the pack's style words and the two boxes below. After changing it, press
        Generate on each character: an approved face is kept and only redrawn in the new look. Then remake the shots with
        "replace old pictures" ticked.</div>
      <label>Picture style (added to the end of every picture prompt)</label>
      <textarea rows={3} value={style} onChange={(e) => setStyle(e.target.value)} />
      <label>Motion style (added to every clip prompt)</label>
      <textarea rows={2} value={video} onChange={(e) => setVideo(e.target.value)} />
      <button onClick={() => saveStyle()}>Save style</button>
      {saved && <div className={saved.startsWith("✗") ? "err" : "muted"}><b>{saved}</b></div>}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Episode page: the shot board
// ---------------------------------------------------------------------------
function EpisodePage({ id, go, notify, jobs }: { id: number; go: (s: string) => void; notify: (e: unknown) => void; jobs: JobsCtx }) {
  const [ep, setEp] = useState<Episode | null>(null);
  const [project, setProject] = useState<Project | null>(null);
  const [tab, setTab] = useState<"shots" | "renders" | "languages" | "sound" | "director">("shots");
  const [from, setFrom] = useState(1);
  const [to, setTo] = useState(8);
  const [animate, setAnimate] = useState(true);
  const [redoImages, setRedoImages] = useState(false);
  type Est = { hours: number; cost: number; pictures: number; clips: number; train_faces: string[]; minutes: Record<string, number> };
  const [est, setEst] = useState<Est | null>(null);
  const [estAll, setEstAll] = useState<Est | null>(null);
  useEffect(() => {
    if (!ep) return;
    const q = `animate=${animate}&redo_images=${redoImages}`;
    api.get<Est>(`/episodes/${ep.id}/estimate?shot_from=${from}&shot_to=${to}&${q}`).then(setEst).catch(() => setEst(null));
    api.get<Est>(`/episodes/${ep.id}/estimate?${q}`).then(setEstAll).catch(() => setEstAll(null));
  }, [ep?.id, from, to, animate, redoImages, ep?.shots.length]);
  const estText = (e: Est | null) => e ? `≈ ${e.hours} h on the GPU, about $${e.cost}` +
    (e.train_faces.length ? ` (includes training ${e.train_faces.join(", ")} once)` : "") : "";
  const [scene, setScene] = useState<number | "all">("all");
  const [cfg, setCfg] = useState<AppConfig | null>(null);
  useEffect(() => { api.get<AppConfig>("/config").then(setCfg).catch(() => {}); }, []);
  const zoomClips = cfg?.clip_mode === "zoom";

  const load = useCallback(() => api.get<Episode>(`/episodes/${id}`).then(setEp).catch(notify), [id, notify]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (ep) api.get<Project>(`/projects/${ep.project_id}`).then(setProject).catch(() => {}); }, [ep?.project_id]);
  // Reload when one of this episode's jobs finishes.
  const finished = jobs.jobs.filter((j) => j.episode_id === id && (j.status === "done" || j.status === "failed")).length;
  useEffect(() => { load(); }, [finished, load]);

  const jobFor = useMemo(() => {
    const m = new Map<number, Job>();
    for (const j of jobs.jobs) if (j.shot_id && !m.has(j.shot_id)) m.set(j.shot_id, j);
    return m;
  }, [jobs.jobs]);

  if (!ep) return <div className="page">Loading…</div>;
  const linesBy = new Map<number, Line[]>();
  ep.lines.forEach((l) => linesBy.set(l.shot_number, [...(linesBy.get(l.shot_number) || []), l]));
  const scenes = Array.from(new Map(ep.shots.map((s) => [s.scene_number, s.scene_title])).entries());
  const visible = ep.shots.filter((s) => scene === "all" || s.scene_number === scene);
  const done = ep.shots.filter((s) => s.selected_images.length || s.reuse_of).length;
  const clips = ep.shots.filter((s) => s.animate && s.video_asset_id).length;
  const voiced = ep.lines.filter((l) => l.kind === "voice" && l.audio_url).length;
  const range = { shot_from: from, shot_to: to };
  const act = (path: string, body?: unknown) => api.post(path, body).then(() => { jobs.refresh(); }).catch(notify);

  return (
    <div className="page wide">
      <div className="row between wrap">
        <div>
          <a className="muted" href={`#/project/${ep.project_id}`}>← {project?.name ?? "Series"}</a>
          <h1>Episode {ep.number}: {ep.title}</h1>
          <p className="muted">
            Pictures {done}/{ep.shots.length}{ep.shots.some((s) => s.placeholder) ? ` (${ep.shots.filter((s) => s.placeholder).length} are test pictures)` : ""} · {zoomClips ? "Motion shots use the zoom/pan effect" : `Clips ${clips}/${ep.shots.filter((s) => s.animate).length}`} ·
            Voice lines {voiced}/{ep.lines.filter((l) => l.kind === "voice").length}
          </p>
        </div>
        <div className="tabs">
          <button className={tab === "shots" ? "on" : ""} onClick={() => setTab("shots")}>Shots</button>
          <button className={tab === "languages" ? "on" : ""} onClick={() => setTab("languages")}>Voices & languages</button>
          <button className={tab === "director" ? "on" : ""} onClick={() => setTab("director")}>🎬 Director{ep.directed ? "" : " (new)"}</button>
          <button className={tab === "sound" ? "on" : ""} onClick={() => setTab("sound")}>Music & sound</button>
          <button className={tab === "renders" ? "on" : ""} onClick={() => setTab("renders")}>Videos & Shorts ({ep.renders.length})</button>
        </div>
      </div>

      <div className="card toolbar">
        <b>Make shots</b>
        <input type="number" min={1} value={from} onChange={(e) => setFrom(+e.target.value)} />
        <span>to</span>
        <input type="number" min={1} value={to} onChange={(e) => setTo(+e.target.value)} />
        {zoomClips ? <span className="muted">motion shots: zoom/pan effect</span> :
          <label className="check"><input type="checkbox" checked={animate} onChange={(e) => setAnimate(e.target.checked)} /> AI clips for every shot (not only motion shots)</label>}
        <label className="check"><input type="checkbox" checked={redoImages} onChange={(e) => setRedoImages(e.target.checked)} /> replace old pictures</label>
        <button className="primary" onClick={() => act(`/episodes/${ep.id}/produce`, { ...range, animate, redo_images: redoImages })}>▶ Make everything</button>
        <button className="primary" title="All shots: pictures, clips, voices, video, then the dubbed languages. Bad pictures and clips are remade by themselves."
          onClick={() => act(`/episodes/${ep.id}/produce`, { animate, redo_images: redoImages })}>▶▶ Make the whole episode</button>
        {est && <span className="muted" title={`Pictures ${est.minutes.pictures} min · clips ${est.minutes.clips} min · faces ${est.minutes.faces} min · voices ${est.minutes.voices} min (rough estimate; real times show in Jobs)`}>
          Shots {from}–{to}: {estText(est)} · whole episode: {estText(estAll)}</span>}
        <span className="muted">or step by step:</span>
        <button onClick={() => act(`/episodes/${ep.id}/voices`, range)}>Voices</button>
        <button onClick={() => act(`/episodes/${ep.id}/render`, range)}>Edit video</button>
        <label className="ghost-btn">
          🎵 {ep.music_url ? "Change music" : "Add music"}
          <input type="file" accept="audio/*" hidden onChange={(e) => e.target.files?.[0] &&
            api.upload(`/episodes/${ep.id}/music`, e.target.files[0]).then(load).catch(notify)} />
        </label>
      </div>

      {tab === "shots" ? (
        <>
          <div className="row gap wrap scene-filter">
            <button className={scene === "all" ? "on" : ""} onClick={() => setScene("all")}>All scenes</button>
            {scenes.map(([n, t]) => (
              <button key={n} className={scene === n ? "on" : ""} onClick={() => setScene(n)}>Scene {n}: {t}</button>
            ))}
          </div>
          <div className="shots">
            {visible.map((s) => (
              <ShotCard key={s.id} shot={s} lines={linesBy.get(s.number) || []} job={jobFor.get(s.id)}
                        characters={project?.characters || []} locations={project?.locations || []} reload={load} notify={notify} refreshJobs={jobs.refresh}
                        zoomClips={zoomClips} />
            ))}
          </div>
        </>
      ) : tab === "languages" ? (
        <LanguagesTab ep={ep} project={project} from={from} to={to} notify={notify} jobs={jobs} />
      ) : tab === "sound" ? (
        <SoundTab epId={ep.id} notify={notify} jobs={jobs} />
      ) : tab === "director" ? (
        <DirectorTab epId={ep.id} notify={notify} reload={load} />
      ) : (
        <RendersTab ep={ep} notify={notify} refreshJobs={jobs.refresh} reload={load}
                    renderJobs={jobs.jobs.filter((j) => j.episode_id === ep.id && j.type.startsWith("render"))} />
      )}
    </div>
  );
}

function ShotCard({ shot, lines, job, characters, locations, reload, notify, refreshJobs, zoomClips }: {
  shot: Shot; lines: Line[]; job?: Job; characters: Character[]; locations: Location[];
  reload: () => void; notify: (e: unknown) => void; refreshJobs: () => void; zoomClips: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(shot);
  const [assets, setAssets] = useState<Asset[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);
  useEffect(() => setForm(shot), [shot]);
  useEffect(() => { if (open) api.get<Asset[]>(`/shots/${shot.id}/assets`).then(setAssets).catch(notify); }, [open, shot]);
  const busy = job && (job.status === "queued" || job.status === "running");

  const toggleImage = (aid: number) => {
    let sel = shot.selected_images.includes(aid) ? shot.selected_images.filter((x) => x !== aid) : [...shot.selected_images, aid];
    if (sel.length > 2) sel = sel.slice(-2);
    api.patch(`/shots/${shot.id}`, { selected_images: sel }).then(reload).catch(notify);
  };
  const save = () => api.patch(`/shots/${shot.id}`, {
    prompt: form.prompt, refs: form.refs, animate: form.animate, motion_prompt: form.motion_prompt,
    memory: form.memory, overlay_text: form.overlay_text,
    action: form.action_set ?? null, end_prompt: form.end_prompt ?? "", location: form.location ?? "",
    camera: form.camera ?? "", transition: form.transition ?? "cut",
  }).then(reload).catch(notify);
  const run = (path: string) => api.post(path).then(refreshJobs).catch(notify);

  return (
    <div className={`card shot ${shot.memory ? "memory" : ""}`}>
      <div className="shot-media">
        {shot.video_url ? <video src={shot.video_url} muted loop playsInline controls preload="metadata" /> :
          shot.selected_urls[0] ? <img src={shot.selected_urls[0]!} /> :
            <div className="empty">{shot.reuse_of ? `Reuses shot ${shot.reuse_of}` : "No picture yet"}</div>}
        {shot.selected_urls[1] && <img className="second" src={shot.selected_urls[1]!} />}
      </div>
      <div className="shot-body">
        <div className="row between">
          <b>Shot {shot.number}</b>
          <span>
            {shot.refs.map((r) => <span key={r} className="chip">{r}</span>)}
            {shot.animate && <span className="chip motion">motion</span>}
            {shot.memory && <span className="chip mem">flashback</span>}
            {shot.action && <span className="chip fight">fight</span>}
            {shot.placeholder && <span className="chip test" title="Made in Test mode. In GPU mode, Make everything or New pictures replaces it.">test picture</span>}
          </span>
        </div>
        {lines.map((l) => (
          <div key={l.id} className="line">
            {l.kind === "voice" ? <b>{l.speaker}: </b> : <i>{l.kind}: </i>}{l.text}
            {l.audio_url && <audio src={l.audio_url} controls preload="none" />}
          </div>
        ))}
        {shot.overlay_text && <div className="muted">On screen: “{shot.overlay_text}”</div>}
        {job && (
          <div className={`job-status ${job.status}`}>
            {job.status === "failed" ? `⚠ ${job.error}` : job.status === "done" ? `✓ ${job.type.replace("_", " ")} done` : `${job.type.replace("_", " ")}: ${job.message || job.status}`}
            {busy && <progress value={job.progress} max={1} />}
          </div>
        )}
        <div className="row gap wrap">
          {!shot.reuse_of && <button disabled={!!busy} onClick={() => run(`/shots/${shot.id}/images`)}>🖼 {shot.selected_images.length ? "New pictures" : "Make pictures"}</button>}
          {shot.animate && !zoomClips && <button disabled={!!busy} onClick={() => run(`/shots/${shot.id}/clip`)}>🎞 {shot.video_url ? "Re-animate" : "Animate"}</button>}
          {shot.talking && !zoomClips && <button disabled={!!busy} title={`${shot.talking} speaks on screen here: make the clip again so the mouth moves with the voice (needs the voice first; about 3 to 5 minutes of GPU)`}
            onClick={() => run(`/shots/${shot.id}/lipsync`)}>👄 Lip sync</button>}
          <button className="ghost" onClick={() => fileRef.current?.click()}>Upload</button>
          <button className="ghost" onClick={() => setOpen(!open)}>{open ? "Close" : "Edit"}</button>
          <input ref={fileRef} type="file" accept="image/*,video/mp4" hidden onChange={(e) => e.target.files?.[0] &&
            api.upload(`/shots/${shot.id}/upload`, e.target.files[0]).then(reload).catch(notify)} />
        </div>
        {open && (
          <div className="stack">
            {assets.filter((a) => a.kind === "image").length > 0 && (
              <>
                <label>Pictures for this shot (click to choose up to 2, shown A then B)</label>
                <div className="variants">
                  {assets.filter((a) => a.kind === "image").map((a) => (
                    <img key={a.id} src={a.url} className={shot.selected_images.includes(a.id) ? "picked" : ""}
                         onClick={() => toggleImage(a.id)} title={`${a.meta.pose ? a.meta.pose + " pose · " : ""}seed ${a.meta.seed ?? ""}`} />
                  ))}
                </div>
                {assets.some((a) => a.kind === "video") && (<>
                  <label>Clips for this shot (click "Use" on the best try)</label>
                  <div className="variants">
                    {assets.filter((a) => a.kind === "video").map((a) => (
                      <div key={a.id} className={shot.video_asset_id === a.id ? "picked" : ""}>
                        <video src={a.url} muted loop playsInline controls preload="metadata" />
                        <button disabled={shot.video_asset_id === a.id}
                          onClick={() => api.patch(`/shots/${shot.id}`, { video_asset_id: a.id }).then(reload).catch(notify)}>
                          {shot.video_asset_id === a.id ? "In use" : "Use"}</button>
                      </div>
                    ))}
                  </div>
                </>)}
              </>
            )}
            <label>Picture prompt</label>
            <textarea rows={6} value={form.prompt} onChange={(e) => setForm({ ...form, prompt: e.target.value })} />
            <label>Characters in this shot (their master pictures are used)</label>
            <div className="row gap wrap">
              {characters.map((c) => {
                const on = form.refs.some((r) => r.toLowerCase() === c.key.toLowerCase() || c.aliases.map((a) => a.toLowerCase()).includes(r.toLowerCase()));
                return (
                  <label key={c.id} className="check">
                    <input type="checkbox" checked={on} onChange={() => setForm({
                      ...form,
                      refs: on ? form.refs.filter((r) => r.toLowerCase() !== c.key.toLowerCase() && !c.aliases.map((a) => a.toLowerCase()).includes(r.toLowerCase())) : [...form.refs, c.key],
                    })} /> {c.key}
                  </label>
                );
              })}
            </div>
            <label className="check"><input type="checkbox" checked={form.animate} onChange={(e) => setForm({ ...form, animate: e.target.checked })} /> Animate this shot</label>
            {form.animate && (<><label>Motion prompt</label>
              <textarea rows={2} value={form.motion_prompt} onChange={(e) => setForm({ ...form, motion_prompt: e.target.value })} /></>)}
            <label>Camera move for the AI clip</label>
            <select value={form.camera ?? ""} onChange={(e) => setForm({ ...form, camera: e.target.value })}>
              <option value="">Automatic ({(shot.camera_auto || "").replace("_", " ")})</option>
              {CAMERA_CHOICES.map(([k, t]) => <option key={k} value={k}>{t}</option>)}
            </select>
            <label>How this shot starts</label>
            <select value={form.transition ?? "cut"} onChange={(e) => setForm({ ...form, transition: e.target.value })}>
              <option value="cut">Straight cut</option>
              <option value="fade">Short fade through black (new scene)</option>
            </select>
            <label>Place (its fixed look and empty picture are used for this shot's background)</label>
            <select value={form.location ?? ""} onChange={(e) => setForm({ ...form, location: e.target.value })}>
              <option value="">No fixed place</option>
              {locations.map((l) => <option key={l.key} value={l.key}>{l.name}</option>)}
            </select>
            <label>Fight / action shot</label>
            <select value={form.action_set === true ? "yes" : form.action_set === false ? "no" : "auto"}
              onChange={(e) => setForm({ ...form, action_set: e.target.value === "auto" ? null : e.target.value === "yes" })}>
              <option value="auto">Auto (from words like punch, kick, sword){shot.action ? ": yes" : ": no"}</option>
              <option value="yes">Yes: action prompts, fast cuts, punchy camera</option>
              <option value="no">No</option>
            </select>
            <label>End pose (optional, fights): how the move ends. Picture A = start, picture B = end, and the AI clip moves from A to B (needs the Wan 2.2 14B clip model).</label>
            <textarea rows={2} value={form.end_prompt ?? ""} placeholder="e.g. Yuto's fist lands on the man's jaw, his head snaps sideways, sweat flies, same alley, same lighting"
              onChange={(e) => setForm({ ...form, end_prompt: e.target.value })} />
            <label className="check"><input type="checkbox" checked={form.memory} onChange={(e) => setForm({ ...form, memory: e.target.checked })} /> Flashback filter</label>
            <label>Text on screen</label>
            <input value={form.overlay_text} onChange={(e) => setForm({ ...form, overlay_text: e.target.value })} />
            <button className="primary" onClick={save}>Save shot</button>
          </div>
        )}
      </div>
    </div>
  );
}

const FRAMING_CHOICES: [string, string][] = [
  ["wide", "Wide (shows the place)"], ["medium", "Medium (waist up)"], ["close-up", "Close-up (face)"],
  ["extreme close-up", "Extreme close-up (eyes, hands)"], ["over-the-shoulder", "Over the shoulder"],
];

function DirectorTab({ epId, notify, reload }: { epId: number; notify: (e: unknown) => void; reload: () => void }) {
  const [plan, setPlan] = useState<DirectorPlan | null>(null);
  const [rows, setRows] = useState<DirectorShot[]>([]);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState("");
  const load = useCallback(() => api.get<DirectorPlan>(`/episodes/${epId}/director`).then((p) => { setPlan(p); setRows(p.shots); })
    .catch(notify), [epId, notify]);
  useEffect(() => { load(); }, [load]);
  const change = (i: number, patch: Partial<DirectorShot>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const apply = () => {
    setSaving(true);
    api.post<DirectorPlan & { changed: number }>(`/episodes/${epId}/director`, {
      shots: rows.map(({ shot_id, framing, camera, hold, transition }) => ({ shot_id, framing, camera, hold, transition })),
    }).then((r) => { setPlan(r); setRows(r.shots); reload(); setSaved(`Saved: ${r.changed} shots changed.`); })
      .catch(notify).finally(() => setSaving(false));
  };
  if (!plan) return <p>Loading…</p>;
  return (
    <div className="stack">
      <p className="muted">
        <b>What this does:</b> like a film director, it decides for every shot how close the camera is (wide, medium,
        close-up), how the camera moves, how long a silent shot stays on screen, and whether the shot starts with a
        straight cut or a short fade (used when the scene changes). It follows simple film rules: a new scene opens
        wide so viewers know where they are, someone talking gets a close-up, fights are medium shots with a handheld
        camera, and it never repeats the same framing or camera move three times in a row. Each row says why.
        <b> Button:</b> change anything you like, then “Use these choices”. The one-click episode button uses the
        suggestions by itself the first time. <b>Cost:</b> free and instant (no GPU). Pictures already made keep
        their old framing until you make them again.
      </p>
      <div className="row gap wrap">
        <button className="primary" disabled={saving} onClick={apply}>{saving ? "Saving…" : "✔ Use these choices"}</button>
        <button onClick={load}>Reset to the director's suggestions</button>
        {saved ? <span className="ok">{saved}</span> : plan.directed && <span className="muted">Already used once for this episode.</span>}
      </div>
      <table className="director">
        <thead><tr><th>Shot</th><th>Framing</th><th>Camera move</th><th>Silent shot stays (s)</th><th>Starts with</th><th>Why</th></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.shot_id} className={i > 0 && rows[i - 1].scene !== r.scene ? "new-scene" : ""}>
              <td>{r.number}<span className="muted"> · sc {r.scene}</span></td>
              <td><select value={r.framing} onChange={(e) => change(i, { framing: e.target.value })}>
                {FRAMING_CHOICES.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></td>
              <td><select value={r.camera} onChange={(e) => change(i, { camera: e.target.value })}>
                {CAMERA_CHOICES.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></td>
              <td><input type="number" min={0} max={15} step={0.5} style={{ width: 70 }} value={r.hold}
                title="Only for shots with no voice line (shots with a voice last as long as the line). 0 = automatic."
                onChange={(e) => change(i, { hold: +e.target.value })} /></td>
              <td><select value={r.transition} onChange={(e) => change(i, { transition: e.target.value })}>
                <option value="cut">Cut</option><option value="fade">Fade</option></select></td>
              <td className="muted small">{r.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SoundTab({ epId, notify, jobs }: { epId: number; notify: (e: unknown) => void; jobs: JobsCtx }) {
  const [plan, setPlan] = useState<SoundPlan | null>(null);
  const [moods, setMoods] = useState<Record<number, string>>({});
  const load = useCallback(() => api.get<SoundPlan>(`/episodes/${epId}/sound`).then((p) => {
    setPlan(p); setMoods(Object.fromEntries(p.scenes.map((s) => [s.scene, s.mood])));
  }).catch(notify), [epId, notify]);
  const done = jobs.jobs.filter((j) => ["sound", "scene_music"].includes(j.type) && j.status === "done").length;
  useEffect(() => { load(); }, [load, done]);
  const busy = jobs.jobs.some((j) => j.episode_id === epId && ["sound", "scene_music"].includes(j.type) && (j.status === "queued" || j.status === "running"));
  if (!plan) return <p>Loading…</p>;
  return (
    <div className="stack">
      <p className="muted">
        <b>What this does:</b> every scene gets its own background music (made with ACE-Step, free, MIT licence),
        every place gets its quiet room sound (train rumble, birds, rain…), and the “SFX” lines of your script
        become real sound effects (Stable Audio Open, free while your channel earns under 1 million dollars a year).
        The music gets quieter by itself when someone speaks. <b>Button:</b> “Make all music & sound” (the
        one-click episode does it by itself). <b>Cost:</b> about 10 to 20 minutes of GPU for a whole episode
        (roughly 15 to 25 cents); the first time, the pod also downloads the two models once (about 14 GB, free).
      </p>
      <div className="row gap wrap">
        <button className="primary" disabled={busy} onClick={() => api.post(`/episodes/${epId}/sound`).then(jobs.refresh).catch(notify)}>
          {busy ? "Making…" : "Make all music & sound"}</button>
        <button disabled={busy} onClick={() => api.post(`/episodes/${epId}/sound?redo=true`).then(jobs.refresh).catch(notify)}>Make everything again</button>
      </div>
      <h3>Scene music</h3>
      {plan.scenes.map((s) => (
        <div key={s.scene} className="card">
          <b>Scene {s.scene}: {s.title}</b> <span className="muted">(about {s.seconds} s)</span>
          <label>Mood (change the words, press Save, then Make, to get different music)</label>
          <div className="row gap wrap">
            <input style={{ minWidth: 420 }} value={moods[s.scene] ?? ""} onChange={(e) => setMoods({ ...moods, [s.scene]: e.target.value })} />
            <button onClick={() => api.patch<SoundPlan>(`/episodes/${epId}/music`, { scene: s.scene, mood: moods[s.scene] })
              .then(setPlan).catch(notify)}>Save</button>
            <button disabled={busy} onClick={() => api.post(`/episodes/${epId}/scenes/${s.scene}/music`).then(jobs.refresh).catch(notify)}>
              {s.url ? "Make again" : "Make"}</button>
          </div>
          {s.url && <audio controls src={s.url} preload="none" />}
        </div>
      ))}
      <h3>Sound effects from the script</h3>
      {plan.sfx.length === 0 && <p className="muted">This episode has no “SFX:” lines.</p>}
      {plan.sfx.map((x) => (
        <div key={x.id} className="row gap wrap"><span>Shot {x.shot}: {x.text}</span>
          {x.url ? <audio controls src={x.url} preload="none" /> : <span className="muted">not made yet</span>}</div>
      ))}
      <p className="muted">Room sound for each place is under Series → Locations.</p>
    </div>
  );
}

function LanguagesTab({ ep, project, from, to, notify, jobs }: {
  ep: Episode; project: Project | null; from: number; to: number; notify: (e: unknown) => void; jobs: JobsCtx;
}) {
  const [opts, setOpts] = useState<VoiceOptions | null>(null);
  const [lang, setLang] = useState("en");
  const [rows, setRows] = useState<DubRow[]>([]);
  useEffect(() => { api.get<VoiceOptions>("/voice-options").then(setOpts).catch(notify); }, [notify]);
  const load = useCallback(() => api.get<DubRow[]>(`/episodes/${ep.id}/dubs?lang=${lang}`).then(setRows).catch(notify), [ep.id, lang, notify]);
  const doneJobs = jobs.jobs.filter((j) => j.episode_id === ep.id && j.status === "done" &&
    ["translate", "voices"].includes(j.type)).length;
  useEffect(() => { load(); }, [load, doneJobs]);
  const langs = ["en", ...(project?.languages ?? [])];
  const range = { shot_from: from, shot_to: to, lang };
  const run = (path: string, body: unknown) => api.post(path, body).then(jobs.refresh).catch(notify);
  const busy = jobs.jobs.some((j) => j.episode_id === ep.id && ["translate", "voices", "dub", "dub_track"].includes(j.type) &&
    (j.status === "queued" || j.status === "running"));
  if (!opts) return <p>Loading…</p>;
  const shown = rows.filter((r) => r.shot_number >= from && r.shot_number <= to);
  return (
    <div className="stack">
      {langs.length === 1 && <p className="muted">Pick dub languages on the series page (Voices and languages).</p>}
      <div className="tabs">
        {langs.map((c) => <button key={c} className={lang === c ? "on" : ""} onClick={() => setLang(c)}>{opts.languages[c]}</button>)}
      </div>
      <div className="card row gap wrap">
        <b>Shots {from} to {to}</b>
        {lang === "en" ? (<>
          <button disabled={busy} onClick={() => run(`/episodes/${ep.id}/translate`, { ...range, redo: true })}>✍ Write acting notes</button>
          <button disabled={busy} onClick={() => run(`/episodes/${ep.id}/voices`, { ...range, redo: true })}>🎙 Record English voices again</button>
        </>) : (<>
          <button className="primary" disabled={busy} onClick={() => run(`/episodes/${ep.id}/dub`, { shot_from: from, shot_to: to, langs: [lang] })}>
            ▶ Make the {opts.languages[lang]} version</button>
          <button disabled={busy} onClick={() => run(`/episodes/${ep.id}/translate`, { ...range, redo: true })}>Translate again</button>
          <button disabled={busy} onClick={() => run(`/episodes/${ep.id}/voices`, { ...range, redo: true })}>Record again</button>
          <button disabled={busy} onClick={() => run(`/episodes/${ep.id}/render`, range)}>Edit video only</button>
        </>)}
        {busy && <span className="muted">⏳ working… (see Jobs)</span>}
      </div>
      <p className="muted">
        {lang === "en" ? "Acting notes tell the voice how to say each line." :
          "The translation is a first draft from Qwen3. If you can, ask a native speaker to check it; your edits are kept. " +
          "The result: a video with its own subtitles, plus an audio file for YouTube Studio → Languages → Add dub."}
      </p>
      <table className="table dubs">
        <thead><tr><th>Shot</th><th>Who</th>{lang !== "en" && <th>English</th>}<th>{opts.languages[lang]}</th><th>Acting note</th><th>Voice</th></tr></thead>
        <tbody>{shown.map((r) => <DubRowView key={r.line_id + lang + r.text + r.emotion} r={r} lang={lang} reload={load} notify={notify} />)}</tbody>
      </table>
    </div>
  );
}

function DubRowView({ r, lang, reload, notify }: { r: DubRow; lang: string; reload: () => void; notify: (e: unknown) => void }) {
  const [text, setText] = useState(r.text);
  const [emotion, setEmotion] = useState(r.emotion);
  const save = () => {
    const body: Record<string, string> = {};
    if (text !== r.text) body.text = text;
    if (emotion !== r.emotion) body.emotion = emotion;
    if (Object.keys(body).length) api.patch(`/lines/${r.line_id}/dub/${lang}`, body).then(reload).catch(notify);
  };
  return (
    <tr>
      <td>{r.shot_number}</td>
      <td>{r.speaker}</td>
      {lang !== "en" && <td className="muted">{r.source}</td>}
      <td><textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} onBlur={save} />{r.edited && <span className="chip">edited</span>}</td>
      <td><input value={emotion} placeholder="e.g. tired, quiet" onChange={(e) => setEmotion(e.target.value)} onBlur={save} /></td>
      <td>{r.audio_url ? <audio src={r.audio_url} controls preload="none" /> : <span className="muted">not recorded</span>}</td>
    </tr>
  );
}

const LANG_NAMES: Record<string, string> = { en: "English", zh: "Mandarin", hi: "Hindi", ta: "Tamil", te: "Telugu", bn: "Bengali" };

function RendersTab({ ep, notify, refreshJobs, reload, renderJobs }: {
  ep: Episode; notify: (e: unknown) => void; refreshJobs: () => void; reload: () => void; renderJobs: Job[];
}) {
  const active = renderJobs.filter((j) => j.status === "queued" || j.status === "running");
  const lastFailed = renderJobs.find((j) => j.status === "failed");
  return (
    <div className="stack">
      <h2>Finished videos</h2>
      {active.map((j) => (
        <div key={j.id} className="card">
          <b>⏳ {j.status === "queued" ? "Waiting for pictures and voices before editing…" : `Editing the video: ${j.message || "starting"}`}</b>
          <progress value={j.progress} max={1} />
        </div>
      ))}
      {lastFailed && !active.length && (
        <div className="job-status failed">⚠ The last edit failed: {lastFailed.error}</div>
      )}
      {ep.renders.length === 0 && !active.length && <p className="muted">Nothing yet. Use “Make everything” above.</p>}
      <div className="renders">
        {ep.renders.map((r) => (
          <div key={r.id} className="card render">
            {r.meta.format === "audio" ? <audio src={r.url} controls preload="none" /> :
              <video src={r.url} controls preload="metadata" className={r.meta.format === "9:16" ? "portrait" : ""} />}
            <div>
              <b>{r.meta.format === "9:16" ? `Short: ${r.meta.title ?? ""}` : r.meta.format === "audio"
                ? `YouTube dub track (${LANG_NAMES[r.meta.lang] ?? r.meta.lang}), shots ${r.meta.shots?.[0]}–${r.meta.shots?.[1]}`
                : `Episode, shots ${r.meta.shots?.[0]}–${r.meta.shots?.[1]}`}</b>
              {r.meta.lang && r.meta.lang !== "en" && <span className="chip">{LANG_NAMES[r.meta.lang] ?? r.meta.lang}</span>}
              <div className="muted">{r.meta.duration}s · {new Date(r.created_at).toLocaleString()}</div>
              <div className="row gap">
                <a href={r.url} download>{r.meta.format === "audio" ? "⬇ Audio track (.m4a)" : "⬇ Video"}</a>
                {r.meta.srt && <a href={`/files/${r.meta.srt}`} download>⬇ Subtitles (.srt)</a>}
              </div>
              {r.meta.format !== "9:16" && r.meta.chapters?.length > 0 && (
                <details><summary>YouTube chapters</summary><pre>{r.meta.chapters.join("\n")}</pre></details>
              )}
            </div>
          </div>
        ))}
      </div>
      <h2>Shorts (9:16)</h2>
      {ep.shorts.map((s) => <ShortRow key={s.id} s={s} notify={notify} refreshJobs={refreshJobs} />)}
      <button onClick={() => api.post(`/episodes/${ep.id}/shorts`, { title: "New Short", shot_numbers: [] }).then(reload).catch(notify)}>+ New Short</button>
    </div>
  );
}

function ShortRow({ s, notify, refreshJobs }: { s: Short; notify: (e: unknown) => void; refreshJobs: () => void }) {
  const [title, setTitle] = useState(s.title);
  const [shots, setShots] = useState(s.shot_numbers.join(", "));
  const [end, setEnd] = useState(s.end_text);
  const nums = shots.split(/[ ,]+/).filter(Boolean).map(Number).filter((n) => !isNaN(n));
  return (
    <div className="card row gap wrap">
      <input value={title} onChange={(e) => setTitle(e.target.value)} style={{ minWidth: 200 }} />
      <label>Shots <input value={shots} onChange={(e) => setShots(e.target.value)} style={{ width: 200 }} /></label>
      <label>End text <input value={end} onChange={(e) => setEnd(e.target.value)} style={{ minWidth: 260 }} /></label>
      <button onClick={async () => {
        try {
          await api.patch(`/shorts/${s.id}`, { title, shot_numbers: nums, end_text: end });
          await api.post(`/shorts/${s.id}/render`);
          refreshJobs();
        } catch (e) { notify(e); }
      }}>▶ Make Short</button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------------
function SettingsPage({ notify }: { notify: (e: unknown) => void }) {
  const [info, setInfo] = useState<SystemInfo | null>(null);
  const [backend, setBackend] = useState("mock");
  const [urls, setUrls] = useState("");
  const [videoUrls, setVideoUrls] = useState("");
  const [clipMode, setClipMode] = useState<"ai" | "zoom">("ai");
  const [lowVram, setLowVram] = useState(false);
  const [videoModel, setVideoModel] = useState("5b");
  const [imageModel, setImageModel] = useState("klein4b");
  const [upscale, setUpscale] = useState(true);
  const [clipHd, setClipHd] = useState(true);
  const [autoCheck, setAutoCheck] = useState(true);
  const [autoTrain, setAutoTrain] = useState(true);
  const [takes, setTakes] = useState(1);
  const [faceTakes, setFaceTakes] = useState(3);
  const [autoFix, setAutoFix] = useState(true);
  const [autoSound, setAutoSound] = useState(true);
  const [autoLips, setAutoLips] = useState(true);
  const [autoDirector, setAutoDirector] = useState(true);
  const [extend, setExtend] = useState(true);
  const [smooth, setSmooth] = useState(true);
  const [price, setPrice] = useState(0.74);
  const [password, setPassword] = useState("");
  const [videoPassword, setVideoPassword] = useState("");
  const [voiceUrl, setVoiceUrl] = useState("");
  const [voicePassword, setVoicePassword] = useState("");
  const [checking, setChecking] = useState(false);
  // The form shows your SAVED settings, read first and instantly. Until they are read, the form is hidden
  // and Save is off, so pressing Save can never write the default values over your settings.
  const [loaded, setLoaded] = useState(false);
  const yes = (v: unknown, d = true) => (v === undefined || v === null || v === "" ? d : ["true", "1", "yes", "on", true, 1].includes(v as never));
  const load = useCallback(async () => {
    setChecking(true);
    try {
      const v = await api.get<Record<string, unknown>>("/system/settings");
      setBackend(String(v.gen_backend || "mock")); setUrls(String(v.comfyui_urls ?? "")); setVideoUrls(String(v.comfyui_video_urls ?? ""));
      setClipMode(v.clip_mode === "zoom" ? "zoom" : "ai"); setLowVram(yes(v.low_vram, false)); setVideoModel(String(v.video_model || "5b"));
      setImageModel(String(v.image_model || "klein4b")); setUpscale(yes(v.upscale)); setClipHd(yes(v.clip_hd)); setAutoCheck(yes(v.auto_check)); setAutoTrain(yes(v.auto_train)); setTakes(Number(v.clip_takes) || 1);
      setFaceTakes(Number(v.face_takes) || 3); setAutoFix(yes(v.auto_fix)); setAutoSound(yes(v.auto_sound)); setAutoLips(yes(v.auto_lipsync)); setAutoDirector(yes(v.auto_director)); setExtend(yes(v.extend_clips));
      setSmooth(yes(v.smooth_motion)); setPrice(Number(v.gpu_price_per_hour) || 0.74); setVoiceUrl(String(v.voice_url ?? ""));
      setLoaded(true);
      setInfo(await api.get<SystemInfo>("/system"));  // the slower part: checks the GPU and voice servers
    } catch (e) { notify(e); } finally { setChecking(false); }
  }, [notify]);
  useEffect(() => { load(); }, [load]);
  const save = () => loaded && api.put("/system/settings", {
    gen_backend: backend, comfyui_urls: urls, comfyui_video_urls: videoUrls, clip_mode: clipMode, low_vram: lowVram,
    video_model: videoModel, image_model: imageModel, upscale, clip_hd: clipHd, auto_check: autoCheck, auto_train: autoTrain, clip_takes: takes, face_takes: faceTakes, auto_fix: autoFix, auto_sound: autoSound, auto_lipsync: autoLips, auto_director: autoDirector, extend_clips: extend, smooth_motion: smooth, gpu_price_per_hour: price, voice_url: voiceUrl,
    ...(voicePassword ? { voice_password: voicePassword } : {}),
    // passwords are only sent when you type a new one
    ...(password ? { comfyui_password: password } : {}),
    ...(videoPassword ? { comfyui_video_password: videoPassword } : {}),
  }).then(() => { setPassword(""); setVideoPassword(""); setVoicePassword(""); return load(); }).catch(notify);
  const clearPassword = (key: string) => api.put("/system/settings", { [key]: "" }).then(load).catch(notify);
  const presetRunpod = () => { setBackend("comfyui"); setClipMode("ai"); setVideoModel("14b_smart"); setClipHd(true); setImageModel("qwen"); };
  const preset6gb = () => { setBackend("comfyui"); setLowVram(true); setClipMode("zoom"); setVideoUrls(""); };
  if (!loaded) return <div className="page"><h1>Settings</h1><p className="muted">Loading your saved settings…</p></div>;
  return (
    <div className="page">
      <h1>Settings</h1>
      <div className="card stack">
        <div className="row between wrap">
          <b>Pictures</b>
          <button onClick={preset6gb}>Use the 6 GB GPU preset</button>
        </div>
        <div className="muted">Use real AI pictures only once ComfyUI is installed and running. Until then, keep Test mode.</div>
        <label className="check"><input type="radio" checked={backend === "comfyui"} onChange={() => setBackend("comfyui")} /> GPU with ComfyUI (real AI pictures)</label>
        <label className="check"><input type="radio" checked={backend === "mock"} onChange={() => setBackend("mock")} /> Test mode (placeholder pictures, no GPU needed)</label>
        <label>ComfyUI address (several? separate with commas)</label>
        <input value={urls} onChange={(e) => setUrls(e.target.value)} placeholder="http://host.docker.internal:8188" />
        <label>Password for this address (only for a rented GPU that asks for one; leave empty for ComfyUI on your PC)
          {info?.has_password && <> · <b>saved</b> <a href="#/settings" onClick={(e) => { e.preventDefault(); clearPassword("comfyui_password"); }}>remove</a></>}</label>
        <input type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)}
          placeholder={info?.has_password ? "•••••••• (saved; type to change)" : ""} />
        <label>Picture model</label>
        <select value={imageModel} onChange={(e) => setImageModel(e.target.value)}>
          <option value="qwen">Qwen-Image-Edit 2511: best pictures and faces (runs on the rented GPU, about 1 min each)</option>
          <option value="qwen_fast">Qwen-Image-Edit 2511 fast 4-step (rented GPU, about 15 s each, a bit less detail)</option>
          <option value="klein4b">FLUX.2 klein 4B (runs on your own PC, free, no pod needed for pictures)</option>
        </select>
        <label className="check"><input type="checkbox" checked={upscale} onChange={(e) => setUpscale(e.target.checked)} />
          Sharpen pictures to full HD (1920 × 1080) with Real-ESRGAN</label>
        <label className="check"><input type="checkbox" checked={autoCheck} onChange={(e) => setAutoCheck(e.target.checked)} />
          Automatic quality check: remake black, blurry or frozen results and faces that don't match
          {info?.face_check === false && <span className="muted"> (face check off: face models not installed)</span>}</label>
        <label className="check"><input type="checkbox" checked={autoTrain} onChange={(e) => setAutoTrain(e.target.checked)} />
          Train each approved face once on the pod (1 to 2 hours per character, then kept on this PC and reused)</label>
        <label className="check"><input type="checkbox" checked={lowVram} onChange={(e) => setLowVram(e.target.checked)} />
          Small GPU (6 to 8 GB): keep the text encoder in normal RAM</label>
      </div>
      <div className="card stack">
        <div className="row between wrap">
          <b>Motion shots</b>
          <button onClick={presetRunpod}>Use AI clips on a rented GPU</button>
        </div>
        <label className="check"><input type="radio" checked={clipMode === "zoom"} onChange={() => setClipMode("zoom")} />
          Zoom/pan effect (no GPU, like CapCut keyframes, follows the motion prompt: push-in, pan, pull back…)</label>
        <label className="check"><input type="radio" checked={clipMode === "ai"} onChange={() => setClipMode("ai")} />
          AI clips with Wan 2.2 (needs about 12 GB+ VRAM, or a rented GPU)</label>
        {clipMode === "ai" && (<>
          <label>Clip model</label>
          <select value={videoModel} onChange={(e) => setVideoModel(e.target.value)}>
            <option value="14b_smart">Wan 2.2 14B smart: strong motion everywhere, full quality for fights (recommended)</option>
            <option value="14b">Wan 2.2 14B full quality for every shot (best, about 4 times slower than smart)</option>
            <option value="14b_fast">Wan 2.2 14B fast 4-step for every shot (cheapest, much calmer motion)</option>
            <option value="5b">Wan 2.2 5B (12 GB+ GPU, weaker at fast action)</option>
          </select>
          {videoModel.startsWith("14b") && (
            <label className="check"><input type="checkbox" checked={clipHd} onChange={(e) => setClipHd(e.target.checked)} />
              HD clips (1280 × 720): much sharper, about 2 to 3 times slower. Off = 832 × 480.</label>)}
          <label>Versions of every clip (the quality check keeps the best one; each extra version costs GPU time)</label>
          <select value={takes} onChange={(e) => setTakes(+e.target.value)}>
            <option value={1}>1 (best value; a bad clip is still remade by itself)</option>
            <option value={2}>2 (better picks, about twice the clip cost)</option>
            <option value={3}>3 (best, most expensive)</option>
          </select>
          <label>Versions of each character's face (the best is chosen for you; the others stay under Edit to pick from)</label>
          <select value={faceTakes} onChange={(e) => setFaceTakes(+e.target.value)}>
            <option value={1}>1 (cheapest)</option>
            <option value={2}>2</option>
            <option value={3}>3 (recommended, a face is made once per character)</option>
            <option value={4}>4 (most choice)</option>
          </select>
          <label className="check"><input type="checkbox" checked={autoFix} onChange={(e) => setAutoFix(e.target.checked)} />
            Touch up faces: after a face is made, repair small flaws (hands, glasses, eyes) without redrawing it (Qwen only, one extra picture)</label>
          <label className="check"><input type="checkbox" checked={extend} onChange={(e) => setExtend(e.target.checked)} />
            Longer motion: when a shot plays longer than one clip (about 5 s), a second clip continues the movement from the last frame instead of freezing (one extra clip per long shot)</label>
          <label className="check"><input type="checkbox" checked={autoDirector} onChange={(e) => setAutoDirector(e.target.checked)} />
            Director: the first one-click run of an episode picks framing, camera moves, pacing and fades for every shot (free, instant; review it on the episode's 🎬 Director tab)</label>
          <label className="check"><input type="checkbox" checked={autoLips} onChange={(e) => setAutoLips(e.target.checked)} />
            Lip sync: when a character speaks on screen (not the narrator), the one-click episode makes that shot's clip so the mouth moves with the voice (Wan 2.2 S2V, free; about 3 to 5 minutes of GPU per talking shot)</label>
          <label className="check"><input type="checkbox" checked={autoSound} onChange={(e) => setAutoSound(e.target.checked)} />
            Music & sound: the one-click episode makes scene music, room sound and sound effects (about 15 minutes of GPU per episode)</label>
          <label className="check"><input type="checkbox" checked={smooth} onChange={(e) => setSmooth(e.target.checked)} />
            Smooth motion: add in-between frames to calm clips when editing (free, on this PC's CPU, about 1 min per clip once)</label>
          <label>GPU price per hour, for the cost estimate ($)</label>
          <input type="number" step="0.01" min={0} value={price} onChange={(e) => setPrice(+e.target.value)} />
          <label>GPU address for clips only (for example your RunPod pod). Empty = same as pictures.</label>
          <input value={videoUrls} onChange={(e) => setVideoUrls(e.target.value)} placeholder="https://abc123-8188.proxy.runpod.net" />
          <label>Password for the clip GPU (the COMFYUI_PASSWORD you set on RunPod)
            {info?.has_video_password && <> · <b>saved</b> <a href="#/settings" onClick={(e) => { e.preventDefault(); clearPassword("comfyui_video_password"); }}>remove</a></>}</label>
          <input type="password" autoComplete="off" value={videoPassword} onChange={(e) => setVideoPassword(e.target.value)}
            placeholder={info?.has_video_password ? "•••••••• (saved; type to change)" : ""} />
        </>)}
      </div>
      <div className="card stack">
        <b>Voices and languages</b>
        <div className="muted">The voice server runs on your GPU pod (see the setup guide). It makes emotional voices in English,
          Mandarin, Hindi, Tamil, Telugu and Bengali, and translates the script. Empty = English voices with Kokoro on this PC.</div>
        <label>Voice server address</label>
        <input value={voiceUrl} onChange={(e) => setVoiceUrl(e.target.value)} placeholder="https://abc123-8000.proxy.runpod.net" />
        <label>Voice server password (the pod's COMFYUI_PASSWORD, unless you set VOICE_PASSWORD)
          {info?.has_voice_password && <> · <b>saved</b> <a href="#/settings" onClick={(e) => { e.preventDefault(); clearPassword("voice_password"); }}>remove</a></>}</label>
        <input type="password" autoComplete="off" value={voicePassword} onChange={(e) => setVoicePassword(e.target.value)}
          placeholder={info?.has_voice_password ? "•••••••• (saved; type to change)" : ""} />
        {info?.voice_server && (
          <div className={`server ${info.voice_server.online ? "ok" : "bad"}`}>
            {info.voice_server.online
              ? `online · ${info.voice_server.gpu} · voices: ${(info.voice_server.engines ?? []).join(" + ")}`
              : `offline (${info.voice_server.error})`}
            {info.voice_server.online && typeof info.voice_server.disk_free_gb === "number" && info.voice_server.disk_free_gb < 15 &&
              <div className="bad"><b>⚠ The pod's disk is almost full ({info.voice_server.disk_free_gb} GB free).</b> A full disk crashes
                ComfyUI and the voice server. In RunPod open Storage and make the network volume bigger (160 GB), then restart the pod.</div>}
            {info.voice_server.online && !(info.voice_server.engines ?? []).includes("indic") &&
              <div>⚠ Indian-language voices are not running. Check HF_TOKEN on the pod (see the setup guide).</div>}
          </div>
        )}
      </div>
      <div className="row gap"><button className="primary" disabled={!loaded} onClick={save}>Save and check</button>
        <button onClick={load} disabled={checking}>{checking ? "Checking…" : "Check again"}</button></div>
      {info && (
        <div className="card stack">
          <h3>Status</h3>
          <div>App version: <b>{info.app_version ?? "old (please update)"}</b></div>
          <div>Picture size: <b>{info.image_size}</b> · Pictures: <b>{info.image_workflow}</b>
            {info.clip_mode === "ai" ? <> · Clips: <b>{info.video_workflow}</b></> : <> · Clips: <b>zoom/pan effect</b></>}
            {" "}· Voices: <b>{info.tts_backend}</b> (runs on the CPU)</div>
          {info.gen_backend === "mock" && <div className="muted">Test mode is on: pictures are placeholders.</div>}
          {info.servers.map((s) => (
            <div key={s.url} className={`server ${s.online ? "ok" : "bad"}`}>
              <b>{s.url}</b> <span className="muted">({s.used_for.join(" + ")})</span>:{" "}
              {s.online ? `online · ${s.gpu} · ${s.vram_gb} GB VRAM` : `offline (${s.error ?? "no answer"})`}
              {s.missing_models.length > 0 && (
                <div>⚠ Missing model files. Run <code>download_models.py</code> on that machine:
                  <ul>{s.missing_models.map((m) => <li key={m.file}>{m.folder}/{m.file} ({m.size})</li>)}</ul>
                </div>
              )}
              {s.online && s.missing_models.length === 0 && <div>✓ All model files found</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Jobs drawer
// ---------------------------------------------------------------------------
function JobsDrawer({ ctx, onClose, notify }: { ctx: JobsCtx; onClose: () => void; notify: (e: unknown) => void }) {
  const active = ctx.jobs.filter((j) => j.status === "running" || j.status === "queued").length;
  const stopAll = () => {
    if (!window.confirm(`Stop all ${active} unfinished jobs? Whatever the GPU is making right now is thrown away.`)) return;
    api.post("/jobs/cancel-all").then(ctx.refresh).catch(notify);
  };
  return (
    <aside className="drawer">
      <div className="row between"><h3>Jobs</h3>
        <div className="row">
          {active > 0 && <button className="danger" onClick={stopAll}>⏹ Stop all ({active})</button>}
          <button className="ghost" onClick={onClose}>✕</button>
        </div>
      </div>
      {ctx.jobs.length === 0 && <p className="muted">No jobs yet.</p>}
      {ctx.jobs.map((j) => (
        <div key={j.id} className={`job ${j.status}`}>
          <div className="row between">
            <b>{j.type.replace(/_/g, " ")}</b>
            <span className="muted">{j.queue} · {j.status}</span>
          </div>
          {j.message && <div className="muted">{j.message}</div>}
          {(j.status === "running" || j.status === "queued") && <progress value={j.progress} max={1} />}
          {j.error && <div className="err">{j.error}</div>}
          {(j.status === "running" || j.status === "queued") &&
            <button onClick={() => api.post(`/jobs/${j.id}/cancel`).then(ctx.refresh).catch(notify)}>⏹ Stop</button>}
          {(j.status === "failed" || j.status === "cancelled") &&
            <button onClick={() => api.post(`/jobs/${j.id}/retry`).then(ctx.refresh).catch(notify)}>Retry</button>}
        </div>
      ))}
    </aside>
  );
}
