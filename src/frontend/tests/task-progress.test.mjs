import assert from "node:assert/strict";
import test from "node:test";
import { getCurrentTask, getTaskProgress } from "../.test-build/task-progress.js";

test("selects the running task before queued and finished tasks", () => {
  const completed = { status: "completed" };
  const pending = { status: "pending" };
  const running = { status: "running" };
  assert.equal(getCurrentTask([completed, pending, running]), running);
  assert.equal(getCurrentTask([completed, pending]), pending);
  assert.equal(getCurrentTask([completed]), completed);
  assert.equal(getCurrentTask([]), undefined);
});

test("uses playlist parsing progress until the download begins", () => {
  const task = { status: "running", progress: { completed: 4, total: 10, percent: 40 } };
  const parsing = { completed: 2, total: 8, current_title: "Track" };
  assert.deepEqual(getTaskProgress({ ...task, parsing }), { parsing, percent: 25 });
  const unknown = { ...parsing, total: null };
  assert.deepEqual(getTaskProgress({ ...task, parsing: unknown }), { parsing: unknown, percent: null });
  assert.deepEqual(getTaskProgress(task), { parsing: null, percent: 40 });
});

test("distinguishes unknown progress from 0% and bounds known percentages", () => {
  assert.equal(getTaskProgress({ status: "running", progress: { total: 0, percent: 0 } }).percent, null);
  assert.equal(getTaskProgress({ status: "running", progress: { total: 3, completed: 0 } }).percent, 0);
  assert.equal(getTaskProgress({ status: "running", progress: { total: 3, completed: 1 } }).percent, 33);
  assert.equal(getTaskProgress({ status: "running", progress: { total: 3, percent: 120 } }).percent, 100);
  assert.equal(getTaskProgress({ status: "completed", progress: {} }).percent, 100);
});
