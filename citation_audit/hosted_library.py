"""Account-scoped storage for the hosted service."""

import fcntl
import hashlib
import os
from pathlib import Path

from citation_audit.library import initialize_library
from citation_audit.store import Store


def account_library(storage_root: Path, account_id: str) -> Store:
    """Initialize an account's registries without interpreting its ID as a path."""
    if not account_id or len(account_id) > 1024:
        raise ValueError("Invalid platform account identity")
    storage_root = storage_root.resolve()
    storage_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    digest = hashlib.sha256(account_id.encode("utf-8")).hexdigest()
    root = storage_root / digest
    if root.is_symlink():
        raise ValueError("Tenant directory must not be a symbolic link")
    root.mkdir(exist_ok=True, mode=0o700)
    for relative in (
        "data",
        "research",
        "research/uploads",
        "data/quotes.sqlite",
        "data/references.sqlite",
        "data/publications.sqlite",
        "research/uploads/index.sqlite",
        "research/uploads/.ingestion.lock",
    ):
        if (root / relative).is_symlink():
            raise ValueError("Library storage must not contain symbolic links")
    descriptor = os.open(
        root / ".initialize.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        initialize_library(root)
    return Store(root)
