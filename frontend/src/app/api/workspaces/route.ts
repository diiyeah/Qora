import { NextResponse } from 'next/server';
import { getBackendBaseUrl, readJsonObject } from '@/lib/backendProxy';

function unavailableResponse() {
  return NextResponse.json(
    { error: { type: 'backend_unavailable', message: 'Could not reach the workspace service. Please try again.' } },
    { status: 503 }
  );
}

export async function GET(request: Request) {
  const authHeader = request.headers.get('authorization');
  const query = new URL(request.url).search;
  try {
    const response = await fetch(`${getBackendBaseUrl()}/v1/workspaces${query}`, {
      cache: 'no-store',
      headers: authHeader ? { Authorization: authHeader } : undefined,
    });
    const body = await response.json();
    return NextResponse.json(
      response.ok ? { workspaces: body, persistent: true } : body,
      { status: response.status }
    );
  } catch {
    return unavailableResponse();
  }
}

export async function POST(request: Request) {
  const parsed = await readJsonObject(request);
  if (!parsed.ok) return parsed.response;
  const workspace = parsed.body;
  const authHeader = request.headers.get('authorization');
  try {
    const response = await fetch(`${getBackendBaseUrl()}/v1/workspaces`, {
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
      cache: 'no-store',
    });
    const body = await response.json();
    return NextResponse.json(
      response.ok ? { success: true, workspace: body, persistent: true } : body,
      { status: response.status }
    );
  } catch {
    return unavailableResponse();
  }
}
