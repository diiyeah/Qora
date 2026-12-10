import { NextResponse } from 'next/server';
export {
  normalizeBackendName,
  normalizeCircuitForBackend,
  type RawCircuitInput,
  type RawGateInput,
} from './circuitNormalize';

export function getBackendBaseUrl(): string {
  return (
    process.env.QORA_API_URL ||
    process.env.BACKEND_URL ||
    process.env.NEXT_PUBLIC_API_URL ||
    'http://127.0.0.1:8000'
  ).replace(/\/+$/, '');
}

export async function readJsonObject(request: Request) {
  try {
    const body = await request.json();
    if (body && typeof body === 'object' && !Array.isArray(body)) {
      return { ok: true as const, body };
    }
  } catch {
    // Invalid JSON is a client error, rather than an unhandled server exception.
  }
  return {
    ok: false as const,
    response: NextResponse.json(
      { error: { type: 'syntax', message: 'Request body must be a valid JSON object.' } },
      { status: 400 }
    ),
  };
}

export async function proxyJsonPost(
  path: string,
  payload: unknown,
  extraHeaders?: Record<string, string>
): Promise<NextResponse> {
  const targetUrl = `${getBackendBaseUrl()}${path}`;
  try {
    const response = await fetch(targetUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(extraHeaders ?? {}),
      },
      body: JSON.stringify(payload),
      cache: 'no-store',
    });
    const text = await response.text();
    let parsed: unknown;
    try {
      parsed = text ? JSON.parse(text) : {};
    } catch {
      parsed = { error: { type: 'backend_error', message: text || 'Unexpected backend response' } };
    }
    return NextResponse.json(parsed, { status: response.status });
  } catch (error) {
    return NextResponse.json(
      {
        error: {
          type: 'backend_unavailable',
          message: `Failed to reach QORA FastAPI backend at ${targetUrl}: ${error instanceof Error ? error.message : String(error)}`,
        },
      },
      { status: 503 }
    );
  }
}
