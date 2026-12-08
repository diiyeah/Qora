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

## 3. Tested Attack Vectors
Verified in `tests/test_sandbox_security.py`:
- Disallowed imports and dynamic execution (`os`, `subprocess`, `eval`, `exec`, `__import__`)
- Environment secret stripping
- Wall-clock timeout enforcement and process-tree cleanup
- Allowed Qiskit math, `print`, and string comments

## 4. Residual Risks & Production Recommendations
- **Python AST + OS limits are defense-in-depth, not a hypervisor.** Pure-Python sandbox escapes or C-extension side effects cannot be ruled out 100% in-process.
- **Production Recommendation**: Run untrusted code execution inside ephemeral, network-isolated Docker/gVisor/Firecracker containers with read-only rootfs and strict cgroup CPU/memory/PID quotas.
