"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { apiUrl, DEFAULT_FORM, getWrapperStatus, isAlacCodec } from "../service";
import { useI18n } from "../i18n";
import { readWrapperAuthError } from "../wrapper-auth";
import type { FormState, DependencyCheckItem, DependencyCheckResponse, WrapperStatus, WrapperSetupStatus } from "../service";

function loadSettings(): FormState {
  if (typeof window === "undefined") return DEFAULT_FORM;
  return DEFAULT_FORM;
}

function saveSettings(form: FormState & { theme?: unknown }) {
  const { urls, theme, ...rest } = form;
  void urls;
  void theme;
  fetch(apiUrl("/api/settings"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(rest),
  }).catch(() => {});
}

interface DepDownloadStatus {
  status: string;   // "downloading" | "extracting" | "ok" | "error" | "skipped"
  progress: number;  // 0-100
  error?: string;
}

export default function Settings({ onNavigate }: { onNavigate?: (id: string) => void }) {
  const { t, locale } = useI18n();
  const [form, setForm] = useState<FormState>(loadSettings);
  const [loaded, setLoaded] = useState(false);
  const [deps, setDeps] = useState<DependencyCheckItem[]>([]);
  const [checking, setChecking] = useState<string | null>(null);
  const [downloadProgress, setDownloadProgress] = useState<Record<string, DepDownloadStatus>>({});
  const [checkedWrapper, setCheckedWrapper] = useState<{ url: string; status: WrapperStatus } | null>(null);
  const [setupStatus, setSetupStatus] = useState<WrapperSetupStatus | null>(null);
  const [setupBusy, setSetupBusy] = useState(false);
  const [appleId, setAppleId] = useState("");
  const [password, setPassword] = useState("");
  const [twoFactorCode, setTwoFactorCode] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState("");
  const pollingRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const wrapperCheckRef = useRef<AbortController | null>(null);
  const wrapperStatus = checkedWrapper?.url === form.wrapper_url ? checkedWrapper.status : null;
  const needsTwoFactor = wrapperStatus?.auth_state === "awaiting_2fa";
  const setupReady = setupStatus?.phase === "ready";
  const authGuidance = {
    challengeExpired: t("settings.wrapper_challenge_expired"),
    workerBusy: t("settings.wrapper_worker_busy"),
  };

  const refreshSetup = useCallback(async () => {
    try {
      const response = await fetch(apiUrl("/api/wrapper/setup/status"));
      const status = (await response.json()) as WrapperSetupStatus;
      setSetupStatus(status);
      setSetupBusy(!["idle", "ready", "error"].includes(status.phase));
    } catch {
      /* desktop backend is still starting */
    }
  }, []);

  // ── auto-check deps & poll download progress ──────────
  useEffect(() => {
    // Initial check
    fetch(apiUrl("/api/dependencies"))
      .then((r) => r.json())
      .then((data: DependencyCheckResponse) => setDeps(data.dependencies))
      .catch(() => {});

    // Poll download progress while deps are being downloaded
    const poll = () => {
      fetch(apiUrl("/api/dependencies/download-progress"))
        .then((r) => r.json())
        .then((data: { dependencies: Record<string, DepDownloadStatus> }) => {
          setDownloadProgress(data.dependencies);
          const allDone = Object.values(data.dependencies).every(
            (d) => d.status === "ok" || d.status === "error" || d.status === "skipped"
          );
          // Recheck deps when downloads finish and stop polling
          if (allDone && Object.keys(data.dependencies).length > 0) {
            if (pollingRef.current) {
              clearInterval(pollingRef.current);
              pollingRef.current = null;
            }
            fetch(apiUrl("/api/dependencies"))
              .then((r) => r.json())
              .then((d: DependencyCheckResponse) => setDeps(d.dependencies))
              .catch(() => {});
          }
        })
        .catch(() => {});
    };
    poll();
    pollingRef.current = setInterval(poll, 3000);
    return () => {
      if (pollingRef.current) clearInterval(pollingRef.current);
    };
  }, []);

  useEffect(() => {
    const initial = setTimeout(() => void refreshSetup(), 0);
    const timer = setInterval(() => void refreshSetup(), 2000);
    return () => {
      clearTimeout(initial);
      clearInterval(timer);
    };
  }, [refreshSetup]);

  useEffect(() => {
    if (loaded) {
      saveSettings(form);
    }
  }, [form, loaded]);

  useEffect(() => {
    fetch(apiUrl("/api/settings"))
      .then((r) => r.json())
      .then((data) => {
        if (data && Object.keys(data).length > 0) {
          setForm(() => ({ ...DEFAULT_FORM, ...data, urls: "" }));
        }
        setLoaded(true);
      })
      .catch(() => setLoaded(true));
  }, []);

  const checkDep = useCallback(async (name: string, path: string) => {
    setChecking(name);
    try {
      const params = new URLSearchParams();
      if (name === "ffmpeg" && path) params.set("ffmpeg_path", path);
      const res = await fetch(apiUrl(`/api/dependencies?${params.toString()}`));
      const data = (await res.json()) as DependencyCheckResponse;
      setDeps(data.dependencies);
    } catch {
      setDeps([]);
    }
    setChecking(null);
  }, []);

  const getDep = (name: string): DependencyCheckItem | undefined =>
    deps.find((d) => d.name === name);

  const set = (key: keyof FormState, value: string | boolean | number) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const setAuthMode = (useWrapper: boolean) => {
    setForm((prev) => ({
      ...prev,
      use_wrapper: useWrapper,
      codec_song: !useWrapper && isAlacCodec(prev.codec_song) ? "aac-web" : prev.codec_song,
    }));
  };

  const checkWrapper = useCallback(() => {
    wrapperCheckRef.current?.abort();
    const check = new AbortController();
    wrapperCheckRef.current = check;
    return getWrapperStatus(form.wrapper_url, check.signal).then(
      (status) => {
        if (check.signal.aborted) return;
        setCheckedWrapper({ url: form.wrapper_url, status });
        setAuthError("");
      },
      (error: unknown) => {
        if (check.signal.aborted) return;
        setCheckedWrapper(null);
        setAuthError(error instanceof Error ? error.message : t("settings.wrapper_unreachable"));
      },
    );
  }, [form.wrapper_url, t]);

  const loginWrapper = async () => {
    wrapperCheckRef.current?.abort();
    setAuthBusy(true);
    setAuthError("");
    try {
      const response = await fetch(apiUrl("/api/wrapper/login"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ wrapper_url: form.wrapper_url, apple_id: appleId, password }),
      });
      if (response.status === 202) {
        if (wrapperStatus) setCheckedWrapper({
          url: form.wrapper_url,
          status: { ...wrapperStatus, auth_state: "awaiting_2fa" },
        });
      } else if (!response.ok) {
        const message = await readWrapperAuthError(response, t("settings.wrapper_login_failed"), authGuidance);
        await checkWrapper();
        setAuthError(message);
      } else {
        await checkWrapper();
      }
    } catch {
      setAuthError(t("settings.wrapper_login_failed"));
    } finally {
      setAppleId("");
      setPassword("");
      setAuthBusy(false);
    }
  };

  const submitTwoFactor = async () => {
    wrapperCheckRef.current?.abort();
    setAuthBusy(true);
    setAuthError("");
    try {
      const response = await fetch(apiUrl("/api/wrapper/login/2fa"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ wrapper_url: form.wrapper_url, code: twoFactorCode }),
      });
      if (!response.ok) {
        const message = await readWrapperAuthError(response, t("settings.wrapper_2fa_failed"), authGuidance);
        await checkWrapper();
        setAuthError(message);
        return;
      }
      if (response.status !== 202) await checkWrapper();
    } catch {
      setAuthError(t("settings.wrapper_2fa_failed"));
    } finally {
      setTwoFactorCode("");
      setAuthBusy(false);
    }
  };

  const logoutWrapper = async () => {
    wrapperCheckRef.current?.abort();
    setAuthBusy(true);
    setAuthError("");
    try {
      const params = new URLSearchParams({ wrapper_url: form.wrapper_url });
      const response = await fetch(apiUrl(`/api/wrapper/login?${params.toString()}`), { method: "DELETE" });
      if (!response.ok) {
        setAuthError(await readWrapperAuthError(response, t("settings.wrapper_logout_failed"), authGuidance));
        return;
      }
      await checkWrapper();
    } catch {
      setAuthError(t("settings.wrapper_logout_failed"));
    } finally {
      setAuthBusy(false);
    }
  };

  const startWrapperSetup = async (replaceExisting = false) => {
    let apkmPath: string | null = null;
    if (setupStatus?.apkm.needs_picker) {
      const desktopWindow = window as typeof window & {
        pywebview?: { api?: { open_apkm?: () => Promise<string | null> } };
      };
      apkmPath = await desktopWindow.pywebview?.api?.open_apkm?.() ?? null;
      if (!apkmPath) return;
    }
    setSetupBusy(true);
    try {
      const response = await fetch(apiUrl("/api/wrapper/setup"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ apkm_path: apkmPath, replace_existing: replaceExisting }),
      });
      if (!response.ok) throw new Error();
      await refreshSetup();
    } catch {
      setSetupBusy(false);
    }
  };

  const confirmReplacement = () => {
    if (window.confirm(t("settings.wrapper_setup_replace_confirm"))) {
      void startWrapperSetup(true);
    }
  };

  useEffect(() => {
    if (!loaded || !form.use_wrapper) return;
    void checkWrapper();
    return () => wrapperCheckRef.current?.abort();
  }, [loaded, form.use_wrapper, checkWrapper, setupReady]);

  // ── download progress states ──────────────────────────
  const activeDownloads = Object.entries(downloadProgress).filter(
    ([, v]) => v.status === "downloading" || v.status === "extracting" || v.status === "winget"
  );
  const allDepsOk = deps.length > 0 && deps.every((d) => d.found);
  const failedDownloads =
    deps.length > 0 && !allDepsOk
      ? Object.entries(downloadProgress).filter(
          ([name, v]) => v.status === "error" && !deps.find((d) => d.name === name)?.found
        )
      : [];

  const statusLabel = (st: DepDownloadStatus) => {
    if (st.status === "winget") return t("install.winget");
    if (st.status === "downloading") return t("install.downloading");
    if (st.status === "extracting") return t("install.extracting");
    return st.status;
  };

  return (
    <div className="flex flex-1 flex-col overflow-y-auto scroll-edge-top">
      <div className="mx-auto w-full max-w-[520px] px-8 py-8">

        {/* ══════ Auto-download progress banner ══════ */}
        {activeDownloads.length > 0 && (
          <section className="mb-6 animate-fade-in-up">
            <div className="card px-4 py-3.5">
              <div className="mb-2.5 text-[12.5px] font-semibold" style={{ color: "var(--text-body)" }}>
                {t("settings.dep_downloading")}
              </div>
              {activeDownloads.map(([name, st]) => (
                <div key={name} className="mb-2.5 last:mb-0">
                  <div className="flex items-center justify-between text-[11px] mb-1.5" style={{ color: "var(--text-dim)" }}>
                    <span className="font-medium">{name}</span>
                    <span className="tabular-nums">
                      {st.status === "winget" ? t("settings.dep_installing") : `${Math.round(st.progress)}%`}
                    </span>
                  </div>
                  <div className="h-1.5 w-full rounded-full overflow-hidden" style={{ background: "var(--card-border)" }}>
                    <div
                      className="h-full rounded-full"
                      style={{
                        width: st.status === "winget" ? "50%" : `${st.progress}%`,
                        background: "var(--accent)",
                        transition: "width 0.6s var(--ease-spring)",
                      }}
                    />
                  </div>
                  <div className="mt-0.5 text-[9.5px]" style={{ color: "var(--text-muted)" }}>
                    {statusLabel(st)}
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* ══════ Failed downloads notice ══════ */}
        {failedDownloads.length > 0 && activeDownloads.length === 0 && (
          <section className="mb-6 animate-fade-in-up">
            <div className="card px-4 py-3.5" style={{ borderColor: "rgba(239,68,68,0.2)" }}>
              <div className="mb-1 text-[12.5px] font-semibold text-[var(--danger)]">
                {t("settings.dep_failed_title")}
              </div>
              {failedDownloads.map(([name, st]) => (
                <div key={name} className="text-[11px]" style={{ color: "var(--text-dim)" }}>
                  {name}: {st.error || t("settings.dep_failed_unknown")}
                </div>
              ))}
              <div className="mt-2 text-[10.5px]" style={{ color: "var(--text-muted)" }}>
                {t("settings.dep_failed_hint")}
              </div>
            </div>
          </section>
        )}

        {/* ══════ Authentication ══════ */}
        {setupStatus?.supported && form.use_wrapper && (
          <Section title={t("settings.wrapper_setup_title")}>
            <div className="px-4 py-3">
              <div className="grid grid-cols-2 gap-2 text-[10.5px]" style={{ color: "var(--text-dim)" }}>
                <span>{t("settings.wrapper_setup_docker")}</span>
                <span>{setupStatus.docker.running ? t("settings.wrapper_setup_running") : setupStatus.docker.installed ? t("settings.wrapper_setup_stopped") : t("settings.wrapper_setup_missing")}</span>
                <span>APKM</span>
                <span className="truncate">{setupStatus.apkm.filename || t("settings.wrapper_setup_choose")}</span>
                <span>{t("settings.wrapper_setup_container")}</span>
                <span>{setupStatus.container.status}</span>
              </div>
              {setupBusy && (
                <div className="mt-3">
                  <div className="h-1.5 overflow-hidden rounded-full" style={{ background: "var(--card-border)" }}>
                    <div className="h-full rounded-full bg-[var(--accent)] transition-all" style={{ width: `${setupStatus.progress}%` }} />
                  </div>
                  <p className="mt-1 text-[10px]" style={{ color: "var(--text-muted)" }}>{setupStatus.message}</p>
                </div>
              )}
              {setupStatus.error && <p className="mt-2 text-[10.5px] text-[var(--danger)]">{setupStatus.error}</p>}
              {!setupStatus.docker.installed && (
                <a className="mt-2 block text-[10.5px] text-[var(--accent)] underline" href="https://www.docker.com/products/docker-desktop/" target="_blank" rel="noreferrer">{t("settings.wrapper_setup_get_docker")}</a>
              )}
              <button
                className="btn-primary mt-3 w-full py-2 text-[11px]"
                disabled={setupBusy || !setupStatus.docker.installed}
                onClick={setupStatus.requires_confirmation ? confirmReplacement : () => void startWrapperSetup()}
              >
                {setupStatus.requires_confirmation ? t("settings.wrapper_setup_replace") : setupStatus.phase === "ready" ? t("settings.wrapper_setup_retry") : t("settings.wrapper_setup_start")}
              </button>
            </div>
          </Section>
        )}

        <Section title={t("settings.authentication")}>
          <Row label={t("settings.auth_mode")}>
            <select className="input" disabled={authBusy} value={form.use_wrapper ? "wrapper" : "cookies"} onChange={(e) => setAuthMode(e.target.value === "wrapper")}>
              <option value="wrapper">Wrapper v2</option>
              <option value="cookies">Cookies</option>
            </select>
          </Row>
          {form.use_wrapper ? (
            <div className="border-t px-4 py-3" style={{ borderColor: "var(--card-border)" }}>
              <label className="mb-1 block text-[10.5px]" style={{ color: "var(--text-dim)" }}>{t("settings.wrapper_url")}</label>
              <div className="flex gap-2">
                <input className="input" disabled={authBusy} value={form.wrapper_url} onChange={(e) => {
                  setCheckedWrapper(null);
                  setTwoFactorCode("");
                  setAuthError("");
                  set("wrapper_url", e.target.value);
                }} />
                <button className="btn-secondary shrink-0 px-2.5 text-[10.5px]" disabled={authBusy} onClick={() => void checkWrapper()}>{t("settings.check")}</button>
              </div>
              {wrapperStatus && (
                <p className="mt-2 text-[10.5px]" style={{ color: wrapperStatus.playback_ready ? "var(--success)" : "var(--text-muted)" }}>
                  {!wrapperStatus.compatible
                    ? t("settings.wrapper_incompatible")
                    : needsTwoFactor
                      ? t("settings.wrapper_awaiting_2fa")
                      : wrapperStatus.playback_ready
                        ? t("settings.wrapper_ready")
                        : wrapperStatus.auth_state === "expired"
                          ? t("settings.wrapper_session_expired")
                          : t("settings.wrapper_logged_out")}
                </p>
              )}
              {wrapperStatus?.compatible && !wrapperStatus.authenticated && !needsTwoFactor && (
                <div className="mt-3 space-y-2">
                  <input className="input" type="email" autoComplete="username" placeholder={t("settings.apple_id")} value={appleId} onChange={(e) => setAppleId(e.target.value)} />
                  <input className="input" type="password" autoComplete="current-password" placeholder={t("settings.password")} value={password} onChange={(e) => setPassword(e.target.value)} />
                  <button className="btn-primary w-full py-2 text-[11px]" disabled={authBusy || !appleId.trim() || !password} onClick={() => void loginWrapper()}>{t("settings.wrapper_login")}</button>
                </div>
              )}
              {needsTwoFactor && (
                <div className="mt-3 flex gap-2">
                  <input className="input" inputMode="numeric" maxLength={6} autoComplete="one-time-code" placeholder={t("settings.two_factor_code")} value={twoFactorCode} onChange={(e) => setTwoFactorCode(e.target.value.replace(/\D/g, ""))} />
                  <button className="btn-primary shrink-0 px-3 text-[11px]" disabled={authBusy || twoFactorCode.length !== 6} onClick={() => void submitTwoFactor()}>{t("settings.confirm")}</button>
                </div>
              )}
              {wrapperStatus?.authenticated && (
                <button className="btn-secondary mt-3 px-2.5 py-1 text-[10.5px]" disabled={authBusy} onClick={() => void logoutWrapper()}>{t("settings.wrapper_logout")}</button>
              )}
              {authError && <p className="mt-2 text-[10.5px] text-[var(--danger)]">{authError}</p>}
              <p className="mt-2 text-[9.5px]" style={{ color: "var(--text-muted)" }}>{t("settings.credentials_notice")}</p>
            </div>
          ) : (
            <div className="border-t px-4 py-3" style={{ borderColor: "var(--card-border)" }}>
              <input className="input" value={form.cookies_path} placeholder={t("settings.cookies_path")} onChange={(e) => set("cookies_path", e.target.value)} />
            </div>
          )}
        </Section>

        {/* ══════ Codec & Format ══════ */}
        <Section title="Codec & Format">
          <Row label={t("settings.codec")}>
            <select className="input" value={form.codec_song} onChange={(e) => setForm((prev) => ({ ...prev, codec_song: e.target.value, audio_format: isAlacCodec(e.target.value) ? "" : prev.audio_format }))}>
              <option value="aac-web">AAC (web)</option>
              <option value="aac-he-web">AAC-HE (web)</option>
              <option value="atmos">Dolby Atmos</option>
              <option value="alac" disabled={!form.use_wrapper}>{t("download.alac")}</option>
              <option value="alac-lossless" disabled={!form.use_wrapper}>{t("download.alac_lossless")}</option>
              <option value="alac-hires" disabled={!form.use_wrapper}>{t("download.alac_hires")}</option>
            </select>
          </Row>
          <Row label={t("settings.codec_mv")}>
            <select className="input" value={form.codec_music_video} onChange={(e) => set("codec_music_video", e.target.value)}>
              <option value="h264">H.264 / AVC</option>
              <option value="h265">H.265 / HEVC</option>
            </select>
          </Row>
          <Row label={t("settings.lyrics_format")}>
            <select className="input" value={form.synced_lyrics_format} onChange={(e) => set("synced_lyrics_format", e.target.value)}>
              <option value="lrc">LRC ({locale === "zh" ? "标准歌词" : "Standard"})</option>
              <option value="ttml">TTML ({locale === "zh" ? "逐字及富文本" : "Word-by-word"})</option>
              <option value="srt">SRT ({locale === "zh" ? "字幕格式" : "Subtitles"})</option>
            </select>
          </Row>
          <Row label={t("settings.cover")}>
            <select className="input" value={form.cover_format} onChange={(e) => set("cover_format", e.target.value)}>
              <option value="jpg">JPG</option>
              <option value="png">PNG</option>
              <option value="raw">Raw</option>
            </select>
          </Row>
          <Row label={t("settings.cover_size")}>
            <input className="input" type="number" min={50} max={5000} value={form.cover_size} onChange={(e) => set("cover_size", Number(e.target.value))} />
          </Row>
          <Row label={t("settings.language")}>
            <select className="input" value={form.language} onChange={(e) => set("language", e.target.value)}>
              <option value="en-US">English</option>
              <option value="zh-CN">中文</option>
              <option value="ja-JP">日本語</option>
              <option value="ko-KR">한국어</option>
            </select>
          </Row>
        </Section>

        {/* ══════ Toggles ══════ */}
        <Section title="">
          <div className="card">
            <ToggleRow label={t("settings.overwrite")} checked={form.overwrite} onChange={(v) => set("overwrite", v)} />
            <ToggleRow label={t("settings.save_cover")} checked={form.save_cover} onChange={(v) => set("save_cover", v)} />
            <ToggleRow label={t("settings.save_playlist")} checked={form.save_playlist} onChange={(v) => set("save_playlist", v)} />
            <ToggleRow label={t("settings.no_synced_lyrics")} checked={form.no_synced_lyrics} onChange={(v) => set("no_synced_lyrics", v)} />
            <ToggleRow label={t("settings.synced_lyrics_only")} checked={form.synced_lyrics_only} onChange={(v) => set("synced_lyrics_only", v)} />
          </div>
        </Section>

        {/* ══════ Advanced ══════ */}
        <details className="group mb-8">
          <summary
            className="mb-2 cursor-pointer text-[10.5px] font-semibold tracking-[0.05em] uppercase select-none"
            style={{
              color: "var(--text-dim)",
              transition: "color 0.2s var(--ease-spring)",
            }}
          >
            <span className="group-open:text-[var(--text-body)]">
              {t("settings.advanced")}
            </span>
          </summary>
          <div
            className="card animate-fade-in-up"
            style={{ animationDuration: "0.3s" }}
          >
            <DepRow
              label={t("settings.ffmpeg_path")}
              value={form.ffmpeg_path}
              onChange={(v) => set("ffmpeg_path", v)}
              dep={getDep("ffmpeg")}
              checking={checking === "ffmpeg"}
              onCheck={() => checkDep("ffmpeg", form.ffmpeg_path)}
            />
            <DepRow
              label={t("settings.output_path")}
              value={form.output_path}
              onChange={(v) => set("output_path", v)}
              dep={null}
              checking={false}
              onCheck={() => {}}
            />
            <DepRow
              label={t("settings.template_folder_album")}
              value={form.template_folder_album}
              onChange={(v) => set("template_folder_album", v)}
              dep={null}
              checking={false}
              onCheck={() => {}}
            />
            <DepRow
              label={t("settings.template_file_single_disc")}
              value={form.template_file_single_disc}
              onChange={(v) => set("template_file_single_disc", v)}
              dep={null}
              checking={false}
              onCheck={() => {}}
            />
          </div>
        </details>

        {/* ══════ Actions ══════ */}
        <div className="flex flex-col gap-2.5 mt-6">
          <button
            className="btn-secondary w-full py-[9px] text-[12px] font-medium"
            style={{ borderRadius: 9 }}
            onClick={() => onNavigate?.("how-to-install")}
          >
            {t("settings.how_to_install")}
          </button>
        </div>
      </div>
    </div>
  );
}

/* ── 子组件 ────────────────────────────────────────────── */

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mb-6">
      {title && (
        <div className="mb-1.5 text-[10.5px] font-semibold tracking-[0.05em] uppercase" style={{ color: "var(--text-dim)" }}>
          {title}
        </div>
      )}
      <div className="card">{children}</div>
    </section>
  );
}

function Row(props: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 px-4 py-2.5">
      <span className="text-[12.5px] font-medium" style={{ color: "var(--text-body)" }}>{props.label}</span>
      <div className="w-[180px] shrink-0">{props.children}</div>
    </div>
  );
}

function ToggleRow(props: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-3 px-4 py-2.5">
      <span className="text-[12.5px] font-medium" style={{ color: "var(--text-body)" }}>{props.label}</span>
      <button
        role="switch"
        aria-label={props.label}
        aria-checked={props.checked}
        onClick={() => props.onChange(!props.checked)}
        className="relative h-[22px] w-[40px] shrink-0 rounded-full border-0 outline-none transition-colors duration-150 cursor-pointer"
        style={{
          background: props.checked ? "var(--accent)" : "var(--card-border)",
        }}
      >
        <span
          className="absolute top-[3px] h-[16px] w-[16px] rounded-full transition-all duration-150 shadow-sm"
          style={{ left: props.checked ? "21px" : "3px", background: props.checked ? "var(--switch-knob)" : "var(--text-dim)" }}
        />
      </button>
    </div>
  );
}

function DepRow(props: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  dep: DependencyCheckItem | null | undefined;
  checking: boolean;
  onCheck: () => void;
}) {
  const { t } = useI18n();
  const statusIcon = props.dep
    ? props.dep.found ? "✓" : "✗"
    : null;
  const statusColor = props.dep
    ? props.dep.found ? "var(--success)" : "var(--danger)"
    : undefined;
  const showCheck = props.dep !== null;

  return (
    <div className="px-4 py-2.5">
      <div className="flex items-center gap-2">
        <span className="text-[12.5px] font-medium shrink-0" style={{ color: "var(--text-body)", minWidth: 48 }}>{props.label}</span>
        <input
          type="text"
          className="input flex-1 min-w-0"
          value={props.value}
          onChange={(e) => props.onChange(e.target.value)}
          placeholder={props.label}
        />
        {props.dep ? (
          <span
            style={{
              color: statusColor,
              fontSize: 15,
              fontWeight: 600,
              width: 20,
              textAlign: "center",
              transition: "transform 0.3s var(--ease-spring-bounce)",
              display: props.checking ? "none" : "inline",
            }}
          >
            {statusIcon}
          </span>
        ) : null}
        {showCheck ? (
          <button
            className="btn-secondary text-[10.5px] whitespace-nowrap px-2.5 py-1"
            style={{ borderRadius: 6 }}
            disabled={props.checking}
            onClick={props.onCheck}
          >
            {props.checking ? "…" : t("settings.check")}
          </button>
        ) : null}
      </div>
      {props.dep && (
        <div className="mt-1 text-[10px] ml-[52px]" style={{ color: statusColor }}>
          {props.dep.found
            ? (props.dep.version || props.dep.path || props.dep.name)
            : t("settings.not_found", { name: props.dep.name })}
        </div>
      )}
    </div>
  );
}
