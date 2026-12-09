import { NextRequest, NextResponse } from 'next/server';
import { getBackendBaseUrl } from '@/lib/backendProxy';

export async function GET(req: NextRequest) {
  const targetUrl = `${getBackendBaseUrl()}/v1/backends`;
  try {
    const authHeader = req.headers.get('authorization');
    const response = await fetch(targetUrl, {
      cache: 'no-store',
      headers: authHeader ? { Authorization: authHeader } : undefined,
    });
    const text = await response.text();
    const parsed = text ? JSON.parse(text) : { backends: [] };
    return NextResponse.json(parsed, { status: response.status });
  } catch (error) {
    return NextResponse.json(
      {
        error: {
          type: 'backend_unavailable',
          message: `Failed to fetch backends from ${targetUrl}: ${error instanceof Error ? error.message : String(error)}`,
        },
      },
      { status: 503 }
    );
  }
}
