import type { TaskInfo } from "./service";

export function getCurrentTask(tasks: TaskInfo[]) {
  return tasks.find((task) => task.status === "running")
    ?? tasks.find((task) => task.status === "pending")
    ?? tasks[0];
}

export function getTaskProgress(task: TaskInfo) {
  const parsing = task.status === "running" ? task.parsing ?? null : null;
  const { completed, total, percent } = task.progress;
  let value = null;

  if (task.status === "completed") {
    value = 100;
  } else if (parsing) {
    if (parsing.total && parsing.total > 0) value = parsing.completed / parsing.total * 100;
  } else if (typeof total === "number" && total > 0) {
    if (typeof percent === "number") value = percent;
    else if (typeof completed === "number") value = completed / total * 100;
  }

  return {
    parsing,
    percent: value === null || !Number.isFinite(value) ? null : Math.round(Math.max(0, Math.min(100, value))),
  };
}
