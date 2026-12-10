"""Defense-in-depth Qiskit code sandbox: AST allowlisting, isolated subprocess, OS resource limits, and safe temp dirs."""

import ast
from dataclasses import dataclass
import importlib
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import tempfile
from typing import Any, cast

from services.api.errors import PlatformError

ALLOWED_IMPORT_MODULES: frozenset[str] = frozenset(
    {
        "math",
        "cmath",
        "numpy",
        "qiskit",
        "qiskit.circuit",
    }
)

ALLOWED_FROM_SYMBOLS: dict[str, frozenset[str]] = {
    "qiskit": frozenset({"QuantumCircuit", "QuantumRegister", "ClassicalRegister"}),
    "qiskit.circuit": frozenset({"QuantumCircuit", "QuantumRegister", "ClassicalRegister"}),
}

ALLOWED_BUILTIN_CALLS: frozenset[str] = frozenset(
    {
        "abs",
        "all",
        "any",
        "bool",
        "ClassicalRegister",
        "dict",
        "enumerate",
        "filter",
        "float",
        "int",
        "len",
        "list",
        "map",
        "max",
        "min",
        "print",
        "QuantumCircuit",
        "QuantumRegister",
        "range",
        "reversed",
        "round",
        "set",
        "sorted",
        "str",
        "sum",
        "tuple",
        "zip",
    }
)

FORBIDDEN_NAMES: frozenset[str] = frozenset(
    {
        "__builtins__",
        "__import__",
        "__loader__",
        "__name__",
        "__package__",
        "__spec__",
        "breakpoint",
        "builtins",
        "compile",
        "ctypes",
        "delattr",
        "dir",
        "eval",
        "exec",
        "exit",
        "getattr",
        "globals",
        "hasattr",
        "http",
        "importlib",
        "input",
        "locals",
        "marshal",
        "memoryview",
        "multiprocessing",
        "object",
        "open",
        "os",
        "pathlib",
        "pickle",
        "pty",
        "quit",
        "requests",
        "setattr",
        "shutil",
        "socket",
        "subprocess",
        "sys",
        "tempfile",
        "threading",
        "type",
        "urllib",
        "vars",
    }
)

FORBIDDEN_ATTRS: frozenset[str] = frozenset(
    {
        "chmod",
        "chown",
        "dump",
        "dumps",
        "eval",
        "exec",
        "fork",
        "from_qasm_file",
        "load",
        "loads",
        "mkdir",
        "open",
        "popen",
        "qasm",
        "read",
        "read_bytes",
        "read_text",
        "remove",
        "rmdir",
        "spawn",
        "system",
        "unlink",
        "write",
        "write_bytes",
        "write_text",
    }
)

DISALLOWED_AST_NODES: tuple[type[ast.AST], ...] = (
    ast.AsyncFunctionDef,
    ast.AsyncWith,
    ast.Await,
    ast.ClassDef,
    ast.Delete,
    ast.Global,
    ast.Nonlocal,
    ast.With,
    ast.Yield,
    ast.YieldFrom,
)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        return val if val > 0 else default
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
        return val if val > 0.0 else default
    except ValueError:
        return default


@dataclass(frozen=True)
class SandboxLimits:
    """Configurable resource and static AST bounds for sandboxed code execution."""

    timeout_seconds: float = 45.0
    max_cpu_seconds: int = 25
    max_memory_mb: int = 2048
    max_code_bytes: int = 65_536
    max_ast_nodes: int = 2_500
    max_output_bytes: int = 65_536
    max_qubits: int = 16
    max_operations: int = 500


def get_default_sandbox_limits() -> SandboxLimits:
    return SandboxLimits(
        timeout_seconds=_env_float("QORA_SANDBOX_TIMEOUT_SECONDS", 45.0),
        max_cpu_seconds=_env_int("QORA_SANDBOX_MAX_CPU_SECONDS", 25),
        max_memory_mb=_env_int("QORA_SANDBOX_MAX_MEMORY_MB", 2048),
        max_code_bytes=_env_int("QORA_SANDBOX_MAX_CODE_BYTES", 65_536),
        max_ast_nodes=_env_int("QORA_SANDBOX_MAX_AST_NODES", 2_500),
        max_output_bytes=_env_int("QORA_SANDBOX_MAX_OUTPUT_BYTES", 65_536),
        max_qubits=_env_int("QORA_SANDBOX_MAX_QUBITS", 16),
        max_operations=_env_int("QORA_SANDBOX_MAX_OPERATIONS", 500),
    )


def _const_int(node: ast.AST) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return int(node.value)
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
        and isinstance(node.operand.value, int)
    ):
        return -int(node.operand.value)
    return None


def validate_sandbox_ast(code: str, *, limits: SandboxLimits | None = None) -> ast.Module:
    """Validate untrusted user code using strict AST import/call allowlists and pre-execution resource guards."""
    cfg = limits or get_default_sandbox_limits()
    if not isinstance(code, str) or not code.strip():
        raise PlatformError("syntax", "Provide non-empty Qiskit Python code to execute.")

    code_bytes = len(code.encode("utf-8"))
    if code_bytes > cfg.max_code_bytes:
        raise PlatformError(
            "sandbox_violation",
            f"Code size ({code_bytes} bytes) exceeds limit of {cfg.max_code_bytes} bytes.",
        )

    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        raise PlatformError("syntax", str(exc.msg), line=exc.lineno) from exc

    all_nodes = list(ast.walk(tree))
    if len(all_nodes) > cfg.max_ast_nodes:
        raise PlatformError(
            "sandbox_violation",
            f"Code complexity ({len(all_nodes)} AST nodes) exceeds limit of {cfg.max_ast_nodes}.",
        )

    local_funcs: set[str] = set()
    for n in all_nodes:
        if isinstance(n, ast.FunctionDef):
            if n.name.startswith("_") or n.name in FORBIDDEN_NAMES:
                raise PlatformError(
                    "sandbox_violation",
                    f"Function name '{n.name}' is not permitted in the sandbox.",
                    line=n.lineno,
                )
            local_funcs.add(n.name)

    imported_aliases: set[str] = set()

    for node in all_nodes:
        if isinstance(node, DISALLOWED_AST_NODES):
            raise PlatformError(
                "sandbox_violation",
                f"Construct '{type(node).__name__}' is not permitted in the sandbox.",
                line=getattr(node, "lineno", None),
            )

        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in ALLOWED_IMPORT_MODULES:
                    raise PlatformError(
                        "sandbox_violation",
                        f"Import of module '{alias.name}' is not permitted in the sandbox.",
                        line=node.lineno,
                    )
                bound_name = (alias.asname or alias.name.split(".")[0]).strip()
                if bound_name.startswith("_") or bound_name in FORBIDDEN_NAMES:
                    raise PlatformError(
                        "sandbox_violation",
                        f"Import alias '{bound_name}' is not permitted.",
                        line=node.lineno,
                    )
                imported_aliases.add(bound_name)

        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level != 0 or mod not in ALLOWED_IMPORT_MODULES:
                raise PlatformError(
                    "sandbox_violation",
                    f"Import from module '{mod or '<relative>'}' is not permitted in the sandbox.",
                    line=node.lineno,
                )
            for alias in node.names:
                if alias.name == "*":
                    raise PlatformError(
                        "sandbox_violation",
                        "Wildcard imports ('import *') are not permitted in the sandbox.",
                        line=node.lineno,
                    )
                allowed_syms = ALLOWED_FROM_SYMBOLS.get(mod)
                if allowed_syms is not None and alias.name not in allowed_syms:
                    raise PlatformError(
                        "sandbox_violation",
                        f"Symbol '{alias.name}' from '{mod}' is not allowlisted.",
                        line=node.lineno,
                    )
                if alias.name.startswith("_") or alias.name in FORBIDDEN_NAMES:
                    raise PlatformError(
                        "sandbox_violation",
                        f"Imported symbol '{alias.name}' is not permitted.",
                        line=node.lineno,
                    )
                bound_name = (alias.asname or alias.name).strip()
                if bound_name.startswith("_") or bound_name in FORBIDDEN_NAMES:
                    raise PlatformError(
                        "sandbox_violation",
                        f"Import alias '{bound_name}' is not permitted.",
                        line=node.lineno,
                    )
                imported_aliases.add(bound_name)

        elif isinstance(node, ast.Name):
            if node.id.startswith("__") or node.id in FORBIDDEN_NAMES:
                raise PlatformError(
                    "sandbox_violation",
                    f"Use of restricted identifier '{node.id}' is not permitted.",
                    line=node.lineno,
                )

        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr in FORBIDDEN_ATTRS:
                raise PlatformError(
                    "sandbox_violation",
                    f"Access to restricted attribute '.{node.attr}' is not permitted.",
                    line=node.lineno,
                )

        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            exp_val = _const_int(node.right)
            if exp_val is not None and abs(exp_val) > 1024:
                raise PlatformError(
                    "sandbox_violation",
                    f"Exponent {exp_val} exceeds safe computation limit.",
                    line=node.lineno,
                )

        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                fname = node.func.id
                if fname not in (ALLOWED_BUILTIN_CALLS | local_funcs | imported_aliases):
                    raise PlatformError(
                        "sandbox_violation",
                        f"Call to unallowlisted function '{fname}' is not permitted.",
                        line=node.lineno,
                    )
                if fname == "QuantumCircuit" and node.args:
                    q_arg = _const_int(node.args[0])
                    if q_arg is not None and (q_arg < 1 or q_arg > cfg.max_qubits):
                        raise PlatformError(
                            "sandbox_violation",
                            f"QuantumCircuit qubit count {q_arg} outside sandbox limit (1..{cfg.max_qubits}).",
                            line=node.lineno,
                        )
                if fname == "range" and node.args:
                    bound_arg = _const_int(node.args[1] if len(node.args) >= 2 else node.args[0])
                    if bound_arg is not None and abs(bound_arg) > cfg.max_operations * 4:
                        raise PlatformError(
                            "sandbox_violation",
                            f"range({bound_arg}) exceeds sandbox iteration limit.",
                            line=node.lineno,
                        )
            elif isinstance(node.func, ast.Attribute):
                # Attribute itself already validated above against FORBIDDEN_ATTRS & leading underscore
                pass
            else:
                raise PlatformError(
                    "sandbox_violation",
                    "Dynamic indirect function calls are not permitted in the sandbox.",
                    line=node.lineno,
                )

    return tree


def _build_sanitized_env(temp_dir: str) -> dict[str, str]:
    """Strip sensitive host/app secrets (auth secrets, API keys) before launching sandbox child."""
    clean_env: dict[str, str] = {
        "HOME": temp_dir,
        "TMPDIR": temp_dir,
        "TMP": temp_dir,
        "TEMP": temp_dir,
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for key in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "VIRTUAL_ENV"):
        val = os.environ.get(key)
        if val:
            clean_env[key] = val
    return clean_env


def _make_posix_preexec(limits: SandboxLimits) -> Any:
    """Return POSIX preexec_fn setting RLIMIT_CPU, RLIMIT_AS, RLIMIT_FSIZE, and RLIMIT_NOFILE when supported."""
    if os.name == "nt":
        return None

    def _apply_limits() -> None:
        res_mod: Any = importlib.import_module("resource")
        rlim_inf = res_mod.RLIM_INFINITY

        def _set_soft_hard(res_id: int, desired: int) -> None:
            _soft, hard = res_mod.getrlimit(res_id)
            target = min(desired, hard) if hard != rlim_inf else desired
            res_mod.setrlimit(res_id, (target, target if hard == rlim_inf else hard))

        _set_soft_hard(res_mod.RLIMIT_CPU, limits.max_cpu_seconds)
        _set_soft_hard(res_mod.RLIMIT_AS, limits.max_memory_mb * 1024 * 1024)
        _set_soft_hard(res_mod.RLIMIT_FSIZE, 1024 * 1024)
        _set_soft_hard(res_mod.RLIMIT_NOFILE, 64)

    return _apply_limits


def _create_windows_sandbox_job(proc: subprocess.Popen[str], limits: SandboxLimits) -> int:
    """Place a Windows child process in a Job Object with CPU and memory limits."""
    if os.name != "nt":
        raise RuntimeError("Windows Job Objects are only available on Windows.")

    import ctypes
    from ctypes import wintypes

    ctypes_win: Any = ctypes

    class IoCounters(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class BasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimitInformation(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimitInformation),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes_win.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes_win.WinError(ctypes_win.get_last_error())

    try:
        info = ExtendedLimitInformation()
        # JOB_TIME, ACTIVE_PROCESS, PROCESS_MEMORY, JOB_MEMORY, and KILL_ON_JOB_CLOSE.
        info.BasicLimitInformation.LimitFlags = 0x0004 | 0x0008 | 0x0100 | 0x0200 | 0x2000
        info.BasicLimitInformation.PerJobUserTimeLimit = limits.max_cpu_seconds * 10_000_000
        # Windows venv shims spawn the base interpreter as a child process (2 active processes).
        is_venv_shim = getattr(sys, "_base_executable", sys.executable) != sys.executable
        info.BasicLimitInformation.ActiveProcessLimit = 2 if is_venv_shim else 1
        info.ProcessMemoryLimit = limits.max_memory_mb * 1024 * 1024
        info.JobMemoryLimit = limits.max_memory_mb * 1024 * 1024
        if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes_win.WinError(ctypes_win.get_last_error())

        process_handle = kernel32.OpenProcess(0x0001 | 0x0100, False, proc.pid)
        if not process_handle:
            raise ctypes_win.WinError(ctypes_win.get_last_error())
        try:
            if not kernel32.AssignProcessToJobObject(job, process_handle):
                raise ctypes_win.WinError(ctypes_win.get_last_error())
        finally:
            kernel32.CloseHandle(process_handle)
        return int(job)
    except Exception:
        kernel32.CloseHandle(job)
        raise


def _close_windows_job(job_handle: int) -> None:
    """Close a sandbox Job Object; KILL_ON_JOB_CLOSE also terminates its processes."""
    import ctypes
    from ctypes import wintypes

    ctypes_win: Any = ctypes
    kernel32 = ctypes_win.WinDLL("kernel32", use_last_error=True)
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle(wintypes.HANDLE(job_handle))


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            text=True,
        )
        try:
            proc.kill()
        except OSError:
            pass
    else:
        killpg = getattr(os, "killpg", None)
        getpgid = getattr(os, "getpgid", None)
        if killpg is not None and getpgid is not None:
            try:
                sig_kill = int(getattr(signal, "SIGKILL", signal.SIGTERM))
                killpg(getpgid(proc.pid), sig_kill)
            except OSError:
                pass
        try:
            proc.kill()
        except OSError:
            pass


def _build_runner_script(code: str, limits: SandboxLimits) -> str:
    indented_user = "\n".join("    " + line for line in code.splitlines())
    return f"""import io
import json
import sys
import traceback
import warnings
warnings.filterwarnings("ignore")

from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister

_ORIG_STDOUT = sys.stdout
_CAPTURED_STDOUT = io.StringIO()
sys.stdout = _CAPTURED_STDOUT

def _emit(obj: dict) -> None:
    raw = json.dumps(obj)
    if len(raw.encode("utf-8")) > {limits.max_output_bytes}:
        raw = json.dumps({{"error": {{"type": "sandbox_violation", "line": None, "message": "Serialized circuit output exceeded sandbox byte limit."}}}})
    sys.stdout = _ORIG_STDOUT
    _ORIG_STDOUT.write(raw)
    _ORIG_STDOUT.flush()

try:
{indented_user}
    if len(_CAPTURED_STDOUT.getvalue().encode("utf-8")) > {limits.max_output_bytes}:
        _emit({{"error": {{"type": "sandbox_violation", "line": None, "message": "Printed output exceeded sandbox limit of {limits.max_output_bytes} bytes."}}}})
        sys.exit(0)

    if "circuit" not in locals() or not isinstance(circuit, QuantumCircuit):
        _emit({{"error": "Variable 'circuit' of type QuantumCircuit not found"}})
        sys.exit(0)

    if circuit.num_qubits > {limits.max_qubits}:
        _emit({{"error": {{"type": "sandbox_violation", "line": None, "message": f"Circuit qubit count ({{circuit.num_qubits}}) exceeds sandbox limit ({limits.max_qubits})."}}}})
        sys.exit(0)

    non_meas = [d for d in circuit.data if d.operation.name != "measure"]
    if len(non_meas) > {limits.max_operations}:
        _emit({{"error": {{"type": "sandbox_violation", "line": None, "message": f"Circuit gate count ({{len(non_meas)}}) exceeds sandbox limit ({limits.max_operations})."}}}})
        sys.exit(0)

    output = {{
        "num_qubits": circuit.num_qubits,
        "num_clbits": circuit.num_clbits,
        "gates": [
            {{
                "name": inst.operation.name,
                "qubits": [circuit.find_bit(q).index for q in inst.qubits],
                "params": [float(p) for p in inst.operation.params],
                "layer": idx,
            }}
            for idx, inst in enumerate(non_meas)
        ],
        "measurements": [
            {{
                "qubit": circuit.find_bit(inst.qubits[0]).index,
                "clbit": circuit.find_bit(inst.clbits[0]).index,
            }}
            for inst in circuit.data
            if inst.operation.name == "measure"
        ],
        "metadata": {{"framework": "qiskit", "task_id": None}},
    }}
    _emit({{"circuit": output}})
except Exception as exc:
    tb = traceback.extract_tb(sys.exc_info()[2])
    line_no = tb[-1].lineno if tb else None
    if line_no:
        line_no -= 21
        if line_no < 1:
            line_no = None
    _emit({{"error": {{"type": "syntax", "line": line_no, "message": str(exc)}}}})
"""


def _build_docker_sandbox_command(
    runner_filename: str,
    temp_dir: str,
    limits: SandboxLimits,
    container_name: str,
) -> list[str]:
    """Build an ephemeral, network-isolated Docker command for untrusted sandbox execution."""
    image = os.getenv("QORA_SANDBOX_DOCKER_IMAGE", "qora-sandbox:latest")
    memory_mb = max(128, int(limits.max_memory_mb))
    command = [
        "docker",
        "run",
        "--rm",
        "--init",
        "--name",
        container_name,
        "--user",
        "10001:10001",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--memory={memory_mb}m",
        f"--memory-swap={memory_mb}m",
        "--cpus=1.0",
        "--pids-limit=32",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,nodev,size=64m",
        "--mount",
        f"type=bind,source={temp_dir},target=/sandbox,readonly",
        "-w",
        "/sandbox",
    ]
    runtime = os.environ.get("QORA_SANDBOX_DOCKER_RUNTIME", "").strip()
    if runtime:
        command.extend(["--runtime", runtime])
    command.extend([
        "--env",
        "HOME=/tmp",
        "--env",
        "PYTHONDONTWRITEBYTECODE=1",
        image,
        "python",
        "-I",
        f"/sandbox/{runner_filename}",
    ])
    return command


def _remove_docker_sandbox_container(container_name: str, env: dict[str, str]) -> None:
    """Stop a possibly detached container when the host-side CLI times out."""
    try:
        subprocess.run(
            ["docker", "rm", "--force", container_name],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def execute_sandboxed_code(
    code: str,
    timeout_seconds: float | None = None,
    *,
    limits: SandboxLimits | None = None,
) -> dict[str, Any]:
    """Validate Qiskit code with AST allowlisting and run it in an isolated temp-dir subprocess."""
    cfg = limits or get_default_sandbox_limits()
    effective_timeout = timeout_seconds if timeout_seconds is not None else cfg.timeout_seconds

    validate_sandbox_ast(code, limits=cfg)
    wrapped_code = _build_runner_script(code, cfg)

    # Linux uses POSIX rlimits; Windows uses a Job Object for process CPU/memory caps.
    with tempfile.TemporaryDirectory(prefix="qora_sb_") as temp_dir:
        use_docker = os.getenv("QORA_SANDBOX_MODE", "local").strip().lower() == "docker"
        if os.name != "nt":
            # The Docker image runs as UID 10001 and only needs to traverse this
            # mount and read the known runner file; local mode remains owner-only.
            os.chmod(temp_dir, 0o711 if use_docker else 0o700)
        runner_path = Path(temp_dir) / f"runner_{secrets.token_hex(8)}.py"
        runner_path.write_text(wrapped_code, encoding="utf-8")

        container_name = f"qora-sandbox-{secrets.token_hex(12)}"
        child_env = _build_sanitized_env(temp_dir)
        cmd = (
            _build_docker_sandbox_command(runner_path.name, temp_dir, cfg, container_name)
            if use_docker
            else [sys.executable, "-I", str(runner_path)]
        )
        creation_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
        proc = subprocess.Popen(
            cmd,
            cwd=temp_dir,
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=(os.name != "nt"),
            creationflags=creation_flags,
            preexec_fn=None if use_docker else _make_posix_preexec(cfg),
        )

        windows_job: int | None = None
        if os.name == "nt" and not use_docker:
            try:
                windows_job = _create_windows_sandbox_job(proc, cfg)
            except Exception:
                _kill_process_tree(proc)
                raise PlatformError(
                    "sandbox_violation",
                    "Windows could not apply the required CPU and memory limits to the sandbox process.",
                ) from None

        try:
            stdout, stderr = proc.communicate(timeout=effective_timeout)
        except subprocess.TimeoutExpired:
            if use_docker:
                _remove_docker_sandbox_container(container_name, child_env)
            _kill_process_tree(proc)
            proc.communicate()
            raise PlatformError(
                "timeout",
                f"Code execution exceeded the {effective_timeout:g}-second timeout limit.",
            ) from None
        finally:
            if use_docker:
                _remove_docker_sandbox_container(container_name, child_env)
            if windows_job is not None:
                _close_windows_job(windows_job)

        if len(stdout.encode("utf-8")) > cfg.max_output_bytes:
            raise PlatformError(
                "sandbox_violation",
                f"Sandbox stdout exceeded maximum limit of {cfg.max_output_bytes} bytes.",
            )

        if proc.returncode != 0 and not stdout:
            detail = stderr.strip()[:240]
            raise PlatformError(
                "sandbox_violation",
                f"Sandbox process terminated abnormally ({detail or 'killed by resource limit'}).",
            )

        try:
            output = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise PlatformError("sandbox_violation", f"Invalid output from sandbox: {stdout[:200]}") from exc

        if "error" in output:
            err_val = output["error"]
            if isinstance(err_val, dict):
                err_type = str(err_val.get("type", "syntax"))
                safe_type = (
                    err_type
                    if err_type in {"syntax", "sandbox_violation", "timeout", "invalid_gate", "qubit_out_of_range"}
                    else "syntax"
                )
                raise PlatformError(
                    cast(Any, safe_type),
                    str(err_val.get("message", "Execution error")),
                    line=cast(int | None, err_val.get("line")),
                )
            raise PlatformError("syntax", str(err_val))

        parsed_circuit = cast(dict[str, Any], output["circuit"])
        if int(parsed_circuit.get("num_qubits", 0)) > cfg.max_qubits:
            raise PlatformError(
                "sandbox_violation",
                f"Circuit exceeds sandbox qubit limit ({cfg.max_qubits}).",
            )
        if len(parsed_circuit.get("gates", [])) > cfg.max_operations:
            raise PlatformError(
                "sandbox_violation",
                f"Circuit exceeds sandbox operation limit ({cfg.max_operations}).",
            )
        return parsed_circuit
