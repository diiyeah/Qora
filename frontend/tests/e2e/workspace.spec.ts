import { test, expect } from '@playwright/test';

const AUTH_TOKEN_KEY = 'qora_auth_token';
const AUTH_USER_KEY = 'qora_auth_username';
const AUTH_ROLE_KEY = 'qora_user_role';
const LEARNER_ID_KEY = 'qora_active_learner';

test.describe('Development Lab Real Browser Workflows', () => {
  test('recovers from an upstream timeout instead of staying on Running', async ({ page }) => {
    await page.route('**/api/simulate', route => route.fulfill({
      status: 504,
      contentType: 'application/json',
      body: JSON.stringify({ error: { type: 'timeout', message: 'The quantum service took too long to respond. Please try again shortly.' } }),
    }));
    await page.goto('/development');
    await page.getByRole('button', { name: 'Run', exact: true }).click();
    await expect(page.getByText('Simulation Error', { exact: true })).toBeVisible();
    await expect(page.getByText('Ready', { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Run', exact: true })).toBeEnabled();
  });

  test('supports starter circuit, drag-drop, undo/redo, Monaco code sync, noise, comparison, QASM export, and saved workspaces', async ({
    page,
    request,
  }) => {
    test.setTimeout(240_000);
    const suffix = Date.now().toString(36);
    const username = `e2e_dev_${suffix}`;
    let learnerId = '';
    let accessToken = '';

    const regRes = await request.post('/api/adaptive/auth/register', {
      data: {
        username,
        display_name: `E2E Dev ${suffix}`,
        password: 'TestPassword123!',
        experience_level: 'beginner',
        role: 'learner',
      },
    });
    expect(regRes.status()).toBe(201);
    const regJson = await regRes.json();
    learnerId = regJson.user.learner_id;
    accessToken = regJson.access_token;

    try {
      await page.addInitScript(
        ({ token, uname, role, lid, tokenKey, userKey, roleKey, lidKey }) => {
          window.localStorage.setItem(tokenKey, token);
          window.localStorage.setItem(userKey, uname);
          window.localStorage.setItem(roleKey, role);
          window.localStorage.setItem(lidKey, lid);
        },
        {
          token: accessToken,
          uname: username,
          role: regJson.user.role,
          lid: learnerId,
          tokenKey: AUTH_TOKEN_KEY,
          userKey: AUTH_USER_KEY,
          roleKey: AUTH_ROLE_KEY,
          lidKey: LEARNER_ID_KEY,
        }
      );

      await page.goto('/development?taskId=task_debug_cnot_order');
      await expect(page.getByText(/Development Lab/).first()).toBeVisible();
      await expect(page.getByText('Active Learning Challenge')).toBeVisible();
      await expect(page.getByText('Debug Gate Order in Bell Circuit')).toBeVisible();

      // Verify Stage 3 expanded Gate Palette items
      for (const gate of ['h', 'sdg', 'tdg', 'p', 'cz', 'ccx']) {
        await expect(page.locator(`[data-gate-palette-item="${gate}"]`)).toBeVisible();
      }

      // Starter circuit gates rendered
      await expect(page.getByRole('button', { name: 'CX gate connecting qubit 0 and target 1' })).toBeVisible();
      await expect(page.getByRole('button', { name: 'H gate on qubit 0' })).toBeVisible();

      // Visual drag-and-drop gate placement
      const sdgPalette = page.locator('[data-gate-palette-item="sdg"]');
      const dropZone = page.getByRole('button', { name: 'Drop zone at layer 2, qubit 1' });
      await sdgPalette.dragTo(dropZone);
      const sdgGate = page.getByRole('button', { name: 'SDG gate on qubit 1' });
      await expect(sdgGate).toBeVisible();

      // Undo and Redo controls + keyboard shortcut
      await page.getByRole('button', { name: 'Undo' }).click();
      await expect(sdgGate).toHaveCount(0);

      await page.getByRole('button', { name: 'Redo' }).click();
      await expect(sdgGate).toBeVisible();

      await page.keyboard.press('Control+z');
      await expect(sdgGate).toHaveCount(0);

      // Switch to Code Editor and inspect/edit Qiskit code in Monaco
      await page.getByRole('button', { name: 'Code Editor' }).click();
      const monacoLines = page.locator('.monaco-editor .view-lines').first();
      await expect(monacoLines).toBeVisible({ timeout: 45_000 });
      await expect(page.locator('.monaco-editor')).toContainText('QuantumCircuit');

      await monacoLines.click();
      await page.keyboard.press('Control+A');
      await page.keyboard.press('Backspace');
      await page.keyboard.insertText(
        [
          'from qiskit import QuantumCircuit',
          'circuit = QuantumCircuit(2, 2)',
          'circuit.h(0)',
          'circuit.cx(0, 1)',
          'circuit.measure([0, 1], [0, 1])',
        ].join('\n')
      );

      // Running directly from the editor must use the new code, not the original debug circuit.
      let analysisRequests = 0;
      page.on('request', request => {
        if (request.url().endsWith('/api/analyze')) analysisRequests += 1;
      });
      const codeSimulation = page.waitForResponse((response) =>
        response.url().endsWith('/api/simulate') && response.request().method() === 'POST'
      );
      await page.getByRole('button', { name: 'Run Code', exact: true }).click();
      const codeResponse = await codeSimulation;
      expect(codeResponse.status()).toBe(200);
      const codeResults = await codeResponse.json();
      expect(codeResults.probabilities['11']).toBeGreaterThan(0.35);
      expect(codeResults.probabilities['01'] || 0).toBe(0);
      expect(codeResults.probabilities['10'] || 0).toBe(0);
      await expect(page.getByText('Circuit Metrics', { exact: true })).toBeVisible();
      expect(analysisRequests).toBe(0);

      // Switch back to Circuit Builder to verify sandbox code-to-circuit sync
      await page.getByRole('button', { name: 'Circuit Builder' }).click();
      const hGate = page.getByRole('button', { name: 'H gate on qubit 0' });
      const cxGate = page.getByRole('button', { name: 'CX gate connecting qubit 0 and target 1' });
      await expect(hGate).toBeVisible({ timeout: 60_000 });
      await expect(cxGate).toBeVisible();

      const hBox = await hGate.boundingBox();
      const cxBox = await cxGate.boundingBox();
      expect(hBox).not.toBeNull();
      expect(cxBox).not.toBeNull();
      expect(hBox!.x).toBeLessThan(cxBox!.x);

      // Run ideal simulation and inspect outputs
      await page.getByRole('button', { name: 'Run', exact: true }).click();
      await expect(page.getByText('Ideal Simulation')).toBeVisible();
      await expect(page.getByText('Circuit Metrics')).toBeVisible();
      await expect(page.getByText(/Measurement Counts \(Shots:/)).toBeVisible();
      await expect(page.getByRole('heading', { name: 'Probabilities' })).toBeVisible();
      await expect(page.getByRole('heading', { name: 'Statevector (Final)' })).toBeVisible();

      // Toggle Noise mode and verify Noise Active + Hellinger fidelity
      const noiseButton = page.getByRole('button', { name: /Noise:/ });
      await noiseButton.click();
      await expect(noiseButton).toHaveText('Noise: ON (1%)');
      await expect(noiseButton).toHaveAttribute('aria-pressed', 'true');
      await page.getByRole('button', { name: 'Run', exact: true }).click();
      await expect(page.getByText('Noise Active (1%)')).toBeVisible();
      await expect(page.getByText(/Hellinger Fidelity:/)).toBeVisible();

      // Restore Noise OFF
      await noiseButton.click();
      await expect(noiseButton).toHaveText('Noise: OFF');

      // Backend comparison: valid local simulator (qbraid_local)
      const compareSelect = page.getByLabel('Compare Backend');
      await compareSelect.selectOption('qbraid_local');
      await page.getByRole('button', { name: 'Run', exact: true }).click();
      await expect(page.getByText(/Backend Comparison \(aer(_simulator)? vs qbraid_local\)/)).toBeVisible();
      await expect(page.getByText(/TVD:/)).toBeVisible();
      await expect(page.getByText(/qbraid_local Counts/)).toBeVisible();

      // Backend comparison: unavailable optional SDK (pennylane_default.qubit) handles error gracefully
      await compareSelect.selectOption('pennylane_default.qubit');
      await page.getByRole('button', { name: 'Run', exact: true }).click();
      await expect(
        page.getByText(
          /Backend Comparison \(aer(_simulator)? vs pennylane_default\.qubit\)|pennylane_default\.qubit:.*not installed/i
        )
      ).toBeVisible();
      await expect(page.getByText(/Measurement Counts \(Shots:/)).toBeVisible();
      await compareSelect.selectOption('');

      // Export OpenQASM 2.0 download + inline preview
      const downloadPromise = page.waitForEvent('download');
      await page.getByRole('button', { name: 'Export QASM' }).click();
      const download = await downloadPromise;
      expect(download.suggestedFilename()).toBe('circuit.qasm');
      await expect(page.getByText('Exported OpenQASM 2.0')).toBeVisible();
      await expect(page.locator('pre').filter({ hasText: 'OPENQASM 2.0;' })).toBeVisible();
      await page.getByRole('button', { name: 'Close', exact: true }).click();

      // Saved Workspaces drawer: save, mutate, reload page, and restore saved workspace
      const wsName = `E2E Bell ${suffix}`;
      await page.getByLabel('Workspace Name').fill(wsName);
      await page.getByRole('button', { name: 'Save', exact: true }).click();
      await expect(page.getByText(`Saved "${wsName}"`)).toBeVisible();
      await expect(page.getByRole('button', { name: new RegExp(wsName) })).toBeVisible();

      // Drop an extra gate to confirm loading workspace restores original circuit
      const tdgPalette = page.locator('[data-gate-palette-item="tdg"]');
      await tdgPalette.dragTo(dropZone);
      const tdgGate = page.getByRole('button', { name: 'TDG gate on qubit 1' });
      await expect(tdgGate).toBeVisible();

      // Reload fresh page and load saved workspace from persistent drawer
      await page.goto('/development');
      const savedCard = page.getByRole('button', { name: new RegExp(wsName) });
      await expect(savedCard).toBeVisible();
      await savedCard.click();
      await expect(page.getByText(`Loaded "${wsName}"`)).toBeVisible();
      await expect(page.getByRole('button', { name: 'H gate on qubit 0' })).toBeVisible();
      await expect(
        page.getByRole('button', { name: 'CX gate connecting qubit 0 and target 1' })
      ).toBeVisible();
      await expect(tdgGate).toHaveCount(0);
    } finally {
      if (learnerId && accessToken) {
        await request
          .delete(`/api/adaptive/learners/${encodeURIComponent(learnerId)}`, {
            headers: { Authorization: `Bearer ${accessToken}` },
          })
          .catch(() => {});
      }
    }
  });

  test('executes Verified Repair preview, reject preservation, apply+run, and disables Apply on unverified GHZ starter', async ({
    page,
  }) => {
    await page.goto('/development?taskId=task_debug_cnot_order');
    await expect(page.getByText('Debug Gate Order in Bell Circuit')).toBeVisible();

    const cxGate = page.getByRole('button', { name: 'CX gate connecting qubit 0 and target 1' });
    const hGate = page.getByRole('button', { name: 'H gate on qubit 0' });
    await expect(cxGate).toBeVisible();
    await expect(hGate).toBeVisible();

    const initialCxBox = await cxGate.boundingBox();
    const initialHBox = await hGate.boundingBox();
    expect(initialCxBox).not.toBeNull();
    expect(initialHBox).not.toBeNull();
    expect(initialCxBox!.x).toBeLessThan(initialHBox!.x);

    // Run Verify & Repair
    await page.getByRole('button', { name: 'Verify & Repair' }).click();
    const preview = page.getByTestId('verified-repair-preview');
    await expect(preview).toBeVisible({ timeout: 30_000 });
    await expect(preview).toContainText('Verified Proposal');
    await expect(preview).toContainText('repaired_and_verified');
    await expect(preview).toContainText('Fidelity:');
    await expect(preview).toContainText('TVD:');
    await expect(preview).toContainText('[PASS]');
    await expect(preview.getByRole('button', { name: 'Apply Verified Repair' })).toBeEnabled();

    // Reject preserves starter circuit untouched
    await preview.getByRole('button', { name: 'Reject' }).click();
    await expect(preview).toHaveCount(0);
    const afterRejectCxBox = await cxGate.boundingBox();
    const afterRejectHBox = await hGate.boundingBox();
    expect(afterRejectCxBox!.x).toBeLessThan(afterRejectHBox!.x);

    // Trigger Verify & Repair again and Apply Verified Repair
    await page.getByRole('button', { name: 'Verify & Repair' }).click();
    await expect(preview).toBeVisible({ timeout: 30_000 });
    await preview.getByRole('button', { name: 'Apply Verified Repair' }).click();
    await expect(page.getByText('Applied verified circuit repair.')).toBeVisible();

    const repairedHBox = await hGate.boundingBox();
    const repairedCxBox = await cxGate.boundingBox();
    expect(repairedHBox!.x).toBeLessThan(repairedCxBox!.x);

    // Simulate repaired circuit cleanly
    await page.getByRole('button', { name: 'Run', exact: true }).click();
    await expect(page.getByText(/Measurement Counts \(Shots:/)).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Statevector (Final)' })).toBeVisible();

    // Unverified GHZ empty starter keeps Apply Verified Repair disabled
    await page.goto('/development?taskId=task_ghz_3_qubit');
    await expect(page.getByText('Construct a 3-Qubit GHZ State')).toBeVisible();
    await page.getByRole('button', { name: 'Verify & Repair' }).click();
    await expect(preview).toBeVisible({ timeout: 30_000 });
    await expect(preview).toContainText('Unverified — Cannot Apply');
    await expect(preview).toContainText('no_verified_repair_found');
    await expect(preview).toContainText('[FAIL]');
    await expect(preview.getByRole('button', { name: 'Apply Verified Repair' })).toBeDisabled();
  });
});
