import { NextRequest } from 'next/server';
import { normalizeCircuitForBackend, proxyJsonPost } from '@/lib/backendProxy';

export async function POST(req: NextRequest) {
  const body = await req.json();
  const targetFormat = body?.target_format || body?.targetFormat || 'qasm';
  const payload = {
    circuit: body?.circuit ? normalizeCircuitForBackend(body.circuit) : null,
    code: body?.code ?? null,
    qasm: body?.qasm ?? null,
    target_format: targetFormat,
  };
  return proxyJsonPost('/v1/convert', payload);
}
