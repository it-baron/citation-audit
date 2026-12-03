"""Bounded hosted subprocess adapter; local extraction defaults are unchanged."""

import asyncio
import contextlib
import json
import os
import signal
import sys
from dataclasses import dataclass
from pathlib import Path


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


async def run_bounded(
    program: str,
    arguments: tuple[str, ...],
    incoming: bytes,
    limits: ProcessLimits,
    *,
    own_group: bool = True,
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
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    )
    assert (
        process.stdin is not None
        and process.stdout is not None
        and process.stderr is not None
    )

    async def write_input() -> None:
        assert process.stdin is not None
        process.stdin.write(incoming)
        await process.stdin.drain()
        process.stdin.close()

    tasks = [
        asyncio.create_task(read_bounded(process.stdout, limits.stdout_bytes)),
        asyncio.create_task(read_bounded(process.stderr, limits.stderr_bytes)),
        asyncio.create_task(write_input()),
        asyncio.create_task(process.wait()),
    ]
    try:
        async with asyncio.timeout(limits.seconds):
            outputs = await asyncio.gather(*tasks)
        if process.returncode:
            raise ValueError("Worker resource or extraction failure")
        output = outputs[0]
        if not isinstance(output, bytes):
            raise ValueError("Invalid worker output")
        return output
    except TimeoutError as exc:
        raise ValueError("Worker time limit exceeded") from exc
    finally:
        if own_group:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        elif process.returncode is None:
            process.kill()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await process.wait()


async def run_operation(
    storage: Path, account: str, operation: str, arguments: dict[str, object]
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
    output = await run_bounded(program, (), incoming, ProcessLimits())
    response = json.loads(output)
    if not isinstance(response, dict):
        raise ValueError("Invalid worker response")
    if response.get("error") == "not_found":
        raise KeyError("Unknown document")
    if response.get("error"):
        raise ValueError("Document could not be processed within hosted limits")
    value = response.get("value")
    if not isinstance(value, dict):
        raise ValueError("Invalid worker result")
    return value


def worker_main() -> None:
    from citation_audit.hosted_tools import execute, source_file

    value: dict[str, object]
    response: dict[str, object]
    try:
        raw = json.loads(sys.stdin.buffer.read(14 * 1024 * 1024 + 65536))
        root = Path(raw["storage"])
        if raw["operation"] == "_source_file":
            value = {
                "path": str(source_file(root, raw["account"], raw["arguments"]["id"]))
            }
        else:
            value = execute(root, raw["account"], raw["operation"], raw["arguments"])
        response = {"value": value}
    except KeyError:
        response = {"error": "not_found"}
    except (ValueError, OSError, MemoryError, RuntimeError):
        response = {"error": "processing_failed"}
    json.dump(response, sys.stdout)
