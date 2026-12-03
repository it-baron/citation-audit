"""Prepare private GitHub citation audits without staging, committing or pushing."""

from __future__ import annotations

import json
import os
import re
import shlex
import sqlite3
import subprocess
import tempfile
from importlib.metadata import PackageNotFoundError
from pathlib import Path

from citation_audit.connection import (
    ConnectionReady,
    configure_connection,
    resolve_connection,
)
from citation_audit.github_setup_models import (
    GitHubResult,
    SetupFailure,
    render_workflow,
)
from citation_audit.github_setup_repository import (
    install_lfs,
    resolve_action,
    validate_lfs,
    validate_repository,
    validate_staging_paths,
)
from citation_audit.github_setup_snapshot import (
    file_hash,
    prepare_snapshot,
    relative_path,
)

POLICY = ".citation-audit/policy.json"
WORKFLOW = ".github/workflows/citation-audit.yml"
MANIFEST = ".citation-audit/library-setup.json"


def _artifact_path(repository: Path, name: str) -> Path:
    path = repository / name
    if path.is_symlink() or not path.resolve().is_relative_to(repository):
        raise SetupFailure(
            "artifact_outside_repository",
            "An output path resolves outside the repository or is a symlink.",
            "Choose repository-local regular directories and files.",
        )
    parent = path.parent
    while not parent.exists():
        parent = parent.parent
    if not parent.is_dir() or not os.access(parent, os.W_OK):
        raise SetupFailure(
            "output_not_writable",
            "An output directory is not writable.",
            "Restore write access to the intended repository output directory.",
        )
    return path


def _validate_document(repository: Path, value: str) -> str:
    name = relative_path(value, "document_path_invalid")
    path = repository / name
    if any(
        (repository / Path(*Path(name).parts[:index])).is_symlink()
        for index in range(1, len(Path(name).parts) + 1)
    ):
        raise SetupFailure(
            "document_symlink",
            "Selected manuscripts must use regular repository files, not symlinks.",
            "Register a regular DOCX inside the repository so a clean checkout contains its bytes.",
        )
    if (
        path.suffix.lower() != ".docx"
        or not path.resolve().is_relative_to(repository)
        or not path.is_file()
    ):
        raise SetupFailure(
            "document_unavailable",
            "Each --document must identify an existing DOCX inside the repository.",
            "Use its repository-relative path; restore the selected manuscript before retrying.",
        )
    return name


def _check_artifacts(repository: Path, artifacts: tuple[tuple[str, str], ...]) -> None:
    for name, content in artifacts:
        path = _artifact_path(repository, name)
        if path.exists() and (
            not path.is_file() or path.read_text(encoding="utf-8") != content
        ):
            raise SetupFailure(
                "artifact_conflict",
                "An existing workflow, policy or setup manifest differs from the requested setup.",
                "Keep the existing artifact and reconcile it explicitly; setup does not overwrite differing files.",
            )


def _select_manifest(repository: Path, content: str) -> str:
    """Append refreshed file hashes while preserving every previous setup snapshot."""
    base = _artifact_path(repository, MANIFEST)
    versions = [(1, base)]
    if base.parent.exists():
        for path in base.parent.iterdir():
            match = re.fullmatch(r"library-setup-(\d{4,})\.json", path.name)
            if match:
                versions.append((int(match.group(1)), path))
    versions.sort(key=lambda item: item[0])
    incoming = json.loads(content)
    found = []
    for number, path in versions:
        if not path.exists():
            continue
        _artifact_path(repository, path.relative_to(repository).as_posix())
        prior_text = path.read_text(encoding="utf-8")
        raw = json.loads(prior_text)
        stable = (
            "schema_version",
            "library",
            "registry_data",
            "documents",
            "action_ref",
        )
        valid = (
            isinstance(raw, dict)
            and set(raw) == set(incoming)
            and all(raw.get(key) == incoming[key] for key in stable)
            and isinstance(raw.get("files"), list)
            and all(
                isinstance(item, dict)
                and set(item) == {"path", "sha256"}
                and isinstance(item["path"], str)
                and isinstance(item["sha256"], str)
                and re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                for item in raw["files"]
            )
            and prior_text == json.dumps(raw, indent=2, sort_keys=True) + "\n"
        )
        if not valid:
            raise SetupFailure(
                "artifact_conflict",
                "An existing setup manifest has a different identity or unsupported content.",
                "Keep the previous manifest and reconcile the changed setup explicitly.",
            )
        found.append((number, path, prior_text))
    if found and found[-1][2] == content:
        return found[-1][1].relative_to(repository).as_posix()
    if found:
        return f".citation-audit/library-setup-{found[-1][0] + 1:04d}.json"
    return MANIFEST


def prepare_github(
    repository: Path,
    documents: tuple[str, ...],
    config_path: Path | None = None,
    destination: str = "citation-library",
) -> GitHubResult:
    created: list[str] = []
    try:
        configured = resolve_connection(config_path)
        if not isinstance(configured, ConnectionReady):
            raise SetupFailure(configured.code, configured.message, *configured.actions)
        connection = configured.connection
        previous = connection.library_root
        repository = repository.expanduser().resolve()
        remote, slug = validate_repository(repository)
        if not documents:
            raise SetupFailure(
                "documents_required",
                "Select at least one manuscript with --document.",
                "Repeat --document for each DOCX to audit.",
            )
        docs = tuple(
            dict.fromkeys(
                _validate_document(repository, document) for document in documents
            )
        )
        external = not previous.is_relative_to(repository)
        if external:
            library = relative_path(destination, "destination_invalid")
            if any(part.startswith(".") for part in Path(library).parts):
                raise SetupFailure(
                    "destination_invalid",
                    "Snapshot destination must not use a hidden metadata directory.",
                    "Choose a new ordinary relative directory such as citation-library.",
                )
            target = _artifact_path(repository, library)
        else:
            target = previous
            library = previous.relative_to(repository).as_posix()
        action_ref = resolve_action(repository)
        with tempfile.TemporaryDirectory(
            prefix=".citation-audit-stage-", dir=repository
        ) as temporary:
            snapshot = Path(temporary) / "library"
            files = prepare_snapshot(connection, snapshot, external=external)
            paths = tuple((Path(library) / file.path).as_posix() for file in files)
            lfs_paths = tuple(
                path
                for path in paths
                if Path(path).suffix.lower() in (".sqlite", ".pdf")
            )
            manifest = (
                json.dumps(
                    {
                        "schema_version": 1,
                        "library": library,
                        "registry_data": connection.registry_data,
                        "documents": list(docs),
                        "action_ref": action_ref,
                        "files": [
                            {"path": file.path, "sha256": file.sha256} for file in files
                        ],
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n"
            )
            policy = (
                json.dumps(
                    {
                        "schema_version": 1,
                        "citation_style": "numbered",
                        "registry_data": connection.registry_data,
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n"
            )
            manifest_name = _select_manifest(repository, manifest)
            artifacts = (
                (POLICY, policy),
                (WORKFLOW, render_workflow(docs, library, POLICY, action_ref)),
                (manifest_name, manifest),
            )
            _check_artifacts(repository, artifacts)
            already_exported = False
            if external and target.exists():
                if not target.is_dir():
                    raise SetupFailure(
                        "destination_conflict",
                        "Snapshot destination is not a directory.",
                        "Select a new empty --destination directory.",
                    )
                existing = tuple(
                    path
                    for path in target.rglob("*")
                    if path.is_file() or path.is_symlink()
                )
                if existing or next(target.iterdir(), None) is not None:
                    expected = {file.path: file.sha256 for file in files}
                    actual = {
                        path.relative_to(target).as_posix(): file_hash(path)
                        for path in existing
                        if not path.is_symlink()
                    }
                    already_exported = (
                        (repository / MANIFEST).is_file()
                        and actual == expected
                        and len(actual) == len(existing)
                    )
                    if not already_exported:
                        raise SetupFailure(
                            "destination_conflict",
                            "Snapshot destination is not empty or differs from the registered snapshot.",
                            "Choose a new --destination; existing files were preserved.",
                        )
            active_hooks = validate_lfs(repository, lfs_paths)
            hooks = [
                path.relative_to(repository).as_posix()
                for path in active_hooks
                if path.is_relative_to(repository)
                and not path.is_relative_to(repository / ".git")
            ]
            missing_hooks = [
                path.relative_to(repository).as_posix()
                for path in active_hooks
                if not path.exists()
                and path.is_relative_to(repository)
                and not path.is_relative_to(repository / ".git")
            ]
            histories = tuple(
                path.relative_to(repository).as_posix()
                for path in (repository / ".citation-audit").glob(
                    "library-setup-*.json"
                )
                if re.fullmatch(r"library-setup-\d{4,}\.json", path.name)
            )
            stage = tuple(
                dict.fromkeys(
                    (
                        ".gitattributes",
                        POLICY,
                        WORKFLOW,
                        MANIFEST,
                        *histories,
                        manifest_name,
                        *docs,
                        *paths,
                        *hooks,
                    )
                )
            )
            validate_staging_paths(repository, stage)
            if external and not already_exported:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(snapshot, target)
                created.extend(paths)
            for name, content in artifacts:
                path = repository / name
                if not path.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("x", encoding="utf-8") as handle:
                        handle.write(content)
                    created.append(name)
            attributes = repository / ".gitattributes"
            previous_attributes = (
                attributes.read_bytes() if attributes.exists() else b""
            )
            install_lfs(repository, lfs_paths)
            if attributes.read_bytes() != previous_attributes:
                created.append(".gitattributes")
            created.extend(missing_hooks)
            if external:
                selected = configure_connection(
                    "connect", target, configured.config_path, repository / POLICY
                )
                if not isinstance(selected, ConnectionReady):
                    raise SetupFailure(
                        selected.code, selected.message, *selected.actions
                    )
            prefix = "git -C " + shlex.quote(str(repository))
            return {
                "status": "ready",
                "repository": str(repository),
                "remote": remote,
                "repository_url": "https://github.com/" + slug,
                "library": library,
                "registry_data": connection.registry_data,
                "snapshot": external,
                "action_ref": action_ref,
                "previous_library_root": str(previous),
                "active_library_root": str(target),
                "created_paths": created,
                "lfs_paths": list(lfs_paths),
                "next_commands": [
                    prefix + " add -- " + " ".join(shlex.quote(path) for path in stage),
                    prefix
                    + " add --renormalize -- "
                    + " ".join(shlex.quote(path) for path in lfs_paths),
                    prefix + " diff --cached --stat",
                    prefix + " commit -m 'Configure citation library audits'",
                    prefix + " push " + shlex.quote(remote) + " HEAD",
                ],
            }
    except SetupFailure as error:
        return {
            "status": "blocked",
            "code": error.problem.code,
            "message": error.problem.message,
            "actions": list(error.problem.actions),
            "created_paths": created,
        }
    except PackageNotFoundError:
        return {
            "status": "blocked",
            "code": "package_not_installed",
            "message": "Installed citation-audit release metadata is required.",
            "actions": [
                "Install a published citation-audit release before configuring its immutable GitHub Action."
            ],
            "created_paths": created,
        }
    except (OSError, ValueError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        return {
            "status": "blocked",
            "code": "setup_io_error",
            "message": "GitHub setup could not complete: " + str(error),
            "actions": [
                "Inspect the listed created paths and resolve the filesystem, database or CLI error before retrying. Previous connection is unchanged unless setup completed."
            ],
            "created_paths": created,
        }
