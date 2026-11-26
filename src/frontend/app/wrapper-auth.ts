export async function readWrapperAuthError(
  response: Response, fallback: string, guidance: { challengeExpired: string; workerBusy: string },
): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (!body || typeof body !== "object" || !("detail" in body)) return fallback;
    const detail = body.detail;
    if (!detail || typeof detail !== "object" || !("reason" in detail)) return fallback;
    if (detail.reason === "challenge_expired") return guidance.challengeExpired;
    if (detail.reason === "worker_busy") return guidance.workerBusy;
    return fallback;
  } catch {
    return fallback;
  }
}
