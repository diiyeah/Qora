import { NextRequest, NextResponse } from 'next/server';
import { getBackendBaseUrl, normalizeBackendName, readJsonObject } from '@/lib/backendProxy';

export async function POST(req: NextRequest) {
  const parsedBody = await readJsonObject(req);
  if (!parsedBody.ok) return parsedBody.response;
  const body = parsedBody.body;
  const authHeader = req.headers.get('authorization');
  const payload = {
    code: String(body?.code || ''),
    framework: body?.framework || 'qiskit',
    shots: Number(body?.shots ?? 1024),
    backend: normalizeBackendName(body?.backend),
  };
  const targetUrl = `${getBackendBaseUrl()}/v1/sandbox/execute`;
  try {
    const response = await fetch(targetUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(authHeader ? { Authorization: authHeader } : {}),
      },
      body: JSON.stringify(payload),
      cache: 'no-store',
    });
    const text = await response.text();
    const parsed = text ? JSON.parse(text) : {};
    if (response.ok && parsed && parsed.circuit && !parsed.schema) {
      return NextResponse.json({ ...parsed, schema: parsed.circuit }, { status: response.status });
    }
    return NextResponse.json(parsed, { status: response.status });
  } catch (error) {
    return NextResponse.json(
      {
        error: {
          type: 'backend_unavailable',
          message: `Failed to reach QORA sandbox backend at ${targetUrl}: ${error instanceof Error ? error.message : String(error)}`,
        },
      },
      { status: 503 }
    );
  }
}
