"use client";

import { useState, useEffect } from "react";
import { useI18n } from "../i18n";
import { useTheme } from "../theme";
import { useBackendStatus, useCheckUpdate, useDesktopUpdate } from "../service";
import { useToast } from "./Toast";
import UpdateModal from "./update-modal";

const NAV_ITEMS = [
  {
    id: "download",
    key: "nav.download",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4" />
        <polyline points="7 10 12 15 17 10" />
        <line x1="12" y1="15" x2="12" y2="3" />
      </svg>
    ),
  },
  {
    id: "queue",
    key: "nav.queue",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <line x1="8" y1="6" x2="21" y2="6" />
        <line x1="8" y1="12" x2="21" y2="12" />
        <line x1="8" y1="18" x2="21" y2="18" />
        <line x1="3" y1="6" x2="3.01" y2="6" />
        <line x1="3" y1="12" x2="3.01" y2="12" />
        <line x1="3" y1="18" x2="3.01" y2="18" />
      </svg>
    ),
  },
  {
    id: "settings",
    key: "nav.settings",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="12" cy="12" r="3" />
        <path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 010 2.83 2 2 0 01-2.83 0l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83 0 2 2 0 010-2.83l.06-.06A1.65 1.65 0 004.68 15a1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 112.83-2.83l.06.06A1.65 1.65 0 009 4.68a1.65 1.65 0 001-1.51V3a2 2 0 114 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 112.83 2.83l-.06.06A1.65 1.65 0 0019.4 9a1.65 1.65 0 001.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z" />
      </svg>
    ),
  },
];

export default function Sidebar({ active, onNavigate }: { active: string; onNavigate: (id: string) => void }) {
  const { t, locale, setLocale } = useI18n();
  const { theme, setTheme } = useTheme();
  const { version, check: checkBackend } = useBackendStatus();
  const { updateInfo, checking, check } = useCheckUpdate();
  const desktopUpdate = useDesktopUpdate();
  const toast = useToast();
  const [showModal, setShowModal] = useState(false);
  const [dismissedError, setDismissedError] = useState("");
  const updateStatus = desktopUpdate.status;
  const showUpdateError = updateStatus?.phase === "error" && updateStatus.error !== dismissedError;

  useEffect(() => {
    checkBackend();
    check();
  }, [check, checkBackend]);

  const handleVersionClick = async () => {
    if (updateInfo?.has_update || (updateStatus && updateStatus.phase !== "idle")) {
      setShowModal(true);
      return;
    }
    toast.info(t("update.checking"));
    const res = await check(true);
    if (!res) {
      toast.error(t("update.failed"));
    } else if (res.has_update) {
      setShowModal(true);
    } else {
      toast.success(t("update.up_to_date"));
    }
  };

  return (
    <>
      <header className="app-header">
        <div className="app-brand" style={{ WebkitAppRegion: "drag" } as React.CSSProperties}>
          <span className="app-brand-icon" aria-hidden="true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="8.5" />
              <circle cx="12" cy="12" r="2" />
              <path d="M7.5 11a4.6 4.6 0 0 1 3.4-3.5" />
            </svg>
          </span>
          <span>AMDL_Enhanced</span>
        </div>

        <nav className="app-nav" aria-label={t("nav.main")}>
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => onNavigate(item.id)}
              aria-current={active === item.id ? "page" : undefined}
            >
              <span aria-hidden="true">{item.icon}</span>
              {t(item.key)}
            </button>
          ))}
        </nav>

        <div className="app-controls">
          <div className="app-switch" role="group" aria-label={t("nav.theme")}>
            <button type="button" aria-pressed={theme === "light"} onClick={() => setTheme("light")}>
              {t("nav.theme.light")}
            </button>
            <button type="button" aria-pressed={theme === "dark"} onClick={() => setTheme("dark")}>
              {t("nav.theme.dark")}
            </button>
          </div>
          <div className="app-switch" role="group" aria-label={t("nav.language")}>
            <button type="button" aria-pressed={locale === "zh"} onClick={() => setLocale("zh")}>中</button>
            <button type="button" aria-pressed={locale === "en"} onClick={() => setLocale("en")}>EN</button>
          </div>
          <button
            type="button"
            onClick={handleVersionClick}
            disabled={checking}
            className="app-version"
            title={updateInfo?.has_update ? t("update.available") : t("update.check")}
          >
            {updateInfo?.has_update && <span className="app-update-dot" aria-hidden="true" />}
            {updateInfo?.has_update
              ? `v${updateInfo.current_version} → v${updateInfo.latest_version}`
              : (updateInfo?.current_version || version) ? `v${updateInfo?.current_version || version}` : t("update.check")}
          </button>
        </div>
      </header>

      {/* Update Modal */}
      {(showModal || showUpdateError) && (
        <UpdateModal
          updateInfo={updateInfo ?? {
            has_update: false,
            current_version: updateStatus?.current_version ?? "",
            latest_version: updateStatus?.version || updateStatus?.current_version || "",
            release_notes: "",
            release_url: "https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced/releases",
          }}
          desktopUpdate={{ ...desktopUpdate, start: async () => {
            setShowModal(true);
            await desktopUpdate.start();
          } }}
          onClose={() => {
            setShowModal(false);
            setDismissedError(updateStatus?.error ?? "");
          }}
        />
      )}
    </>
  );
}
