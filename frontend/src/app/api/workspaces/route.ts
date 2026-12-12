import { NextResponse } from 'next/server';
import { backendFailureResponse, fetchBackend, getBackendBaseUrl, readJsonObject } from '@/lib/backendProxy';

export async function GET(request: Request) {
  const authHeader = request.headers.get('authorization');
  const query = new URL(request.url).search;
  try {
    const response = await fetchBackend(`${getBackendBaseUrl()}/v1/workspaces${query}`, {
      cache: 'no-store',
      headers: authHeader ? { Authorization: authHeader } : undefined,
    });
    const body = await response.json();
    return NextResponse.json(
      response.ok ? { workspaces: body, persistent: true } : body,
      { status: response.status }
    );
  } catch (error) {
    return backendFailureResponse(error);
  }
}

export async function POST(request: Request) {
  const parsed = await readJsonObject(request);
  if (!parsed.ok) return parsed.response;
  const workspace = parsed.body;
  const authHeader = request.headers.get('authorization');
  try {
    const response = await fetchBackend(`${getBackendBaseUrl()}/v1/workspaces`, {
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
  } catch (error) {
    return backendFailureResponse(error);
  }
}
