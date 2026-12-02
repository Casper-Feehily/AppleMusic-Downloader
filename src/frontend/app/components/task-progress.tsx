import { useI18n } from "../i18n";
import { statusColor, type TaskInfo } from "../service";
import { getTaskProgress } from "../task-progress";

export default function TaskProgress({ task }: { task: TaskInfo }) {
  const { t } = useI18n();
  const { parsing, percent } = getTaskProgress(task);
  const running = task.status === "running";
  const status = parsing ? t("queue.parsing") : t(`status.${task.status}`);

  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <p className="min-w-0 flex-1 truncate text-[13px] text-[var(--text-body)]" title={task.urls.join(", ")}>
          {task.urls[0] || task.id}
          {task.urls.length > 1 && ` (+${task.urls.length - 1})`}
        </p>
        <span className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium ${statusColor(task.status)}`}>
          {status}
          {running && !parsing && percent !== null && ` · ${percent}%`}
        </span>
      </div>
      {parsing && (
        <div className="mt-1.5 text-xs text-[var(--text-dim)]" aria-live="polite">
          <p>
            {percent !== null && parsing.total !== null
              ? t("queue.parse_progress", { completed: parsing.completed, total: parsing.total, percent })
              : parsing.completed > 0
                ? t("queue.parse_count", { completed: parsing.completed })
                : t("queue.fetching_metadata")}
          </p>
          {parsing.current_title && (
            <p className="mt-0.5 truncate" title={parsing.current_title}>
              {t("queue.resolving", { title: parsing.current_title })}
            </p>
          )}
        </div>
      )}
      {(running || percent !== null) && (
        <div
          className="task-progress-track mt-2.5"
          role="progressbar"
          aria-label={parsing ? t("queue.parsing") : t("download.progress")}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent ?? undefined}
        >
          <div
            className={percent === null ? "animate-pulse" : ""}
            style={{ width: percent === null ? "30%" : `${percent}%` }}
          />
        </div>
      )}
    </div>
  );
}
