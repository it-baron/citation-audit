"""Explicit initialization of a portable local quotation library."""

from pathlib import Path

from citation_audit.migrations import migrate_database


def initialize_library(root: Path) -> None:
    """Create the empty verified registries; never populate them from user data."""
    directory = root.expanduser().resolve() / "data"
    for kind in ("quotes", "references", "publications"):
        migrate_database(directory / (kind + ".sqlite"), "registry")
