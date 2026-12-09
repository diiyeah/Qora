import { test, expect } from '@playwright/test';

const AUTH_TOKEN_KEY = 'qora_auth_token';
const LEARNER_ID_KEY = 'qora_active_learner';

test.describe('Adaptive Learning, Structured Lessons, Auth & Ownership E2E', () => {
  test('supports demo-learner workflow, structured lesson quiz, and reload persistence', async ({
    page,
  }) => {
    await page.goto('/learning');

    const learnerSelect = page.getByLabel('Select Learner');
    await expect(learnerSelect).toBeVisible();
    await expect(learnerSelect).toHaveValue('demo-learner');

    // Navigate to Structured Lessons and complete Lesson 1 quiz + practice completion
    await page.getByRole('button', { name: /Structured Lessons/i }).click();
    const lesson1Btn = page.getByRole('button', {
      name: /1\. Qubits, Basis States & Wire Ordering/,
    });
    await expect(lesson1Btn).toBeVisible();
    await lesson1Btn.click();

    await expect(
      page.getByRole('heading', { name: '1. Qubits, Basis States & Wire Ordering' })
    ).toBeVisible();

    await page.getByRole('button', { name: '5. Knowledge Check' }).click();
    await page.locator('input[name="q_qubits_1"]').nth(1).check();
    await page.locator('input[name="q_qubits_2"]').nth(1).check();

    await page.getByRole('button', { name: 'Submit Knowledge Check' }).click();
    await expect(page.getByText('Quiz Score: 100%')).toBeVisible();

    // Proceeding to Practice Challenge records the practice stage, completing the lesson
    await page.getByRole('button', { name: 'Proceed to Practice Challenge' }).click();
    await expect(lesson1Btn).toContainText('Completed');

    // Navigate to Lesson 2 cleanly
    const lesson2Btn = page.getByRole('button', {
      name: /2\. Quantum Superposition & the Hadamard Gate/,
    });
    await lesson2Btn.click();
    await expect(
      page.getByRole('heading', { name: '2. Quantum Superposition & the Hadamard Gate' })
    ).toBeVisible();

    // Reload page and confirm Lesson 1 completion persisted in SQLite
    await page.reload();
    await expect(page.getByLabel('Select Learner')).toHaveValue('demo-learner');
    await page.getByRole('button', { name: /Structured Lessons/i }).click();
    await expect(
      page.getByRole('button', { name: /1\. Qubits, Basis States & Wire Ordering/ })
    ).toContainText('Completed');
  });

  test('enforces instructor invite rejection, real signup/login, progressive hints, sandbox AST safety, challenge mastery persistence, and ownership API checks', async ({
    page,
    request,
  }) => {
    test.setTimeout(150_000);
    const suffix = Date.now().toString(36);
    const aliceUsername = `e2e_alice_${suffix}`;
    const bobUsername = `e2e_bob_${suffix}`;
    let aliceId = '';
    let aliceToken = '';
    let bobId = '';
    let bobToken = '';

    try {
      // 1. Signup validation: unauthorized instructor invite code must be rejected (403)
      await page.goto('/auth/signup');
      await expect(page.getByRole('heading', { name: 'Create QORA Account' })).toBeVisible();

      const formSelects = page.locator('form select');
      await formSelects.nth(1).selectOption('instructor');
      await page.getByPlaceholder('qora_inst_...').fill('invalid-e2e-invite-code');
      await page.getByPlaceholder('alice-q').fill(`e2e_badinst_${suffix}`);
      await page.getByPlaceholder('Alice Quantum').fill('Unauthorized Inst');
      await page.getByPlaceholder('••••••••').fill('TestPassword123!');
      await page.getByRole('button', { name: 'Sign Up' }).click();

      await expect(page.locator('.text-error')).toContainText(/invite|instructor|403|denied/i);

      // 2. Register real learner account via UI
      await formSelects.nth(1).selectOption('learner');
      await page.getByPlaceholder('alice-q').fill(aliceUsername);
      await page.getByPlaceholder('Alice Quantum').fill(`E2E Alice ${suffix}`);
      await page.getByPlaceholder('••••••••').fill('TestPassword123!');
      await page.getByRole('button', { name: 'Sign Up' }).click();

      await page.waitForURL('**/learning');
      await expect(page.getByText(`@${aliceUsername}`)).toBeVisible();

      const sessionData = await page.evaluate(
        ({ tokenKey, lidKey }) => ({
          token: window.localStorage.getItem(tokenKey),
          learnerId: window.localStorage.getItem(lidKey),
        }),
        { tokenKey: AUTH_TOKEN_KEY, lidKey: LEARNER_ID_KEY }
      );
      expect(sessionData.token).toBeTruthy();
      expect(sessionData.learnerId).toBeTruthy();
      aliceToken = sessionData.token!;
      aliceId = sessionData.learnerId!;

      // 3. Sign out and log back in via /auth/login
      await page.getByRole('button', { name: 'Sign out' }).click();
      await expect(page.getByRole('link', { name: 'Sign in' })).toBeVisible();

      await page.getByRole('link', { name: 'Sign in' }).click();
      await page.waitForURL('**/auth/login');
      await page.getByPlaceholder('alice-q or user@example.com').fill(aliceUsername);
      await page.getByPlaceholder('••••••••').fill('TestPassword123!');
      await page.getByRole('button', { name: 'Sign In' }).click();

      await page.waitForURL('**/learning');
      await expect(page.getByText(`@${aliceUsername}`)).toBeVisible();

      // Refresh captured token after re-login (sign out revokes the signup token on the server)
      const refreshedToken = await page.evaluate(
        (tokenKey) => window.localStorage.getItem(tokenKey),
        AUTH_TOKEN_KEY
      );
      expect(refreshedToken).toBeTruthy();
      aliceToken = refreshedToken!;

      // 4. Select challenge and verify progressive hints (1 -> 3) + gated solution unlock
      const xGateTaskBtn = page.getByRole('button', {
        name: /Prepare Computational Basis \|1>\s+qubits_and_states/,
      });
      await expect(xGateTaskBtn).toBeVisible();
      await xGateTaskBtn.click();
      await expect(
        page.getByRole('heading', { name: 'Prepare Computational Basis |1>' })
      ).toBeVisible();

      await page.getByRole('button', { name: /Request Hint \(0\/3\)/ }).click();
      await expect(page.getByText(/^Level 1:/)).toBeVisible();

      await page.getByRole('button', { name: /Request Hint \(1\/3\)/ }).click();
      await expect(page.getByText(/^Level 2:/)).toBeVisible();

      // Solution stays locked before all 3 hints are requested
      await page.getByRole('button', { name: 'Solution', exact: true }).click();
      await expect(page.getByText('Solution Locked')).toBeVisible();

      await page.getByRole('button', { name: /Request Hint \(2\/3\)/ }).click();
      await expect(page.getByText(/^Level 3:/)).toBeVisible();

      await page.getByRole('button', { name: 'Solution', exact: true }).click();
      await expect(page.getByText('Verified Solution Unlocked')).toBeVisible();

      // 5. Switch to Qiskit Code Sandbox -> test 422 sandbox rejection -> passing submission
      await page.getByRole('button', { name: 'Qiskit Code Sandbox' }).click();
      const monacoLines = page.locator('.monaco-editor .view-lines').first();
      await expect(monacoLines).toBeVisible({ timeout: 45_000 });

      await monacoLines.click();
      await page.keyboard.press('Control+A');
      await page.keyboard.press('Backspace');
      await page.keyboard.insertText(
        [
          'import os',
          'circuit = QuantumCircuit(1, 1)',
          'circuit.x(0)',
          'circuit.measure(0, 0)',
        ].join('\n')
      );

      await page.getByRole('button', { name: 'Run Code & Update Mastery' }).click();
      await expect(page.locator('.text-error').first()).toContainText(
        /Module 'os'|not permitted|sandbox/i
      );

      await monacoLines.click();
      await page.keyboard.press('Control+A');
      await page.keyboard.press('Backspace');
      await page.keyboard.insertText(
        [
          'from qiskit import QuantumCircuit',
          'circuit = QuantumCircuit(1, 1)',
          'circuit.x(0)',
          'circuit.measure(0, 0)',
        ].join('\n')
      );

      await page.getByRole('button', { name: 'Run Code & Update Mastery' }).click();
      await expect(page.getByText(/Passed \(Score 100%\)/)).toBeVisible({ timeout: 60_000 });

      // 6. Reload /learning and confirm session + attempt mastery persisted
      await page.reload();
      await expect(page.getByText(`@${aliceUsername}`)).toBeVisible();
      await page.getByRole('button', { name: /Attempts \(1\)/ }).click();
      await expect(page.getByText('PASS (100%)')).toBeVisible();

      // 7. Strict 401/403 learner ownership checks against a second user
      const bobReg = await request.post('/api/adaptive/auth/register', {
        data: {
          username: bobUsername,
          display_name: `E2E Bob ${suffix}`,
          password: 'TestPassword123!',
          experience_level: 'beginner',
          role: 'learner',
        },
      });
      expect(bobReg.status()).toBe(201);
      const bobJson = await bobReg.json();
      bobId = bobJson.user.learner_id;
      bobToken = bobJson.access_token;

      // Unauthenticated access to private learner rejected (401)
      const unauthGet = await request.get(`/api/adaptive/learners/${encodeURIComponent(aliceId)}`);
      expect(unauthGet.status()).toBe(401);

      // Cross-learner read rejected (403)
      const crossRead = await request.get(
        `/api/adaptive/learners/${encodeURIComponent(bobId)}/analytics`,
        { headers: { Authorization: `Bearer ${aliceToken}` } }
      );
      expect(crossRead.status()).toBe(403);

      // Cross-learner attempt submission rejected (403)
      const crossWrite = await request.post(
        `/api/adaptive/learners/${encodeURIComponent(bobId)}/attempts`,
        {
          headers: { Authorization: `Bearer ${aliceToken}` },
          data: {
            task_id: 'task_bit_flip_x',
            submission_type: 'circuit',
            circuit: {
              num_qubits: 1,
              num_clbits: 1,
              gates: [{ name: 'x', qubits: [0], params: [], layer: 0 }],
              measurements: [{ qubit: 0, clbit: 0 }],
              metadata: { framework: 'qiskit' },
            },
          },
        }
      );
      expect(crossWrite.status()).toBe(403);

      // Learner cannot access instructor cohort analytics (403)
      const instForbidden = await request.get('/api/adaptive/instructor/analytics', {
        headers: { Authorization: `Bearer ${aliceToken}` },
      });
      expect(instForbidden.status()).toBe(403);
    } finally {
      if (aliceId && aliceToken) {
        await request.delete(`/api/adaptive/learners/${encodeURIComponent(aliceId)}`, {
          headers: { Authorization: `Bearer ${aliceToken}` },
        });
      }
      if (bobId && bobToken) {
        await request.delete(`/api/adaptive/learners/${encodeURIComponent(bobId)}`, {
          headers: { Authorization: `Bearer ${bobToken}` },
        });
      }
    }
  });
});
