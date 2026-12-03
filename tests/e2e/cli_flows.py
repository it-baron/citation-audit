"""REQ-012: Actual CLI workflows; only GitHub service responses are fixtures."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
from collections.abc import Awaitable
from pathlib import Path
from typing import Protocol

from docx import Document

from citation_audit.store import Store
from examples.create_demo import SOURCE_TEXT, create_demo

from .harness import Checks, command, object_value, require, string

ROOT = Path(__file__).resolve().parents[2]


class CliCommand(Protocol):
    def __call__(
        self, *arguments: object, expected: int = 0, timeout: float = 65
    ) -> Awaitable[object]: ...


def tree_hashes(path: Path) -> dict[str, str]:
    return {
        str(item.relative_to(path)): hashlib.sha256(item.read_bytes()).hexdigest()
        for item in path.rglob("*")
        if item.is_file()
    }


async def run_cli(work: Path, checks: Checks) -> None:
    for executable in ("git", "git-lfs", "pdftotext"):
        require(
            shutil.which(executable) is not None,
            f"Required executable missing: {executable}",
        )
    demo, library, config = work / "demo", work / "library", work / "connection.json"
    create_demo(demo)
    policy = work / "policy.json"
    policy.write_text('{"schema_version":1}\n')
    environment = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }

    async def cli(*arguments: object, expected: int = 0, timeout: float = 65) -> object:
        result = await command(
            [sys.executable, "-m", "citation_audit.cli", *map(str, arguments)],
            cwd=work,
            env=environment,
            timeout=timeout,
        )
        require(
            result.returncode == expected,
            f"CLI {arguments[0]} returned {result.returncode}, expected {expected}",
        )
        require(b"Traceback" not in result.stderr, "Unhandled CLI exception")
        return (
            json.loads(result.stdout)
            if result.stdout.lstrip().startswith(b"{")
            else result.stdout.decode()
        )

    initial = object_value(await cli("setup", "status", "--config", config, expected=2))
    require(
        initial["status"] == "setup_required", "Missing selection must remain explicit"
    )
    await cli("setup", "create", library, "--config", config)
    status = object_value(await cli("setup", "status", "--config", config))
    require(status["library_root"] == str(library.resolve()), "Wrong selected library")
    original = tree_hashes(library)
    await cli("setup", "connect", library, "--config", config)
    require(tree_hashes(library) == original, "Connect modified existing library")
    await cli("setup", "create", library, "--config", config, expected=2)
    require(
        object_value(await cli("setup", "status", "--config", config))["library_root"]
        == status["library_root"],
        "Failed setup changed selection",
    )
    checks.passed(
        "cli-setup",
        "create/connect/status and failed nonempty create preserve selected library",
    )

    source_hash = hashlib.sha256((demo / "source.pdf").read_bytes()).hexdigest()
    import_args = (
        "import",
        demo / "source.pdf",
        "--library",
        library,
        "--title",
        "A synthetic study of shared checks",
        "--authors",
        "Example Researcher",
        "--year",
        "2026",
        "--doi",
        "10.1234/citation-audit-demo",
    )
    imported = object_value(await cli(*import_args))
    duplicate = object_value(await cli(*import_args))
    require(duplicate["duplicate"] is True, "Duplicate import re-extracted source")
    require(
        imported["document_id"] == duplicate["document_id"],
        "Duplicate changed source identity",
    )
    require(
        hashlib.sha256((demo / "source.pdf").read_bytes()).hexdigest() == source_hash,
        "Original bytes changed",
    )
    checks.passed(
        "cli-import",
        "Real PDF extraction, SHA duplicate reuse and original bytes preserved",
    )

    for name, expected in (("good", 0), ("bad", 1)):
        report = work / f"{name}.json"
        await cli(
            "check",
            demo / f"{name}.docx",
            "--library",
            library,
            "--policy",
            policy,
            "--output",
            report,
            expected=expected,
        )
        payload = object_value(json.loads(report.read_text()))
        require(bool(payload["paragraphs"]), "Audit did not enumerate paragraphs")
        require(report.with_suffix(".html").is_file(), "HTML report missing")
    before = (work / "good.json").read_bytes()
    await cli(
        "check",
        demo / "good.docx",
        "--library",
        library,
        "--policy",
        policy,
        "--output",
        work / "good.json",
        expected=2,
    )
    require((work / "good.json").read_bytes() == before, "Existing report overwritten")
    checks.passed(
        "cli-audit",
        "Numbered bibliography: literal quote exits0; negation/wrong page exits1; existing report exits2 unchanged",
    )

    unresolved = Document()
    unresolved.add_paragraph('"' + SOURCE_TEXT + '" [2, PDF p. 1].')
    unresolved.add_heading("References", level=1)
    unresolved.add_paragraph(
        "[2] Missing Author. Unregistered source. 2026. https://doi.org/10.9999/unresolved-synthetic"
    )
    unresolved.save(str(demo / "unresolved.docx"))
    await cli(
        "check",
        demo / "unresolved.docx",
        "--library",
        library,
        "--policy",
        policy,
        "--output",
        work / "unresolved.json",
        expected=1,
    )
    checks.passed(
        "cli-unresolved",
        "An unregistered bibliography identity cannot inherit an exact quote's passing attribution",
    )

    store = Store(library)
    source = string(imported["document_id"])
    quote = store.search("", source=source).records[0]
    packet = object_value(
        await cli("context", quote.id, "--library", library, "--surrounding", 2)
    )
    require(packet["status"] == "ready", "Context not ready")
    require(
        object_value(packet["source"])["actual_sha256"] == source_hash,
        "Context hash mismatch",
    )
    require(
        object_value(packet["selected"])["text"] == SOURCE_TEXT,
        "Literal context changed",
    )
    require(object_value(packet["selected"])["pdf_page"] == 1, "Physical page lost")
    await cli("context", "missing-synthetic", "--library", library, expected=2)
    checks.passed(
        "cli-context",
        "Literal source text, physical page and actual SHA match; unknown quote is explicit",
    )

    graph_dir = work / "graph-demo"
    generated = await command(
        [
            sys.executable,
            "-m",
            "examples.create_graph_demo",
            "--output",
            str(graph_dir),
        ],
        cwd=ROOT,
        env=environment,
    )
    require(generated.returncode == 0, "Synthetic graph generation failed")
    for action in ("validate", "search"):
        await cli(
            "graph",
            action,
            graph_dir / "evidence-graph.json",
            "--library",
            graph_dir / "library",
            "--policy",
            graph_dir / "policy.json",
            "--output",
            work / f"graph-{action}.json",
        )
    checks.passed(
        "cli-graph",
        "Real graph validate/search operate on synthetic literal provenance, not scientific approval",
    )
    await github_flow(
        work, library, config, demo / "good.docx", environment, cli, checks
    )


async def github_flow(
    work: Path,
    library: Path,
    config: Path,
    manuscript: Path,
    environment: dict[str, str],
    cli: CliCommand,
    checks: Checks,
) -> None:
    # REQ-007/REQ-012: Real Git/LFS; explicit executable boundary for GitHub metadata only.
    repository = work / "repository"
    repository.mkdir()
    fakebin = work / "github-fixture"
    fakebin.mkdir()
    gh = fakebin / "gh"
    gh.write_text(
        "#!"
        + sys.executable
        + "\n"
        + """import json, os, sys, time
args = sys.argv[1:]
mode = os.environ.get("CITATION_E2E_GITHUB_MODE", "private")
if mode == "stalled":
    time.sleep(120)
if args[:2] == ["auth", "status"]:
    sys.exit(0)
if args[:1] == ["api"] and args[1] == "repos/synthetic/private-library":
    print(json.dumps({"private": mode != "public", "full_name": "synthetic/private-library", "archived": False}))
elif args[:1] == ["api"] and "/git/ref/tags/" in args[1]:
    print(json.dumps({"object": {"type": "commit", "sha": "a" * 40}}))
else:
    sys.exit(1)
"""
    )
    gh.chmod(0o700)
    environment["PATH"] = str(fakebin) + os.pathsep + os.environ.get("PATH", "")

    async def git(*args: str) -> bytes:
        result = await command(
            ["git", "-C", str(repository), *args], cwd=work, env=environment
        )
        require(result.returncode == 0, "Temporary Git operation failed")
        return result.stdout

    await git("-c", "init.templateDir=", "init", "--initial-branch=main")
    await git("config", "core.hooksPath", ".git/hooks")
    (repository / "proposal.docx").write_bytes(manuscript.read_bytes())
    (repository / "keep.txt").write_text("Synthetic staged sentinel\n")
    await git("add", "keep.txt")
    index = (repository / ".git/index").read_bytes()
    arguments = (
        "github",
        "setup",
        "--repository",
        repository,
        "--document",
        "proposal.docx",
        "--config",
        config,
    )
    missing = object_value(await cli(*arguments, expected=2))
    require(missing["status"] == "blocked", "Missing remote must block")
    await git("remote", "add", "github", "git@github.com:synthetic/private-library.git")
    environment["CITATION_E2E_GITHUB_MODE"] = "public"
    public = object_value(await cli(*arguments, expected=2))
    require(
        public["code"] == "private_repository_required",
        "Public repository safeguard failed",
    )
    environment["CITATION_E2E_GITHUB_MODE"] = "stalled"
    started = time.monotonic()
    stalled = object_value(await cli(*arguments, expected=2, timeout=90))
    require(
        stalled["status"] == "blocked" and time.monotonic() - started < 85,
        "CLI did not bound stalled GitHub provider itself",
    )
    require(
        (repository / ".git/index").read_bytes() == index,
        "Failed preparation modified Git index",
    )
    checks.passed(
        "github-negative",
        "Missing remote/public repository blocked; stalled gh returned CLI exit2 inside90s (not outer kill)",
    )
    environment["CITATION_E2E_GITHUB_MODE"] = "private"
    original = tree_hashes(library)
    prepared = object_value(await cli(*arguments))
    require(prepared["status"] == "ready", "Private setup not ready")
    require(tree_hashes(library) == original, "External library modified")
    require(
        (repository / ".git/index").read_bytes() == index, "Preparation staged files"
    )
    workflow = (repository / ".github/workflows/citation-audit.yml").read_text()
    require(
        "mode: observe" in workflow and "lfs: true" in workflow,
        "Observe/LFS settings lost",
    )
    require("@" + "a" * 40 in workflow, "Action not pinned to resolved fixture commit")
    selected = object_value(await cli("setup", "status", "--config", config))
    require(
        selected["library_root"] == prepared["active_library_root"],
        "Snapshot connection not activated",
    )
    snapshot = tree_hashes(repository)
    await cli(*arguments)
    require(tree_hashes(repository) == snapshot, "Exact rerun changed prepared files")
    checks.passed(
        "github-positive",
        "Real Git/LFS portable snapshot and observe workflow; source/index preserved; GitHub metadata fixture, no push",
    )
