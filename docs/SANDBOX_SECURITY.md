# QORA Sandbox Security Model

## 1. Threat Model
QORA executes user-submitted Python/Qiskit code in `services/api/sandbox/execute.py`. Untrusted code may attempt:
- Arbitrary module imports (`os`, `subprocess`, `sys`, `socket`, `ctypes`)
- Dynamic code execution (`eval`, `exec`, `compile`, `__import__`)
- Filesystem or environment-variable access
- Infinite loops, excessive CPU, or memory exhaustion
- Forking / spawning surviving child processes
- Large stdout/stderr flooding

## 2. Implemented Controls
1. **Static AST Allowlist (`services/api/sandbox/execute.py`)**:
   - Rejects disallowed imports, `eval`/`exec`/`compile`/`open`/`__import__`, dunder attribute access, and non-whitelisted calls before any subprocess is spawned.
2. **Environment Sanitization**:
   - Strips host environment variables and secrets (`QORA_JWT_SECRET`, API keys, etc.) from the child process environment.
3. **OS-Level Process & Resource Isolation**:
   - **Windows**: Job Object (`ActiveProcessLimit = 2` for venv shim + child Python, `1` otherwise; `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), `CREATE_NEW_PROCESS_GROUP`, and `taskkill /T /F` process-tree cleanup on timeout.
   - **Linux**: `RLIMIT_CPU`, `RLIMIT_AS` / memory limits, and process-group `SIGKILL` cleanup on timeout.
4. **Wall-Clock Timeout & Temp Directory Cleanup**:
   - Enforces wall-clock timeout (classified as `timeout`, distinct from `sandbox_violation`), caps output size, and cleans up temporary working directories in `finally`.
5. **Optional Ephemeral Docker Runtime (`QORA_SANDBOX_MODE=docker`)**:
   - Builds each execution as a one-shot container with a read-only root filesystem and source mount, no network, no Linux capabilities, `no-new-privileges`, a non-root UID, cgroup memory/CPU/PID limits, and a small writable `/tmp`. The host timeout forcibly removes the container. Build the runtime with `docker build -f services/api/sandbox/Dockerfile -t qora-sandbox:latest .`.
   - `QORA_SANDBOX_DOCKER_RUNTIME=runsc` may select gVisor when `runsc` is installed and configured in the Docker daemon. It is not enabled automatically.

## 3. Tested Attack Vectors
Verified in `tests/test_sandbox_security.py`:
- Disallowed imports and dynamic execution (`os`, `subprocess`, `eval`, `exec`, `__import__`)
- Environment secret stripping
- Wall-clock timeout enforcement and process-tree cleanup
- Allowed Qiskit math, `print`, and string comments

## 4. Residual Risks & Production Recommendations
- **Local mode remains the default.** Set `QORA_SANDBOX_MODE=docker` only when the API host has access to a trusted Docker daemon and the sandbox image is built. The API container in the supplied Compose stack does not mount the Docker socket, by design; Compose therefore continues to use the OS-limited local runner until a separately managed sandbox worker is deployed.
- **Docker shares the host kernel and is not a hypervisor.** The optional `runsc` runtime can add gVisor isolation when installed, but has not been exercised in this repository's CI. Firecracker and dedicated sandbox-worker deployment are not implemented.
- **AST + OS limits are defense-in-depth, not a guarantee against every escape.** Native C-extension behavior and kernel/container vulnerabilities remain relevant. Review quotas and runtime configuration for the actual deployment host.
