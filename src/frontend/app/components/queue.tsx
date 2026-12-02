"use client";

import { useState, useCallback } from "react";
import { useTasks, useCancelTask } from "../service";
import { useI18n } from "../i18n";
import type { TaskInfo } from "../service";
import TaskProgress from "./task-progress";

export default function Queue() {
  const { t } = useI18n();
  const [autoRefresh, setAutoRefresh] = useState(true);
  const { tasks, refresh } = useTasks(autoRefresh);
  const cancelTask = useCancelTask(refresh);
  const [expanded, setExpanded] = useState<string | null>(null);

  const toggle = useCallback((id: string) => {
    setExpanded((prev) => (prev === id ? null : id));
  }, []);

  if (tasks.length === 0) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center overflow-y-auto">
        <div
          className="flex h-16 w-16 items-center justify-center rounded-2xl"
          style={{
            background: "var(--card-bg)",
            border: "1px solid var(--card-border)",
            animation: "spring-in 0.5s var(--ease-spring-bounce) both",
          }}
        >
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" style={{ color: "var(--text-muted)" }}>
            <line x1="3" y1="12" x2="21" y2="12" />
            <line x1="12" y1="3" x2="12" y2="21" />
          </svg>
        </div>
        <p className="mt-4 text-[12px]" style={{ color: "var(--text-muted)", animation: "fade-in-up 0.4s var(--ease-spring) 0.1s both" }}>{t("queue.empty")}</p>
      </div>
    );
  }

  return (
    <div className="flex flex-1 flex-col overflow-y-auto scroll-edge-top">
      <div className="mx-auto w-full max-w-[640px] px-6 py-6">
        {/* Header */}
        <div className="mb-5 flex items-center justify-between">
          <div>
            <h2 className="text-[15px] font-semibold tracking-[-0.01em]" style={{ color: "var(--text-heading)" }}>{t("queue.title")}</h2>
            <p className="mt-0.5 text-[10.5px]" style={{ color: "var(--text-muted)" }}>
              {t("queue.count", { count: tasks.length })}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-[10.5px]" style={{ color: "var(--text-dim)" }}>{t("queue.auto")}</span>
            <button
              onClick={() => setAutoRefresh(!autoRefresh)}
              aria-label={t("queue.auto")}
              aria-pressed={autoRefresh}
              className={[
                "relative h-[18px] w-[32px] shrink-0 rounded-full transition-colors duration-150",
                autoRefresh ? "bg-[var(--accent)]" : "bg-[var(--card-border)]",
              ].join(" ")}
            >
              <span
                className={[
                  "absolute top-[2px] h-[14px] w-[14px] rounded-full bg-[var(--switch-knob)] transition-all duration-150 shadow-sm",
                  autoRefresh ? "left-[16px]" : "left-[2px]",
                ].join(" ")}
              />
            </button>
          </div>
        </div>

        {/* Tasks list */}
        <div className="space-y-2">
          {tasks.map((task) => (
            <TaskRow
              key={task.id}
              task={task}
              expanded={expanded === task.id}
              onToggle={() => toggle(task.id)}
              onCancel={() => cancelTask(task.id)}
            />
          ))}
        </div>

        <div className="h-4" />
      </div>
    </div>
  );
}

// ── TaskRow ──

function TaskRow({
  task,
  expanded,
  onToggle,
  onCancel,
}: {
  task: TaskInfo;
  expanded: boolean;
  onToggle: () => void;
  onCancel: () => void;
}) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const isRunning = task.status === "running" || task.status === "pending";

  const handleCopyLogs = useCallback(async () => {
    if (!task.logs || task.logs.length === 0) return;
    try {
      await navigator.clipboard.writeText(task.logs.join("\n"));
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* clipboard not available */ }
  }, [task.logs]);

  return (
    <div className="card">
      <div className="flex items-center gap-3 pr-4">
        <button
          onClick={onToggle}
          aria-expanded={expanded}
          className="min-w-0 flex-1 px-4 py-3 text-left"
        >
          <TaskProgress task={task} />
        </button>
        {isRunning && (
          <button
            onClick={onCancel}
            className="task-cancel shrink-0 rounded px-2.5 py-1 text-[11px] font-medium"
          >
            {t("queue.cancel")}
          </button>
        )}
      </div>

      {/* ── Expanded: logs ── */}
      <div
        className="overflow-hidden"
        style={{
          transition: "max-height 0.4s var(--ease-spring), opacity 0.3s var(--ease-spring)",
          maxHeight: expanded ? "400px" : "0px",
          opacity: expanded ? 1 : 0,
        }}
      >
        <div className="border-t px-4 py-3" style={{ borderColor: "var(--card-border)" }}>
          {task.logs && task.logs.length > 0 ? (
            <>
              <div className="mb-2 flex justify-end">
                <button
                  onClick={handleCopyLogs}
                  className="rounded px-2 py-0.5 text-[10px] font-medium transition-colors hover:bg-white/5"
                  style={{ color: copied ? "#22c55e" : "var(--text-dim)" }}
                >
                  {copied ? "Copied" : "Copy"}
                </button>
              </div>
              <div className="max-h-[300px] overflow-y-auto rounded p-3 font-mono text-[10.5px] leading-relaxed" style={{ background: "var(--log-bg)", color: "var(--log-text)" }}>
                {task.logs.map((line, i) => (
                  <div key={i} className="break-all">
                    {line}
                  </div>
                ))}
              </div>
            </>
          ) : (
            <p className="py-2 text-center text-[11px]" style={{ color: "var(--text-muted)" }}>{t("queue.no_logs")}</p>
          )}
        </div>
      </div>
    </div>
  );
}
