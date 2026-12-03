"""Git, GitHub CLI and Git LFS adapters; no commits, staging or pushes."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from importlib import metadata
from pathlib import Path
from urllib.parse import urlparse

from citation_audit.github_setup_models import SetupFailure

HOOKS = ("pre-push", "post-checkout", "post-commit", "post-merge")


def run_command(args: list[str], cwd: Path, *, allow_missing: bool = False) -> str:
    result = subprocess.run(
        args, cwd=cwd, capture_output=True, text=True, timeout=60, check=False
    )
    if result.returncode and not (allow_missing and result.returncode == 1):
        raise SetupFailure(
            "command_failed",
            f"{args[0]} command failed (exit {result.returncode}).",
            "Check Git/GitHub CLI authentication, permissions and installed Git LFS; retry after resolving the reported command failure.",
        )
    return result.stdout.strip()


def git(repository: Path, *args: str, allow_missing: bool = False) -> str:
    return run_command(["git", *args], repository, allow_missing=allow_missing)


def github_slug(url: str) -> str:
    if url.startswith("git@github.com:"):
        path = url.removeprefix("git@github.com:")
    else:
        parsed = urlparse(url)
        if (
            parsed.scheme not in ("https", "ssh")
            or parsed.hostname != "github.com"
            or parsed.query
            or parsed.fragment
        ):
            return ""
        path = parsed.path.lstrip("/")
    path = path.removesuffix(".git").rstrip("/")
    return path if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", path) else ""


def validate_repository(repository: Path) -> tuple[str, str]:
    if not repository.is_dir():
        raise SetupFailure(
            "repository_missing",
            "The repository directory does not exist.",
            "Select an existing Git repository with --repository PATH.",
        )
    top = Path(git(repository, "rev-parse", "--show-toplevel")).resolve()
    if top != repository:
        raise SetupFailure(
            "repository_root_required",
            "--repository must name the Git top-level directory.",
            "Use the directory returned by git rev-parse --show-toplevel.",
        )
    remotes = git(repository, "remote").splitlines()
    candidates = []
    for name in remotes:
        urls = git(repository, "remote", "get-url", "--all", name).splitlines()
        slug = github_slug(urls[0]) if len(urls) == 1 else ""
        if slug:
            candidates.append((name, slug))
    preferred = next((entry for entry in candidates if entry[0] == "github"), None)
    if "github" in remotes and preferred is None:
        raise SetupFailure(
            "github_remote_invalid",
            "The named github remote is not one unambiguous GitHub URL.",
            "Correct its fetch and push URLs before retrying.",
        )
    if preferred is None and len({slug.lower() for _, slug in candidates}) != 1:
        raise SetupFailure(
            "github_remote_ambiguous",
            "Select one unambiguous GitHub remote.",
            "Add or correct the github remote for the intended private repository.",
        )
    remote, slug = preferred or candidates[0]
    push = git(repository, "remote", "get-url", "--push", "--all", remote).splitlines()
    if len(push) != 1 or github_slug(push[0]).lower() != slug.lower():
        raise SetupFailure(
            "github_remote_ambiguous",
            "Fetch and push URLs identify different GitHub repositories.",
            "Correct the intended remote explicitly.",
        )
    run_command(["gh", "auth", "status", "--hostname", "github.com"], repository)
    raw = json.loads(
        run_command(
            ["gh", "api", "repos/" + slug, "--hostname", "github.com"], repository
        )
    )
    if not isinstance(raw, dict) or raw.get("full_name", "").lower() != slug.lower():
        raise SetupFailure(
            "github_identity_mismatch",
            "GitHub did not confirm the intended repository identity.",
            "Check the remote and authenticated GitHub account.",
        )
    if raw.get("private") is not True:
        raise SetupFailure(
            "private_repository_required",
            "Library setup requires a private GitHub repository.",
            "Choose a private target; this command never publishes research data to a public repository.",
        )
    if raw.get("archived") is not False:
        raise SetupFailure(
            "repository_archived",
            "The target GitHub repository is archived or its status is unknown.",
            "Select an active private repository.",
        )
    return remote, slug


def resolve_action(repository: Path) -> str:
    distribution = metadata.distribution("citation-audit")
    version = distribution.version
    if not re.fullmatch(r"[0-9][A-Za-z0-9.+-]*", version):
        raise SetupFailure(
            "release_metadata_invalid",
            "Installed release version is not usable as a Git tag.",
            "Install a published citation-audit release.",
        )
    urls = distribution.metadata.get_all("Project-URL") or []
    slugs = [
        github_slug(value.split(",", 1)[1].strip())
        for value in urls
        if value.partition(",")[0].strip().lower() == "repository" and "," in value
    ]
    if len(slugs) != 1 or not slugs[0]:
        raise SetupFailure(
            "release_metadata_invalid",
            "Installed package has no unique GitHub Repository metadata.",
            "Install a published citation-audit release.",
        )
    slug = slugs[0]
    endpoint = f"repos/{slug}/git/ref/tags/v{version}"
    for _ in range(5):
        raw = json.loads(
            run_command(["gh", "api", endpoint, "--hostname", "github.com"], repository)
        )
        obj = raw.get("object", {}) if isinstance(raw, dict) else {}
        sha = obj.get("sha", "")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            break
        if obj.get("type") == "commit":
            return slug + "@" + sha
        if obj.get("type") != "tag":
            break
        endpoint = f"repos/{slug}/git/tags/{sha}"
    raise SetupFailure(
        "release_tag_invalid",
        "The installed release tag did not resolve to one commit.",
        "Use a published package with its matching immutable release tag.",
    )


def hook_templates() -> dict[str, bytes]:
    with tempfile.TemporaryDirectory(prefix="citation-lfs-hooks-") as temporary:
        root = Path(temporary)
        git(root, "-c", "init.templateDir=", "init", "--initial-branch=main")
        git(root, "config", "core.hooksPath", ".git/hooks")
        git(root, "lfs", "install", "--local")
        return {name: (root / ".git/hooks" / name).read_bytes() for name in HOOKS}


def _check_lfs_attributes(repository: Path, paths: tuple[str, ...]) -> None:
    expected = {"filter": "lfs", "diff": "lfs", "merge": "lfs", "text": "unset"}
    for file_name in paths:
        output = git(repository, "check-attr", *expected, "--", file_name)
        actual = {
            parts[-2]: parts[-1]
            for line in output.splitlines()
            if len(parts := line.rsplit(": ", 2)) == 3
        }
        if actual != expected:
            raise SetupFailure(
                "lfs_attribute_conflict",
                "An attributes rule prevents the selected file from using the standard Git LFS filters.",
                "Resolve the overriding .gitattributes or Git info attributes rule before retrying.",
            )


def _preflight_lfs_attributes(repository: Path, paths: tuple[str, ...]) -> None:
    """Evaluate proposed root rules against existing overrides without target writes."""
    with tempfile.TemporaryDirectory(prefix="citation-lfs-attributes-") as temporary:
        probe = Path(temporary)
        git(probe, "-c", "init.templateDir=", "init", "--initial-branch=main")
        git(probe, "config", "core.hooksPath", ".git/hooks")
        names = {
            parent / ".gitattributes" for name in paths for parent in Path(name).parents
        }
        for name in names:
            source = repository / name
            if source.exists():
                if source.is_symlink() or not source.resolve().is_relative_to(
                    repository
                ):
                    raise SetupFailure(
                        "attributes_symlink",
                        "An attributes path is a symlink or escapes the repository.",
                        "Use regular attributes files inside the repository.",
                    )
                target = probe / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        info = Path(git(repository, "rev-parse", "--git-path", "info/attributes"))
        info = info if info.is_absolute() else repository / info
        if info.is_file():
            shutil.copyfile(info, probe / ".git/info/attributes")
        attributes_file = git(
            repository, "config", "--path", "core.attributesFile", allow_missing=True
        )
        if attributes_file:
            selected = Path(attributes_file)
            selected = selected if selected.is_absolute() else repository / selected
            git(probe, "config", "core.attributesFile", str(selected))
        for start in range(0, len(paths), 100):
            git(probe, "lfs", "track", "--filename", *paths[start : start + 100])
        _check_lfs_attributes(probe, paths)


def validate_lfs(repository: Path, paths: tuple[str, ...]) -> tuple[Path, ...]:
    git(repository, "lfs", "version")
    configured = git(
        repository, "config", "--path", "core.hooksPath", allow_missing=True
    )
    templates = hook_templates()
    active = []
    for name in HOOKS:
        path = Path(git(repository, "rev-parse", "--git-path", "hooks/" + name))
        path = path if path.is_absolute() else repository / path
        if configured and not path.resolve().is_relative_to(repository):
            raise SetupFailure(
                "hooks_outside_repository",
                "Configured hooks directory is outside this repository.",
                "Select a repository-local hooks path or install LFS hooks manually before retrying.",
            )
        if path.is_symlink() or (
            path.exists()
            and (path.read_bytes() != templates[name] or not os.access(path, os.X_OK))
        ):
            raise SetupFailure(
                "custom_lfs_hook",
                f"Active {name} hook differs from the installed Git LFS template.",
                "Integrate Git LFS with this hook explicitly; existing hooks were not overwritten.",
            )
        active.append(path)
    attributes = repository / ".gitattributes"
    if attributes.is_symlink():
        raise SetupFailure(
            "attributes_symlink",
            "The repository attributes file is a symlink.",
            "Use a repository-local regular .gitattributes file.",
        )
    for file_name in paths:
        value = git(repository, "check-attr", "filter", "--", file_name).rsplit(
            ": ", 1
        )[-1]
        if value not in ("lfs", "unspecified"):
            raise SetupFailure(
                "lfs_attribute_conflict",
                "A selected file already uses another Git filter.",
                "Resolve its .gitattributes rules explicitly before retrying.",
            )
    _preflight_lfs_attributes(repository, paths)
    return tuple(active)


def validate_staging_paths(repository: Path, paths: tuple[str, ...]) -> None:
    for path in paths:
        if git(repository, "check-ignore", "--", path, allow_missing=True):
            raise SetupFailure(
                "selected_path_ignored",
                "A selected input or generated artifact is ignored by Git.",
                "Review its ignore rule explicitly before retrying; setup does not edit ignore files or force-add content.",
            )


def install_lfs(repository: Path, paths: tuple[str, ...]) -> None:
    git(repository, "lfs", "install", "--local")
    for start in range(0, len(paths), 100):
        git(repository, "lfs", "track", "--filename", *paths[start : start + 100])
    _check_lfs_attributes(repository, paths)
