import { NextResponse } from 'next/server';

const BACKEND_URL = (process.env.QORA_API_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const fallbackWorkspaces: Record<string, unknown>[] = [];

export async function GET(request: Request) {
  const authHeader = request.headers.get('authorization');
  const reqUrl = new URL(request.url);
  const queryString = reqUrl.search ? reqUrl.search : '';
  try {
    const res = await fetch(`${BACKEND_URL}/v1/workspaces${queryString}`, {
      cache: 'no-store',
      headers: authHeader ? { Authorization: authHeader } : undefined,
    });
    if (res.ok) {
      const workspaces = await res.json();
      return NextResponse.json({ workspaces, persistent: true });
    }
    if (res.status === 401 || res.status === 403) {
      const errBody = await res.json().catch(() => ({ error: { message: 'Unauthorized' } }));
      return NextResponse.json(errBody, { status: res.status });
    }
  } catch {
    // Fallback to in-memory workspaces when FastAPI backend is not running
  }
  return NextResponse.json({ workspaces: fallbackWorkspaces, persistent: false });
}

export async function POST(request: Request) {
  const authHeader = request.headers.get('authorization');
  try {
    const workspace = await request.json();
    try {
      const res = await fetch(`${BACKEND_URL}/v1/workspaces`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(authHeader ? { Authorization: authHeader } : {}),
        },
        body: JSON.stringify({
          name: workspace.name || 'Untitled Workspace',
          learner_id: workspace.learner_id || null,
          circuit_schema: workspace.schema || workspace.circuit_schema || {},
          code: workspace.code || '',
          selected_backend: workspace.selectedBackend || workspace.selected_backend || 'aer',
        }),
      });
      if (res.ok) {
        const saved = await res.json();
        return NextResponse.json({ success: true, workspace: saved, persistent: true });
      }
      if (res.status === 401 || res.status === 403 || res.status === 422) {
        const errBody = await res.json().catch(() => ({ error: { message: 'Request rejected' } }));
        return NextResponse.json(errBody, { status: res.status });
      }
    } catch {
      // Fallback when FastAPI is unavailable
    }

    const record = {
      ...workspace,
      id: Date.now().toString(),
    };
    fallbackWorkspaces.push(record);
    return NextResponse.json({ success: true, workspace: record, persistent: false });
  } catch {
    return NextResponse.json({ error: 'Failed to save workspace' }, { status: 400 });
  }
}
