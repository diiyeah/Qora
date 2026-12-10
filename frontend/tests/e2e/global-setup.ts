import { execFile, spawn, type ChildProcess } from 'node:child_process';
import { createConnection } from 'node:net';
import path from 'node:path';

const repoRoot = path.resolve(__dirname, '../../..');
const frontendRoot = path.join(repoRoot, 'frontend');
const baseURL = process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:3000';
const apiURL = (process.env.QORA_API_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const frontendAddress = new URL(baseURL);
const apiAddress = new URL(apiURL);
const frontendPort = frontendAddress.port || '80';
const apiPort = apiAddress.port || '80';
const serverPorts = new Set([Number(frontendPort), Number(apiPort)]);
const pythonBin =
  process.platform === 'win32'
    ? path.join(repoRoot, '.venv', 'Scripts', 'python.exe')
    : path.join(repoRoot, '.venv', 'bin', 'python');
const e2eDbPath = path.join(repoRoot, 'data', 'qora_e2e.db');
const debugServers = process.env.QORA_E2E_DEBUG_SERVERS === '1';

const delay = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function launch(command: string, args: string[], cwd: string, env: NodeJS.ProcessEnv): ChildProcess {
  const child = spawn(command, args, {
    cwd,
    env,
    stdio: 'inherit',
    windowsHide: true,
    detached: process.platform !== 'win32',
  });
  child.on('error', () => {});
  return child;
}

async function waitForServer(child: ChildProcess, url: string, label: string): Promise<void> {
  const deadline = Date.now() + 120_000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null || child.signalCode !== null) {
      throw new Error(`${label} exited before becoming ready (code ${child.exitCode ?? child.signalCode}).`);
    }
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(1_000) });
      if (response.ok) return;
    } catch {
      // The server is still starting.
    }
    await delay(250);
  }
  throw new Error(`${label} did not become ready at ${url} within 120 seconds.`);
}

async function assertServerIsFree(url: string, label: string): Promise<void> {
  const target = new URL(url);
  const portOpen = await new Promise<boolean>((resolve) => {
    const socket = createConnection({ host: target.hostname, port: Number(target.port) });
    const timer = setTimeout(() => finish(false), 750);
    const finish = (open: boolean) => {
      clearTimeout(timer);
      socket.destroy();
      resolve(open);
    };
    socket.once('connect', () => finish(true));
    socket.once('error', () => finish(false));
  });
  if (portOpen) throw new Error(`${label} is already running at ${url}; stop it before starting the E2E suite.`);
}

async function stopWindowsProcess(pid: number): Promise<void> {
  if (debugServers) console.log(`Stopping E2E process ${pid}.`);
  await new Promise<void>((resolve) => {
    execFile(
      'powershell.exe',
      [
        '-NoProfile',
        '-NonInteractive',
        '-Command',
        `Stop-Process -Id ${pid} -Force -ErrorAction SilentlyContinue`,
      ],
      { windowsHide: true },
      () => resolve(),
    );
  });
}

async function getE2EListenerPids(): Promise<number[]> {
  const output = await new Promise<string>((resolve) => {
    execFile('netstat.exe', ['-ano'], { windowsHide: true }, (_error, stdout) => resolve(stdout));
  });
  const pids = new Set<number>();
  for (const line of output.split(/\r?\n/)) {
    const match = line.match(/:(\d+)\s+\S+\s+LISTENING\s+(\d+)\s*$/);
    if (match && serverPorts.has(Number(match[1]))) pids.add(Number(match[2]));
  }
  return [...pids];
}

async function stopWindowsProcesses(pids: number[]): Promise<void> {
  const safePids = [...new Set(pids)].filter((pid) => Number.isSafeInteger(pid) && pid > 0);
  if (debugServers) console.log(`Stopping E2E listener PIDs: ${safePids.join(', ') || '(none)'}.`);
  if (safePids.length === 0) return;
  await new Promise<void>((resolve) => {
    execFile(
      'powershell.exe',
      [
        '-NoProfile',
        '-NonInteractive',
        '-Command',
        `Stop-Process -Id ${safePids.join(',')} -Force -ErrorAction SilentlyContinue`,
      ],
      { windowsHide: true },
      () => resolve(),
    );
  });
}

async function stop(child: ChildProcess): Promise<void> {
  if (child.exitCode !== null || child.signalCode !== null) return;

  const waitForExit = (timeoutMs: number) =>
    new Promise<boolean>((resolve) => {
      if (child.exitCode !== null || child.signalCode !== null) {
        resolve(true);
        return;
      }
      const finish = (didExit: boolean) => {
        clearTimeout(timer);
        child.off('exit', onExit);
        resolve(didExit);
      };
      const onExit = () => finish(true);
      const timer = setTimeout(() => finish(false), timeoutMs);
      child.once('exit', onExit);
    });

  if (process.platform === 'win32' && child.pid) {
    await stopWindowsProcess(child.pid);
  } else if (child.pid) {
    try {
      process.kill(-child.pid, 'SIGTERM');
    } catch {
      child.kill();
    }
  }
  if (!(await waitForExit(5_000))) {
    if (process.platform === 'win32' && child.pid) {
      await stopWindowsProcess(child.pid);
    } else if (child.pid) {
      try {
        process.kill(-child.pid, 'SIGKILL');
      } catch {
        child.kill('SIGKILL');
      }
    }
    await waitForExit(2_000);
  }
}

export default async function globalSetup() {
  const children: ChildProcess[] = [];
  const ownedServerPids = new Set<number>();
  try {
    await Promise.all([
      assertServerIsFree(`${apiURL}/v1/health`, 'Qora API'),
      assertServerIsFree(baseURL, 'Next.js'),
    ]);

    const api = launch(
      pythonBin,
      ['-m', 'uvicorn', 'services.api.main:app', '--host', apiAddress.hostname, '--port', apiPort],
      repoRoot,
      {
        ...process.env,
        QORA_API_URL: apiURL,
        QORA_DB_PATH: process.env.QORA_DB_PATH || e2eDbPath,
        QORA_STRICT_AUTH: process.env.QORA_STRICT_AUTH || 'true',
        QORA_ALLOW_DEMO_LEARNER: process.env.QORA_ALLOW_DEMO_LEARNER || 'true',
      },
    );
    children.push(api);
    await waitForServer(api, `${apiURL}/v1/health`, 'Qora API');
    if (process.platform === 'win32') {
      const pids = await getE2EListenerPids();
      if (debugServers) console.log(`Captured E2E API listener PIDs: ${pids.join(', ') || '(none)'}.`);
      for (const pid of pids) ownedServerPids.add(pid);
    }

    const frontend = launch(
      process.execPath,
      [path.join(frontendRoot, 'node_modules', 'next', 'dist', 'bin', 'next'), 'start', '-H', frontendAddress.hostname, '-p', frontendPort],
      frontendRoot,
      { ...process.env, QORA_API_URL: apiURL },
    );
    children.push(frontend);
    await waitForServer(frontend, baseURL, 'Next.js');
    if (process.platform === 'win32') {
      const pids = await getE2EListenerPids();
      if (debugServers) console.log(`Captured E2E server listener PIDs: ${pids.join(', ') || '(none)'}.`);
      for (const pid of pids) ownedServerPids.add(pid);
    }
  } catch (error) {
    await Promise.all(children.reverse().map(stop));
    if (process.platform === 'win32') await stopWindowsProcesses([...ownedServerPids]);
    throw error;
  }

  return async () => {
    if (debugServers) console.log('Stopping Playwright E2E servers.');
    await Promise.all(children.reverse().map(stop));
    if (process.platform === 'win32') await stopWindowsProcesses([...ownedServerPids]);
  };
}
