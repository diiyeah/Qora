import { NextRequest } from 'next/server';
import { normalizeCircuitForBackend, proxyJsonPost, readJsonObject } from '@/lib/backendProxy';

export async function POST(req: NextRequest) {
  const parsed = await readJsonObject(req);
  if (!parsed.ok) return parsed.response;
  const body = parsed.body;
  const payload = {
    circuit: normalizeCircuitForBackend(body?.circuit),
    ideal_counts: body?.ideal_counts ?? null,
    noisy_counts: body?.noisy_counts ?? null,
    shots: Number(body?.shots ?? 1024),
  };
  return proxyJsonPost('/v1/analyze', payload);
}
