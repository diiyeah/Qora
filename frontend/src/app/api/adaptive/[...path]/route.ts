import { NextRequest, NextResponse } from 'next/server';
import { getBackendBaseUrl } from '@/lib/backendProxy';

type RouteContext = {
  params: Promise<{ path: string[] }>;
};

async function forwardToBackend(request: NextRequest, context: RouteContext) {
  const { path } = await context.params;
  if (!path || path.length === 0 || path.some((segment) => segment === '..' || segment.includes('://'))) {
    return NextResponse.json(
      { error: { type: 'syntax', line: null, message: 'Invalid adaptive API path.', details: {} } },
      { status: 400 }
    );
  }

  const backendBaseUrl = getBackendBaseUrl();
  const targetUrl = new URL(`${backendBaseUrl}/v1/${path.map(encodeURIComponent).join('/')}`);
  request.nextUrl.searchParams.forEach((value, key) => {
    targetUrl.searchParams.append(key, value);
  });

  const headers: Record<string, string> = {};
  const contentType = request.headers.get('content-type');
  if (contentType) {
    headers['Content-Type'] = contentType;
  }
  const authorization = request.headers.get('authorization');
  if (authorization) {
    headers['Authorization'] = authorization;
  }

  const init: RequestInit = {
    method: request.method,
    headers,
    cache: 'no-store',
  };

  if (request.method !== 'GET' && request.method !== 'HEAD') {
    const bodyText = await request.text();
    if (bodyText) {
      init.body = bodyText;
    }
  }

  try {
    const upstream = await fetch(targetUrl.toString(), init);
    if (upstream.status === 204) {
      return new NextResponse(null, { status: 204 });
    }
    const text = await upstream.text();
    try {
      const json = JSON.parse(text);
      return NextResponse.json(json, { status: upstream.status });
    } catch {
      return new NextResponse(text, { status: upstream.status });
    }
  } catch {
    return NextResponse.json(
      {
        error: {
          type: 'backend_unavailable',
          line: null,
          message: `Could not reach Qora FastAPI backend at ${backendBaseUrl}. Start uvicorn services.api.main:app on port 8000.`,
          details: {},
        },
      },
      { status: 503 }
    );
  }
}

export async function GET(request: NextRequest, context: RouteContext) {
  return forwardToBackend(request, context);
}

export async function POST(request: NextRequest, context: RouteContext) {
  return forwardToBackend(request, context);
}

export async function DELETE(request: NextRequest, context: RouteContext) {
  return forwardToBackend(request, context);
}
