import { NextRequest } from 'next/server';
import { normalizeBackendName, normalizeCircuitForBackend, proxyJsonPost, readJsonObject } from '@/lib/backendProxy';

export async function POST(req: NextRequest) {
  const parsed = await readJsonObject(req);
  if (!parsed.ok) return parsed.response;
  const body = parsed.body;
  const authHeader = req.headers.get('authorization');
  const extraHeaders = authHeader ? { Authorization: authHeader } : undefined;
  const circuit = normalizeCircuitForBackend(body?.circuit);
  if (!circuit) {
    return proxyJsonPost('/v1/simulate', body, extraHeaders);
  }

  const payload = {
    circuit,
    backend: normalizeBackendName(body?.backend),
    shots: Number(body?.shots ?? 1024),
    noise: body?.noise ?? null,
    seed: body?.seed ?? null,
    include_per_gate_states: body?.include_per_gate_states ?? true,
    confirm_cloud_submission: body?.confirm_cloud_submission === true,
  };
  return proxyJsonPost('/v1/simulate/circuit', payload, extraHeaders);
}
