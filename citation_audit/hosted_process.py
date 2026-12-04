"""Bounded hosted subprocess adapter; local extraction defaults are unchanged."""

import asyncio
import contextlib
import json
import logging
import os
import signal
import sys
from dataclasses import dataclass
from pathlib import Path

_LOGGER = logging.getLogger(__name__)
_ERROR_CLASSES = frozenset(
    (
        "ValueError",
        "FileExistsError",
        "FileNotFoundError",
        "PermissionError",
        "OSError",
        "MemoryError",
        "RuntimeError",
        "JSONDecodeError",
        "UnicodeDecodeError",
        "TypeError",
        "KeyError",
        "TimeoutError",
    )
)
_ERROR_PHASES = frozenset(
    (
        "input",
        "source_lookup",
        "tool_execution",
        "worker_process",
        "worker_response",
        "cleanup",
    )
)


def log_failure(error_class: object, phase: object) -> None:
    safe_class = (
        error_class
        if isinstance(error_class, str) and error_class in _ERROR_CLASSES
        else "UnknownError"
    )
    safe_phase = (
        phase if isinstance(phase, str) and phase in _ERROR_PHASES else "unknown"
    )
    _LOGGER.warning("Hosted worker failure class=%s phase=%s", safe_class, safe_phase)


@dataclass(frozen=True)
class ProcessLimits:
    stdout_bytes: int = 4 * 1024 * 1024
    stderr_bytes: int = 64 * 1024
    seconds: float = 185
    memory_bytes: int = 128 * 1024 * 1024
    cpu_seconds: int = 180


async def read_bounded(stream: asyncio.StreamReader, maximum: int) -> bytes:
    collected = bytearray()
    while chunk := await stream.read(min(65536, maximum + 1 - len(collected))):
        collected.extend(chunk)
        if len(collected) > maximum:
            raise ValueError("Worker output limit exceeded")
    return bytes(collected)


async def drain_output(stream: asyncio.StreamReader) -> None:
    while await stream.read(65536):
        pass


async def stop_process(process: asyncio.subprocess.Process, own_group: bool) -> None:
    assert process.stdout is not None and process.stderr is not None
    drains = [
        asyncio.create_task(drain_output(stream))
        for stream in (process.stdout, process.stderr)
    ]

    def signal_owned(value: signal.Signals) -> None:
        with contextlib.suppress(ProcessLookupError):
            if own_group:
                os.killpg(process.pid, value)
            elif process.returncode is None:
                process.send_signal(value)

    try:
        signal_owned(signal.SIGTERM)
        try:
            await asyncio.wait_for(process.wait(), 0.2)
        except TimeoutError:
            pass  # The bounded grace period is followed by unconditional group cleanup.
        signal_owned(signal.SIGKILL)
        await asyncio.wait_for(process.wait(), 2)
        await asyncio.wait_for(asyncio.gather(*drains), 2)
    finally:
        for drain in drains:
            drain.cancel()
        await asyncio.gather(*drains, return_exceptions=True)


async def run_bounded(
    program: str,
    arguments: tuple[str, ...],
    incoming: bytes,
    limits: ProcessLimits,
    *,
    own_group: bool = True,
    temporary_root: Path | None = None,
    inherited_fds: tuple[int, ...] = (),
) -> bytes:
    prefix = (
        "import resource,sys; "
        f"resource.setrlimit(resource.RLIMIT_CPU,({limits.cpu_seconds},{limits.cpu_seconds})); "
        f'resource.setrlimit(resource.RLIMIT_AS,({limits.memory_bytes},{limits.memory_bytes})) if sys.platform == "linux" else None; '
    )
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        prefix + program,
        *arguments,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=own_group,
        pass_fds=inherited_fds,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            # Per-thread glibc arenas otherwise exhaust the virtual-memory bound.
            "MALLOC_ARENA_MAX": "1",
            **(
                {"TMPDIR": str(temporary_root)}
                if temporary_root is not None
                else {"TMPDIR": os.environ["TMPDIR"]} if "TMPDIR" in os.environ else {}
            ),
        },
    )
    assert (
        process.stdin is not None
        and process.stdout is not None
        and process.stderr is not None
    )

    async def write_input() -> None:
        assert process.stdin is not None
        if incoming:
            process.stdin.write(incoming)
            await process.stdin.drain()
        process.stdin.close()

    tasks = [
        asyncio.create_task(read_bounded(process.stdout, limits.stdout_bytes)),
        asyncio.create_task(read_bounded(process.stderr, limits.stderr_bytes)),
        asyncio.create_task(write_input()),
        asyncio.create_task(process.wait()),
    ]
    original_error: BaseException | None = None
    try:
        async with asyncio.timeout(limits.seconds):
            outputs = await asyncio.gather(*tasks)
        if process.returncode:
            raise ValueError("Worker resource or extraction failure")
        output = outputs[0]
        if not isinstance(output, bytes):
            raise ValueError("Invalid worker output")
        return output
    except BaseException as exc:
        if isinstance(exc, TimeoutError):
            original_error = ValueError("Worker time limit exceeded")
            raise original_error from exc
        original_error = exc
        raise
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            # Draining resumes paused pipe transports before waiting for process exit.
            await stop_process(process, own_group)
        except (OSError, ValueError, TimeoutError) as exc:
            log_failure(type(exc).__name__, "cleanup")
            if original_error is None:
                raise ValueError("Worker cleanup failure") from exc
            original_error.add_note("Worker cleanup failed; see safe diagnostic log")


async def run_operation(
    storage: Path,
    account: str,
    operation: str,
    arguments: dict[str, object],
    *,
    temporary_root: Path | None = None,
    inherited_fds: tuple[int, ...] = (),
) -> dict[str, object]:
    program = "from citation_audit.hosted_process import worker_main; worker_main()"
    incoming = json.dumps(
        {
            "storage": str(storage),
            "account": account,
            "operation": operation,
            "arguments": arguments,
        }
    ).encode()
    try:
        output = await run_bounded(
            program,
            (),
            incoming,
            ProcessLimits(),
            temporary_root=temporary_root,
            inherited_fds=inherited_fds,
        )
    except (ValueError, OSError, MemoryError, RuntimeError) as exc:
        log_failure(type(exc).__name__, "worker_process")
        raise
    try:
        response = json.loads(output)
    except (ValueError, UnicodeError) as exc:
        log_failure(type(exc).__name__, "worker_response")
        raise ValueError("Invalid worker response") from exc
    if not isinstance(response, dict):
        log_failure("ValueError", "worker_response")
        raise ValueError("Invalid worker response")
    if response.get("error") == "not_found":
        raise KeyError("Unknown document")
    if response.get("error"):
        log_failure(response.get("error_class"), response.get("error_phase"))
        raise ValueError("Document could not be processed within hosted limits")
    value = response.get("value")
    if not isinstance(value, dict):
        log_failure("ValueError", "worker_response")
        raise ValueError("Invalid worker result")
    return value


def worker_main() -> None:
    from citation_audit.hosted_atomic import execute_atomic
    from citation_audit.hosted_tools import execute, source_file

    value: dict[str, object]
    response: dict[str, object]
    phase = "input"
    try:
        raw = json.loads(sys.stdin.buffer.read(14 * 1024 * 1024 + 65536))
        root = Path(raw["storage"])
        if raw["operation"] == "_process":
            phase = "tool_execution"
            value = execute_atomic(root, raw["account"], raw["arguments"])
        elif raw["operation"] == "_source_file":
            phase = "source_lookup"
            value = {
                "path": str(source_file(root, raw["account"], raw["arguments"]["id"]))
            }
        else:
            phase = "tool_execution"
            value = execute(root, raw["account"], raw["operation"], raw["arguments"])
        response = {"value": value}
    except KeyError:
        response = {"error": "not_found"}
    except (ValueError, OSError, MemoryError, RuntimeError) as exc:
        error_class = type(exc).__name__
        response = {
            "error": "processing_failed",
            "error_class": (
                error_class if error_class in _ERROR_CLASSES else "UnknownError"
            ),
            "error_phase": phase,
        }
    json.dump(response, sys.stdout)
