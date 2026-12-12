/** Finish proxy requests before the hosting platform's 60-second deadline. */
export async function fetchBackend(url: string, init: RequestInit = {}): Promise<Response> {
  const configured = Number(process.env.QORA_BACKEND_TIMEOUT_MS);
  const timeoutMs = Number.isFinite(configured) && configured > 0
    ? Math.min(configured, 50_000)
    : 50_000;
  const deadline = AbortSignal.timeout(timeoutMs);
  const signal = init.signal ? AbortSignal.any([init.signal, deadline]) : deadline;
  return fetch(url, { ...init, signal });
}

export function isBackendTimeout(error: unknown): boolean {
  return error instanceof Error && error.name === 'TimeoutError';
}
