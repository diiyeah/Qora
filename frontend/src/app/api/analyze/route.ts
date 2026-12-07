import { NextRequest } from 'next/server';
import { normalizeCircuitForBackend, proxyJsonPost } from '@/lib/backendProxy';

export async function POST(req: NextRequest) {
  const body = await req.json();
  const payload = {
    circuit: normalizeCircuitForBackend(body?.circuit),
    ideal_counts: body?.ideal_counts ?? null,
    noisy_counts: body?.noisy_counts ?? null,
    shots: Number(body?.shots ?? 1024),
  };
  return proxyJsonPost('/v1/analyze', payload);
}
