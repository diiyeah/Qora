import { test, expect } from '@playwright/test';

test('API routes return structured client errors for invalid JSON bodies', async ({ request }) => {
  for (const endpoint of ['simulate', 'convert', 'analyze', 'execute-code', 'workspaces']) {
    for (const data of ['{', 'null', '[]']) {
      const response = await request.post(`/api/${endpoint}`, {
        data,
        headers: { 'Content-Type': 'application/json' },
      });
      expect(response.status(), `${endpoint} with body ${data}`).toBe(400);
      const result = await response.json();
      expect(result.error.type).toBe('syntax');
      expect(result.error.message).toContain('JSON object');
    }
  }
});

test('workspace proxy preserves authentication failures instead of reporting a successful save', async ({ request }) => {
  const response = await request.post('/api/workspaces', {
    headers: { Authorization: 'Bearer invalid-session-token' },
    data: {
      name: 'Rejected workspace',
      learner_id: 'another-learner',
      circuit_schema: { num_qubits: 1, num_clbits: 1, gates: [], measurements: [] },
    },
  });
  expect(response.status()).toBe(401);
  const result = await response.json();
  expect(result.error).toBeTruthy();
  expect(result.success).toBeUndefined();
  expect(JSON.stringify(result)).not.toContain('invalid-session-token');
});
