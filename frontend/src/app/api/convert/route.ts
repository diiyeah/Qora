import { NextRequest } from 'next/server';
import { normalizeCircuitForBackend, proxyJsonPost, readJsonObject } from '@/lib/backendProxy';

export async function POST(req: NextRequest) {
  const parsed = await readJsonObject(req);
  if (!parsed.ok) return parsed.response;
  const body = parsed.body;
  const targetFormat = body?.target_format || body?.targetFormat || 'qasm';
  const payload = {
    circuit: body?.circuit ? normalizeCircuitForBackend(body.circuit) : null,
    code: body?.code ?? null,
    qasm: body?.qasm ?? null,
    target_format: targetFormat,
  };
  return proxyJsonPost('/v1/convert', payload);
}
