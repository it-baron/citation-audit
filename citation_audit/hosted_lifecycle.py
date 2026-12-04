"""Owned, locked temporary workspaces for atomic hosted processing only."""

import asyncio
import fcntl
import json
import logging
import os
import re
import shutil
import stat
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from citation_audit.hosted_process import run_operation

NAMESPACE = ".citation-processing-v1"
IDENTIFIER = re.compile(r"[0-9a-f]{32}")
MAX_SCAN = 1024


@dataclass(frozen=True)
class Workspace:
    path: Path
    identifier: str
    descriptor: int


def processing_root(storage: Path) -> Path:
    storage.mkdir(parents=True, exist_ok=True, mode=0o700)
    root = storage.resolve() / NAMESPACE
    root.mkdir(exist_ok=True, mode=0o700)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Unsafe processing storage")
    return root


def owned_workspace(path: Path) -> bool:
    if not IDENTIFIER.fullmatch(path.name) or path.is_symlink() or not path.is_dir():
        return False
    marker = path / "owner.json"
    if marker.is_symlink() or not marker.is_file() or marker.stat().st_size > 256:
        return False
    try:
        return bool(json.loads(marker.read_text()) == {"schema": 1, "id": path.name})
    except (ValueError, UnicodeError):
        logging.warning("Invalid temporary workspace marker")
        return False


@contextmanager
def workspace(storage: Path) -> Iterator[Workspace]:
    root = processing_root(storage)
    identifier = uuid.uuid4().hex
    path = root / identifier
    path.mkdir(mode=0o700)
    descriptor = os.open(
        path / "lease", os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        (path / "owner.json").write_text(json.dumps({"schema": 1, "id": identifier}))
        (path / "tmp").mkdir(mode=0o700)
        yield Workspace(path, identifier, descriptor)
    finally:
        # A surviving worker keeps its inherited lock; never delete beneath it.
        os.close(descriptor)
        if not remove_unlocked(path):
            raise RuntimeError("Processing worker still owns its cleanup lease")


def remove_unlocked(path: Path) -> bool:
    try:
        descriptor = os.open(path / "lease", os.O_RDWR | os.O_NOFOLLOW)
    except FileNotFoundError:
        if not path.exists() and not path.is_symlink():
            return True
        raise
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("Invalid processing lease")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        if not owned_workspace(path):
            raise ValueError("Invalid processing ownership marker")
        shutil.rmtree(path)
        return True
    finally:
        os.close(descriptor)


def sweep_abandoned(storage: Path) -> int:
    candidate = storage.resolve() / NAMESPACE
    if not candidate.exists() and not candidate.is_symlink():
        return 0
    root = processing_root(storage)
    removed = 0
    with os.scandir(root) as entries:
        for index, entry in enumerate(entries):
            if index >= MAX_SCAN:
                logging.warning(
                    "Temporary workspace sweep reached its bounded scan limit"
                )
                break
            path = root / entry.name
            if not owned_workspace(path):
                continue
            try:
                removed += int(remove_unlocked(path))
            except FileNotFoundError:
                continue
    return removed


async def process_file(
    storage: Path, account: str, payload: Mapping[str, object]
) -> dict[str, object]:
    with workspace(storage) as current:
        result = await run_operation(
            current.path,
            account,
            "_process",
            dict(payload),
            temporary_root=current.path / "tmp",
            inherited_fds=(current.descriptor,),
        )
        identifier = current.identifier
    return {
        "processing_id": str(uuid.UUID(identifier)),
        "result": result,
        "retention": "deleted_after_result",
    }


async def sweep_periodically(storage: Path) -> None:
    while True:
        await asyncio.sleep(30)
        try:
            await asyncio.to_thread(sweep_abandoned, storage)
        except (OSError, ValueError):
            logging.error("Temporary processing cleanup failed")
