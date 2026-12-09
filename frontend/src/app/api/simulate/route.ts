import { NextRequest } from 'next/server';
import { normalizeBackendName, normalizeCircuitForBackend, proxyJsonPost } from '@/lib/backendProxy';

export async function POST(req: NextRequest) {
  const body = await req.json();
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
