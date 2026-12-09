import { NextResponse } from 'next/server';
export {
  normalizeBackendName,
  normalizeCircuitForBackend,
  type RawCircuitInput,
  type RawGateInput,
} from './circuitNormalize';

export function getBackendBaseUrl(): string {
  return (process.env.QORA_API_URL || process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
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
