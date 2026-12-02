"use client";

import { useState, useCallback, useEffect, useRef } from "react";

const API_BASE = (process.env.NEXT_PUBLIC_API_URL || "").replace(/\/+$/, "");

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

// ── 类型定义 ───────────────────────────────────────────────────

export interface FormState {
  urls: string;
  cookies_path: string;
  use_wrapper: boolean;
  wrapper_url: string;
  output_path: string;
  output_layout: "artist_album" | "artist" | "flat";
  temp_path: string;
  ffmpeg_path: string;
  audio_format: string;
  codec_song: string;
  codec_music_video: string;
  cover_format: string;
  cover_size: number;
  synced_lyrics_format: string;
  synced_lyrics_only: boolean;
  language: string;
  overwrite: boolean;
  save_cover: boolean;
  save_playlist: boolean;
  no_synced_lyrics: boolean;
  template_folder_album: string;
  template_file_single_disc: string;
}

export interface TaskInfo {
  id: string;
  status: string;
  phase?: string;
  parsing?: {
    completed: number;
    total: number | null;
    current_title: string;
  } | null;
  progress: Record<string, unknown>;
  error_count: number;
  message: string;
  logs: string[];
  created_at: string;
  updated_at: string;
  urls: string[];
}

export interface HealthResponse {
  status: string;
  version: string;
}

export interface DependencyCheckItem {
  name: string;
  found: boolean;
  path?: string;
  version?: string;
}

export interface DependencyCheckResponse {
  all_ok: boolean;
  dependencies: DependencyCheckItem[];
}

export interface WrapperStatus {
  reachable: boolean;
  version: string | null;
  compatible: boolean;
  authenticated: boolean;
  auth_state: "unknown" | "logged_out" | "expired" | "awaiting_2fa" | "authenticated";
  playback_ready: boolean;
}

export interface WrapperSetupStatus {
  phase: "idle" | "checking" | "downloading" | "extracting" | "building" | "starting" | "ready" | "error";
  progress: number;
  message: string;
  supported: boolean;
  docker: { installed: boolean; running: boolean };
  apkm: { filename: string | null; matches: number; needs_picker: boolean };
  container: { name: string | null; status: string; compatible: boolean; playback_ready: boolean };
  requires_confirmation: boolean;
  error: string | null;
}

export interface TaskSubmitResponse {
  task_id: string;
  status: string;
  message: string;
}

export interface TaskListResponse {
  tasks: TaskInfo[];
  total: number;
}

export interface ApiInfoResponse {
  api_version: string;
  supported_codecs_song: Array<{ value: string; label: string }>;
  supported_codecs_music_video: Array<{ value: string; label: string }>;
  supported_cover_formats: Array<{ value: string; label: string }>;
  supported_download_modes: Array<{ value: string; label: string }>;
  supported_audio_conversion_formats: string[];
  supported_video_conversion_formats: string[];
}

// ── 默认值 ────────────────────────────────────────────────────

export const DEFAULT_FORM: FormState = {
  urls: "",
  cookies_path: "",
  use_wrapper: true,
  wrapper_url: "http://127.0.0.1:8080",
  output_path: "./Apple Music",
  output_layout: "artist_album",
  temp_path: "./temp",
  ffmpeg_path: "ffmpeg",
  audio_format: "",
  codec_song: "aac-web",
  codec_music_video: "h264",
  cover_format: "jpg",
  cover_size: 1200,
  synced_lyrics_format: "lrc",
  synced_lyrics_only: false,
  language: "en-US",
  overwrite: false,
  save_cover: false,
  save_playlist: false,
  no_synced_lyrics: false,
  template_folder_album: "{album_artist}/{album}",
  template_file_single_disc: "{track:02d} {title}",
};

// ── 状态映射 ──────────────────────────────────────────────────

const STATUS_LABELS: Record<string, string> = {
  pending: "pending",
  running: "running",
  completed: "completed",
  failed: "failed",
  cancelled: "cancelled",
};

const STATUS_COLORS: Record<string, string> = {
  completed: "bg-[var(--success-soft)] text-[var(--success)]",
  running: "bg-[var(--accent-soft)] text-[var(--accent)]",
  failed: "bg-[var(--danger-soft)] text-[var(--danger)]",
};

export function statusLabel(s: string): string {
  return STATUS_LABELS[s] || s;
}

export function statusColor(s: string): string {
  return STATUS_COLORS[s] || "bg-[var(--log-bg)] text-[var(--text-dim)]";
}

// ── 健康检查 ──────────────────────────────────────────────────

export function useBackendStatus() {
  const [healthy, setHealthy] = useState<boolean | null>(null);
  const [version, setVersion] = useState<string | null>(null);

  const check = useCallback(async () => {
    try {
      const res = await fetch(apiUrl("/api/health"));
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as HealthResponse;
      setHealthy(true);
      setVersion(data.version);
    } catch {
      setHealthy(false);
    }
  }, []);

  return { healthy, version, check };
}

// ── 提交下载任务 ──────────────────────────────────────────────

/**
 * Returns an async submit function.
 * On failure it throws an Error so the caller can catch and show a toast.
 */
export function useSubmitTask(onSuccess?: () => void) {
  return async (form: FormState, existingLibraryPath = "") => {
    const urlList = Array.from(
      new Set(form.urls.split("\n").map((s) => s.trim()).filter(Boolean))
    );
    if (urlList.length === 0) return false;

    const body = {
      urls: urlList,
      cookies_path: form.cookies_path.trim() || null,
      use_wrapper: form.use_wrapper,
      wrapper_url: form.wrapper_url.trim(),
      output_path: form.output_path.trim(),
      output_layout: form.output_layout,
      existing_library_path: existingLibraryPath.trim() || null,
      temp_path: form.temp_path.trim(),
      ffmpeg_path: form.ffmpeg_path.trim(),
      codec_song: form.codec_song,
      codec_music_video: form.codec_music_video,
      cover_format: form.cover_format,
      cover_size: form.cover_size,
      synced_lyrics_format: form.synced_lyrics_format,
      synced_lyrics_only: form.synced_lyrics_only,
      language: form.language,
      overwrite: form.overwrite,
      save_cover: form.save_cover,
      save_playlist: form.save_playlist,
      no_synced_lyrics: form.no_synced_lyrics,
      audio_format: form.audio_format || null,
      template_folder_album: form.template_folder_album || "{album_artist}/{album}",
      template_file_single_disc: form.template_file_single_disc || "{track:02d} {title}",
    };

    let res: Response;
    try {
      res = await fetch(apiUrl("/api/tasks"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
    } catch {
      throw new Error("NETWORK_ERROR");
    }

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      let msg = res.statusText;
      if (typeof err.detail === "string") {
        msg = err.detail;
      } else if (Array.isArray(err.detail)) {
        msg = err.detail.map((e: { msg?: string }) => e.msg || String(e)).join("; ");
      }
      throw new Error(msg);
    }

    onSuccess?.();
    return true;
  };
}

export function isAlacCodec(codec: string): boolean {
  return codec === "alac" || codec === "alac-lossless" || codec === "alac-hires";
}

export async function getWrapperStatus(wrapperUrl: string, signal?: AbortSignal): Promise<WrapperStatus> {
  const params = new URLSearchParams({ wrapper_url: wrapperUrl });
  const response = await fetch(apiUrl(`/api/wrapper/status?${params.toString()}`), { signal, cache: "no-store" });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? `: ${body.detail}` : "";
    throw new Error(`HTTP ${response.status}${detail}`);
  }
  return response.json() as Promise<WrapperStatus>;
}

// ── 任务列表 ──────────────────────────────────────────────────

export function useTasks(autoRefresh: boolean) {
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "unavailable">("loading");
  const request = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    const timeout = window.setTimeout(() => {
      if (request.current !== controller) return;
      controller.abort();
      request.current = null;
      setStatus("unavailable");
    }, 8000);
    try {
      const res = await fetch(apiUrl("/api/tasks"), { signal: controller.signal, cache: "no-store" });
      if (!res.ok) throw new Error("Could not read tasks");
      const data = (await res.json()) as TaskListResponse;
      if (!Array.isArray(data.tasks)) throw new Error("Invalid task list");
      if (controller.signal.aborted) return;
      setTasks(data.tasks);
      setStatus("ready");
    } catch {
      if (!controller.signal.aborted) setStatus("unavailable");
    } finally {
      window.clearTimeout(timeout);
      if (request.current === controller) request.current = null;
    }
  }, []);

  useEffect(() => {
    const initial = window.setTimeout(refresh, 0);
    const timer = autoRefresh ? window.setInterval(() => {
      if (!request.current) void refresh();
    }, 3000) : undefined;
    return () => {
      window.clearTimeout(initial);
      window.clearInterval(timer);
      request.current?.abort();
      request.current = null;
    };
  }, [autoRefresh, refresh]);

  return { tasks, refresh, status };
}

// ── 取消任务 ──────────────────────────────────────────────────

export function useCancelTask(onDone?: () => void) {
  return async (taskId: string) => {
    try {
      await fetch(apiUrl(`/api/tasks/${taskId}`), { method: "DELETE" });
      onDone?.();
    } catch {
      /* ignore */
    }
  };
}

// ── 依赖检测 ──────────────────────────────────────────────────

export function useDependencyCheck() {
  const [deps, setDeps] = useState<DependencyCheckItem[]>([]);

  const check = useCallback(async (ffmpegPath: string) => {
    try {
      const params = new URLSearchParams();
      if (ffmpegPath) params.set("ffmpeg_path", ffmpegPath);
      const res = await fetch(apiUrl(`/api/dependencies?${params.toString()}`));
      const data = (await res.json()) as DependencyCheckResponse;
      setDeps(data.dependencies);
    } catch {
      setDeps([]);
    }
  }, []);

  return { deps, check };
}

// ── 检查更新 ──────────────────────────────────────────────────

export interface UpdateInfo {
  has_update: boolean;
  current_version: string;
  latest_version: string;
  release_notes: string;
  release_url: string;
}

export interface DesktopUpdateStatus {
  phase: "idle" | "checking" | "downloading" | "preparing" | "waiting" | "installing" | "error";
  downloaded: number;
  total: number;
  version: string;
  current_version: string;
  error: string;
  supported: boolean;
  reason: string;
}

declare global {
  interface Window {
    pywebview?: { api: {
      open_file: () => Promise<string>;
      open_folder: () => Promise<string>;
      update_status?: () => Promise<DesktopUpdateStatus>;
      start_update?: () => Promise<DesktopUpdateStatus>;
    } };
  }
}

export function useDesktopUpdate() {
  const [status, setStatus] = useState<DesktopUpdateStatus | null>(null);
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    let alive = true;
    let polling = false;
    const refresh = async () => {
      const api = window.pywebview?.api;
      if (!api?.update_status || polling) return;
      polling = true;
      try {
        const result = await api.update_status();
        if (alive) setStatus(result);
      } catch { /* the application may be closing to install */ }
      finally { polling = false; }
    };
    void refresh();
    window.addEventListener("pywebviewready", refresh);
    const timer = window.setInterval(refresh, 1000);
    return () => {
      alive = false;
      window.clearInterval(timer);
      window.removeEventListener("pywebviewready", refresh);
    };
  }, []);

  const start = async () => {
    if (!window.pywebview?.api.start_update || starting) return;
    setStarting(true);
    try {
      setStatus(await window.pywebview.api.start_update());
    } catch (error) {
      setStatus(previous => previous ? { ...previous, phase: "error", error: String(error) } : previous);
    } finally {
      setStarting(false);
    }
  };
  return { status, starting, start };
}

export type DesktopUpdateController = ReturnType<typeof useDesktopUpdate>;

export function useCheckUpdate() {
  const [updateInfo, setUpdateInfo] = useState<UpdateInfo | null>(null);
  const [checking, setChecking] = useState(false);

  const check = useCallback(async (force = false) => {
    setChecking(true);
    try {
      const res = await fetch(apiUrl(`/api/system/check-update${force ? "?force=true" : ""}`));
      if (res.ok) {
        const data = (await res.json()) as UpdateInfo;
        setUpdateInfo(data);
        return data;
      }
    } catch {
      /* ignore */
    } finally {
      setChecking(false);
    }
    return null;
  }, []);

  return { updateInfo, checking, check };
}
