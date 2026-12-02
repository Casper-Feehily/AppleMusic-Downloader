"use client";

import { useEffect, useRef, useState } from "react";
import { useI18n } from "../i18n";
import { apiUrl, DEFAULT_FORM, getWrapperStatus, isAlacCodec, useSubmitTask, useTasks } from "../service";
import type { FormState, WrapperStatus } from "../service";
import { getCurrentTask } from "../task-progress";
import TagInput, { parseTags } from "./TagInput";
import TaskProgress from "./task-progress";
import { useToast } from "./Toast";

const AUDIO_FORMATS = ["mp3", "flac", "wav", "aac", "m4a", "ogg"];

function saveOptions(options: Partial<FormState>) {
  fetch(apiUrl("/api/settings"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(options),
  }).catch(() => {});
}

export default function Download({ onNavigate }: { onNavigate: (id: string) => void }) {
  const { t, locale } = useI18n();
  const toast = useToast();
  const submitTask = useSubmitTask();
  const { tasks, refresh, status: tasksStatus } = useTasks(true);
  const currentTask = getCurrentTask(tasks);
  const cookiesInput = useRef<HTMLInputElement>(null);
  const outputInput = useRef<HTMLInputElement>(null);
  const existingLibraryInput = useRef<HTMLInputElement>(null);
  const [form, setForm] = useState<FormState>(DEFAULT_FORM);
  const [existingLibraryPath, setExistingLibraryPath] = useState("");
  const [checkedWrapper, setCheckedWrapper] = useState<{ url: string; status: WrapperStatus } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    let active = true;
    fetch(apiUrl("/api/settings"))
      .then((response) => response.ok ? response.json() : null)
      .catch(() => null)
      .then((settings) => {
        if (!active) return;
        const savedUrls = sessionStorage.getItem("amdl_pending_urls") || "";
        setForm((previous) => ({ ...previous, ...settings, urls: savedUrls }));
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!form.use_wrapper) return;
    const check = new AbortController();
    getWrapperStatus(form.wrapper_url, check.signal)
      .then((status) => {
        if (!check.signal.aborted) setCheckedWrapper({ url: form.wrapper_url, status });
      })
      .catch(() => { if (!check.signal.aborted) setCheckedWrapper(null); });
    return () => check.abort();
  }, [form.use_wrapper, form.wrapper_url]);

  function setOption<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((previous) => ({ ...previous, [key]: value }));
    if (key === "urls") sessionStorage.setItem("amdl_pending_urls", String(value));
    else saveOptions({ [key]: value });
  }

  function setSourceCodec(codec: string) {
    const changes = { codec_song: codec, ...(isAlacCodec(codec) && { audio_format: "" }) };
    setForm((previous) => ({ ...previous, ...changes }));
    saveOptions(changes);
  }

  const wrapperStatus = checkedWrapper?.url === form.wrapper_url ? checkedWrapper.status : null;
  const wrapperReady = Boolean(
    wrapperStatus?.reachable && wrapperStatus.compatible &&
    wrapperStatus.authenticated && wrapperStatus.playback_ready
  );

  async function handleSubmit() {
    if (submitting) return;
    if (!form.urls.trim()) {
      toast.error(t("download.urls_empty"));
      return;
    }
    if (!form.use_wrapper && !form.cookies_path?.trim()) {
      toast.error(t("download.cookies_empty"));
      return;
    }
    if (form.use_wrapper && !wrapperReady) {
      toast.error(t("download.wrapper_not_ready"));
      return;
    }
    setSubmitting(true);
    try {
      if (!await submitTask(form, existingLibraryPath)) return;
      const submitted = new Set(parseTags(form.urls));
      const removeSubmitted = (value: string) => parseTags(value).filter((url) => !submitted.has(url)).join("\n");
      const remaining = removeSubmitted(sessionStorage.getItem("amdl_pending_urls") || "");
      if (remaining) sessionStorage.setItem("amdl_pending_urls", remaining);
      else sessionStorage.removeItem("amdl_pending_urls");
      setForm((previous) => ({ ...previous, urls: removeSubmitted(previous.urls) }));
      void refresh();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      toast.error(msg === "NETWORK_ERROR" ? t("download.failed.backend") : `${t("download.failed")}: ${msg}`);
    } finally {
      setSubmitting(false);
    }
  }

  function browseFile() {
    if (window.pywebview?.api) {
      window.pywebview.api.open_file().then((path: string) => {
        if (path) setOption("cookies_path", path);
      });
    } else {
      cookiesInput.current?.focus();
    }
  }

  async function browseFolder(input: HTMLInputElement | null, onSelect: (path: string) => void) {
    if (window.pywebview?.api) {
      const path = await window.pywebview.api.open_folder();
      if (path) onSelect(path);
    } else {
      input?.focus();
    }
  }

  return (
    <div className="download-body min-h-0 flex-1 overflow-y-auto">
      <div className="download-page">
        <div className="download-editor">
          <header className="download-heading">
            <h1>{t("download.title")}</h1>
            <p>{t("download.description")}</p>
          </header>

          <div className="download-panel">
            <div className="download-workspace">
              <div className="download-field">
                <label htmlFor="download-links">{t("download.url")}</label>
                <TagInput
                  id="download-links"
                  value={form.urls}
                  onChange={(value) => setOption("urls", value)}
                  placeholder={t("download.url.placeholder")}
                />
              </div>

              {form.use_wrapper ? !wrapperReady && (
                <div className="download-notice">
                  <p>{t("download.wrapper_not_ready")}</p>
                  <button className="btn-secondary mt-2" onClick={() => onNavigate("settings")}>
                    {t("download.wrapper_settings")}
                  </button>
                </div>
              ) : (
                <div className="download-field">
                  <label htmlFor="download-cookies">{t("download.cookies")}</label>
                  <div className="download-path">
                    <input
                      id="download-cookies"
                      className="input min-w-0"
                      ref={cookiesInput}
                      placeholder="cookies.txt"
                      value={form.cookies_path}
                      onChange={(event) => setOption("cookies_path", event.target.value)}
                    />
                    <button className="btn-secondary" onClick={browseFile}>{t("download.cookies.browse")}</button>
                  </div>
                </div>
              )}

              <div className="download-field">
                <label htmlFor="existing-library">{t("download.existing_library")}</label>
                <div className="download-path">
                  <input
                    id="existing-library"
                    className="input min-w-0"
                    ref={existingLibraryInput}
                    aria-describedby="existing-library-hint"
                    placeholder={t("download.existing_library.folder")}
                    value={existingLibraryPath}
                    onChange={(event) => setExistingLibraryPath(event.target.value)}
                  />
                  <button
                    className="btn-secondary"
                    aria-label={t("download.existing_library.browse")}
                    onClick={() => browseFolder(existingLibraryInput.current, setExistingLibraryPath)}
                  >
                    {t("download.output.browse")}
                  </button>
                </div>
                <p id="existing-library-hint" className="download-hint">{t("download.existing_library.hint")}</p>
              </div>
            </div>

            <section className="download-options" aria-labelledby="download-options-title">
              <h2 id="download-options-title">{t("download.options")}</h2>
              <div className="download-field">
                <label htmlFor="download-output">{t("download.output")}</label>
                <div className="download-path">
                  <input
                    id="download-output"
                    className="input min-w-0"
                    ref={outputInput}
                    placeholder={t("download.output")}
                    value={form.output_path}
                    onChange={(event) => setOption("output_path", event.target.value)}
                  />
                  <button className="btn-secondary" onClick={() => browseFolder(outputInput.current, (path) => setOption("output_path", path))}>
                    {t("download.output.browse")}
                  </button>
                </div>
              </div>
              <div className="download-field">
                <label htmlFor="source-quality">{t("download.source_quality")}</label>
                <select id="source-quality" className="input" value={form.codec_song} onChange={(event) => setSourceCodec(event.target.value)}>
                  <option value="aac-web">AAC 256 kbps</option>
                  <option value="aac-he-web">AAC-HE (web)</option>
                  <option value="atmos">Dolby Atmos</option>
                  <option value="alac" disabled={!form.use_wrapper}>{t("download.alac")}</option>
                  <option value="alac-lossless" disabled={!form.use_wrapper}>{t("download.alac_lossless")}</option>
                  <option value="alac-hires" disabled={!form.use_wrapper}>{t("download.alac_hires")}</option>
                </select>
              </div>
              <div className="download-format">
                <div className="download-field">
                  <label htmlFor="audio-format">{t("download.audio_format")}</label>
                  <select
                    id="audio-format"
                    className="input"
                    value={form.audio_format}
                    disabled={isAlacCodec(form.codec_song)}
                    onChange={(event) => setOption("audio_format", event.target.value)}
                  >
                    <option value="">{locale === "zh" ? "不转换" : "None"}</option>
                    {AUDIO_FORMATS.map((format) => <option key={format} value={format}>{format.toUpperCase()}</option>)}
                  </select>
                </div>
                <div className="download-field">
                  <label htmlFor="lyrics-format">{t("settings.lyrics_format")}</label>
                  <select
                    id="lyrics-format"
                    className="input"
                    value={form.synced_lyrics_format}
                    onChange={(event) => setOption("synced_lyrics_format", event.target.value)}
                  >
                    <option value="lrc">LRC ({locale === "zh" ? "标准" : "Standard"})</option>
                    <option value="ttml">TTML ({locale === "zh" ? "逐字" : "Word-by-word"})</option>
                    <option value="srt">SRT ({locale === "zh" ? "字幕" : "Subtitles"})</option>
                  </select>
                </div>
              </div>
              <div className="download-field">
                <label htmlFor="output-layout">{t("download.output_layout")}</label>
                <select
                  id="output-layout"
                  className="input"
                  value={form.output_layout}
                  onChange={(event) => setOption("output_layout", event.target.value as FormState["output_layout"])}
                >
                  <option value="artist_album">{t("download.output_layout.artist_album")}</option>
                  <option value="artist">{t("download.output_layout.artist")}</option>
                  <option value="flat">{t("download.output_layout.flat")}</option>
                </select>
              </div>
            </section>

            <div className="download-actions">
              <p className="download-hint">{t("download.settings.hint")}</p>
              <button className="btn-primary" disabled={submitting || (form.use_wrapper && !wrapperReady)} onClick={handleSubmit}>
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 3v12" />
                </svg>
                {t(submitting ? "download.submitting" : "download.submit")}
              </button>
            </div>
          </div>
        </div>

        <section className="download-progress" aria-labelledby="download-progress-title">
          <header>
            <h2 id="download-progress-title">{t("download.progress")}</h2>
            <button className="btn-secondary" onClick={() => onNavigate("queue")}>{t("download.view_queue")}</button>
          </header>
          {currentTask && <TaskProgress task={currentTask} />}
          {tasksStatus !== "ready" || !currentTask ? (
            <p className="download-hint" role="status">
              {t(tasksStatus === "ready" ? "download.no_tasks" : `download.tasks.${tasksStatus}`)}
            </p>
          ) : null}
        </section>
      </div>
    </div>
  );
}
