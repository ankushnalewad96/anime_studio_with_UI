// Small typed wrapper around the backend API.

export type Character = {
  id: number; key: string; name: string; description: string; aliases: string[];
  master_asset_id: number | null; master_url: string | null; master_placeholder?: boolean; approved?: boolean;
  sheet?: Record<string, string>; turnaround_url?: string | null; expressions_url?: string | null; face_model?: string; face_model_file?: string;
  has_approved_face?: boolean; approved_face_url?: string | null; master_toy?: boolean;
};
export type VoiceChoice = { engine: string; speaker: string; gender: string };
export type Speaker = {
  id: number; name: string; voice: string; speed: number; gender?: string;
  voices?: Record<string, VoiceChoice>;
};
export type VoiceOptions = {
  languages: Record<string, string>; engines: Record<string, string>;
  qwen: Record<string, string>; indic: Record<string, Record<string, string>>; kokoro: string[];
};
export type DubRow = {
  line_id: number; shot_number: number; speaker: string; source: string; text: string; emotion: string;
  edited: boolean; audio_url: string | null;
};
export type Project = {
  id: number; name: string; style_suffix: string; video_style: string; look?: string; languages?: string[];
  characters: Character[]; speakers: Speaker[]; locations?: Location[];
  episodes: { id: number; number: number; title: string; shots: number }[];
};
export type Location = { id: number; key: string; name: string; description: string; plate_url: string | null;
  ambience?: string; ambience_url?: string | null };
export type DirectorShot = {
  shot_id: number; number: number; scene: number; framing: string; camera: string; hold: number; transition: string;
  reason: string; now_framing: string; now_camera: string; now_hold: number; now_transition: string;
};
export type DirectorPlan = { directed: boolean; shots: DirectorShot[] };
export type SoundPlan = {
  scenes: { scene: number; title: string; mood: string; seconds: number; url: string | null }[];
  sfx: { id: number; shot: number; text: string; url: string | null }[];
};
export type Shot = {
  id: number; number: number; scene_number: number; scene_title: string; quote: string; prompt: string;
  refs: string[]; animate: boolean; motion_prompt: string; memory: boolean; overlay_text: string;
  reuse_of: number | null; min_duration: number; notes: string;
  selected_images: number[]; selected_urls: (string | null)[]; placeholder?: boolean;
  action?: boolean; action_set?: boolean | null; end_prompt?: string; location?: string; talking?: string; camera?: string; camera_auto?: string; transition?: string;
  video_asset_id: number | null; video_url: string | null;
};
export type Line = {
  id: number; shot_number: number; order: number; speaker: string; kind: string; text: string;
  duration: number; audio_url: string | null; emotion?: string;
};
export type Asset = { id: number; kind: string; url: string; meta: Record<string, any>; created_at: string };
export type Short = { id: number; title: string; shot_numbers: number[]; end_text: string };
export type Episode = {
  id: number; project_id: number; number: number; title: string; music_url: string | null; directed?: boolean;
  shots: Shot[]; lines: Line[]; shorts: Short[]; renders: Asset[];
};
export type Job = {
  id: string; type: string; queue: string; status: "queued" | "running" | "done" | "failed" | "cancelled";
  progress: number; message: string; error: string; params: any; result: any;
  episode_id: number | null; shot_id: number | null; created_at: string;
};
export type AppConfig = { gen_backend: string; clip_mode: "ai" | "zoom"; low_vram: boolean; image_size: string };
export type SystemInfo = {
  app_version?: string;
  gen_backend: string; comfyui_urls: string; comfyui_video_urls: string; clip_mode: "ai" | "zoom";
  low_vram: boolean; image_size: string; image_workflow: string; video_workflow: string;
  tts_backend: string; queue_mode: string; video_model?: string; image_model?: string; upscale?: boolean; clip_hd?: boolean; auto_check?: boolean; face_check?: boolean; auto_train?: boolean; clip_takes?: number; face_takes?: number; auto_fix?: boolean; auto_sound?: boolean; auto_lipsync?: boolean; auto_director?: boolean; extend_clips?: boolean; smooth_motion?: boolean; gpu_price_per_hour?: number; has_password?: boolean;
  voice_url?: string; has_voice_password?: boolean;
  voice_server?: { online: boolean; gpu?: string; engines?: string[]; error?: string; disk_free_gb?: number | null }; has_video_password?: boolean;
  servers: { url: string; online: boolean; gpu?: string; vram_gb?: number; error?: string; used_for: string[];
             missing_models: { file: string; folder: string; size: string }[] }[];
};

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers = { "Content-Type": "application/json" };
  }
  const r = await fetch(`/api${path}`, init);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const j = await r.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j);
    } catch { /* not json */ }
    throw new Error(msg);
  }
  return r.json();
}

export const api = {
  get: <T,>(p: string) => req<T>("GET", p),
  post: <T,>(p: string, b?: unknown) => req<T>("POST", p, b ?? {}),
  patch: <T,>(p: string, b: unknown) => req<T>("PATCH", p, b),
  put: <T,>(p: string, b: unknown) => req<T>("PUT", p, b),
  del: <T,>(p: string) => req<T>("DELETE", p),
  upload: <T,>(p: string, file: File, field = "file") => {
    const fd = new FormData();
    fd.append(field, file);
    return req<T>("POST", p, fd);
  },
};
