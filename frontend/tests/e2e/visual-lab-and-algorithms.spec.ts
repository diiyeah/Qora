import { test, expect } from '@playwright/test';

const visualExperiments = [
  'Superposition',
  'Measurement Collapse',
  'Bloch Sphere',
  'Entanglement vs Product',
  'Quantum Interference',
  'Gate Transforms',
  'Aer Decoherence',
  'Grover Amplification',
  '3-Qubit QFT',
];

const algorithms = [
  { id: 'bell_state', name: 'Bell-State Preparation' },
  { id: 'quantum_teleportation', name: 'Quantum Teleportation' },
  { id: 'deutsch_jozsa', name: 'Deutsch-Jozsa Algorithm' },
  { id: 'grover_search', name: "Grover's Amplitude Amplification" },
  { id: 'qft', name: 'Quantum Fourier Transform' },
  { id: 'shor_demo', name: 'Shor' },
  { id: 'vqe_demo', name: 'Variational Quantum Eigensolver' },
  { id: 'qaoa_demo', name: 'QAOA' },
];

test.describe('Simulator-backed visual lab and algorithm library', () => {
  test('runs all nine visual experiments and displays simulator-derived Bloch data', async ({ page }) => {
    test.setTimeout(150_000);
    await page.goto('/learning');

    const initialSimulation = page.waitForResponse(
      (response) => response.request().method() === 'POST' && new URL(response.url()).pathname === '/api/simulate'
    );
    await page.getByRole('button', { name: 'Interactive Visual Lab' }).click();
    expect((await initialSimulation).status()).toBe(200);

    const firstQubit = page.getByTestId('bloch-sphere-0');
    await expect(firstQubit).toBeVisible();
    await expect(firstQubit).toHaveAttribute(
      'aria-label',
      /x=1\.00, y=0\.00, z=0\.00, length=1\.00, purity=1\.00/
    );
    await expect(page.getByRole('note')).toContainText('not a quantum device');

    // Superposition already ran on initial mount; clicking its active tab again does not rerun it.
    for (const experiment of visualExperiments.slice(1)) {
      const simulation = page.waitForResponse(
        (response) => response.request().method() === 'POST' && new URL(response.url()).pathname === '/api/simulate'
      );
      await page.getByRole('button', { name: experiment, exact: true }).click();
      expect((await simulation).status(), `${experiment} simulation response`).toBe(200);
      await expect(page.getByText(/Measured Counts \(\d+ shots\)/)).toBeVisible();

      if (experiment === 'Entanglement vs Product') {
        await expect(page.getByTestId('bloch-sphere-0')).toHaveAttribute(
          'aria-label',
          /length=0\.00, purity=0\.50/
        );
        await expect(page.getByTestId('bloch-sphere-1')).toHaveAttribute(
          'aria-label',
          /length=0\.00, purity=0\.50/
        );
      }
      if (experiment === 'Aer Decoherence') {
        await expect(page.getByRole('note')).toContainText('Bloch vectors show ideal circuit states');
      }
    }
  });

  test('loads and simulates all eight algorithm demos with scope notes', async ({ page }) => {
    test.setTimeout(180_000);
    await page.goto('/learning');

    const firstSimulation = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' &&
        new URL(response.url()).pathname.endsWith('/algorithms/bell_state/simulate')
    );
    await page.getByRole('button', { name: 'Algorithm Library (8)' }).click();
    expect((await firstSimulation).status()).toBe(200);
    await expect(page.getByTestId('algorithm-catalog-card')).toHaveCount(8);
    await expect(page.getByRole('note')).toContainText('do not submit jobs to quantum hardware');
    await expect(page.getByText('Step-by-Step State Scrubber')).toBeVisible();

    for (const algorithm of algorithms.slice(1)) {
      const simulation = page.waitForResponse(
        (response) =>
          response.request().method() === 'POST' &&
          new URL(response.url()).pathname.endsWith(`/algorithms/${algorithm.id}/simulate`)
      );
      await page.getByTestId('algorithm-catalog-card').filter({ hasText: algorithm.name }).click();
      expect((await simulation).status(), `${algorithm.id} simulation response`).toBe(200);
      await expect(page.getByRole('heading', { name: algorithm.name, exact: false })).toBeVisible();
      await expect(page.getByText('Step-by-Step State Scrubber')).toBeVisible();
    }
  });
});
