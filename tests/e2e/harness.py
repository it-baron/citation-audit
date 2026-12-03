"""REQ-012: Bounded I/O and receipts for synthetic acceptance workflows."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import time
from dataclasses import dataclass
from pathlib import Path


def require(value: bool, message: str) -> None:
    if not value:
        raise AssertionError(message)


def object_value(value: object) -> dict[str, object]:
    require(isinstance(value, dict), "Expected a JSON object")
    assert isinstance(value, dict)
    require(all(isinstance(key, str) for key in value), "Invalid JSON keys")
    return value


def objects(value: object) -> list[dict[str, object]]:
    require(isinstance(value, list), "Expected a JSON list")
    assert isinstance(value, list)
    return [object_value(item) for item in value]


def string(value: object) -> str:
    require(isinstance(value, str), "Expected a JSON string")
    assert isinstance(value, str)
    return value


def save_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        os.chmod(path, 0o600)
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")


@dataclass(frozen=True)
class Completed:
    returncode: int
    stdout: bytes
    stderr: bytes


def group_exists(pid: int) -> bool:
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        return False


async def stop_group(process: asyncio.subprocess.Process) -> None:
    """Only a process created with start_new_session=True belongs here."""
    for sig, duration in ((signal.SIGTERM, 0.3), (signal.SIGKILL, 2.0)):
        if not group_exists(process.pid):
            break
        os.killpg(process.pid, sig)
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline and group_exists(process.pid):
            await asyncio.sleep(0.025)
    await asyncio.wait_for(process.wait(), 2)
    require(not group_exists(process.pid), "Owned process group survived cleanup")


async def read_bounded(stream: asyncio.StreamReader, maximum: int) -> bytes:
    data = bytearray()
    while chunk := await stream.read(min(65536, maximum + 1 - len(data))):
        data.extend(chunk)
        require(len(data) <= maximum, "Acceptance subprocess exceeded output cap")
    return bytes(data)


async def drain(stream: asyncio.StreamReader) -> None:
    while await stream.read(65536):
        pass


async def command(
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    timeout: float = 60,
    output_limit: int = 4 * 1024 * 1024,
) -> Completed:
    process = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    assert process.stdout is not None and process.stderr is not None
    tasks = [
        asyncio.create_task(read_bounded(process.stdout, output_limit)),
        asyncio.create_task(read_bounded(process.stderr, 64 * 1024)),
    ]
    original_error: BaseException | None = None
    try:
        async with asyncio.timeout(timeout):
            stdout, stderr = await asyncio.gather(*tasks)
            code = await process.wait()
        return Completed(code, stdout, stderr)
    except BaseException as error:
        original_error = error
        raise
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # Drain discarded output while terminating: paused pipe transports can
        # otherwise keep Process.wait pending after the OS child has exited.
        drains = [
            asyncio.create_task(drain(process.stdout)),
            asyncio.create_task(drain(process.stderr)),
        ]
        try:
            await stop_group(process)
            await asyncio.wait_for(asyncio.gather(*drains), 2)
        except Exception as cleanup_error:
            if original_error is None:
                raise
            original_error.add_note("Cleanup failed: " + type(cleanup_error).__name__)
        finally:
            for drain_task in drains:
                drain_task.cancel()
            await asyncio.gather(*drains, return_exceptions=True)


class Checks:
    def __init__(self) -> None:
        self.results: list[dict[str, object]] = []
        self.metadata: dict[str, object] = {}

    def passed(self, identifier: str, detail: str) -> None:
        require(
            not any(row["id"] == identifier for row in self.results),
            "Duplicate check ID",
        )
        self.results.append({"id": identifier, "status": "passed", "detail": detail})

    def finish(self, path: Path, boundary: str) -> None:
        save_json(
            path, {"status": "passed", "boundary": boundary, "checks": self.results}
        )
