"""REQ-012: Run acceptance modes explicitly; no missing prerequisites become skips."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from .cli_flows import ROOT, run_cli
from .harness import Checks, object_value, require, save_json, string
from .hosted_flows import Client, hosted_flow, live_base, load_credentials
from .local_hosted import run_local
from .process_checks import run_process_checks


def inventory(package: Path | None, manifest: dict[str, object]) -> dict[str, object]:
    expected = set(object_value(manifest["skills"]))
    if package:
        require(package.is_file(), "Requested plugin ZIP missing")
        with zipfile.ZipFile(package) as archive:
            names = archive.namelist()
            skill_names = set()
            for name in names:
                if name.endswith("/SKILL.md"):
                    match = re.search(
                        r"(?m)^name:\s*([a-z0-9-]+)\s*$", archive.read(name).decode()
                    )
                    require(match is not None, "Invalid packaged skill frontmatter")
                    assert match is not None
                    skill_names.add(match.group(1))
            root = next(
                (
                    name
                    for name in names
                    if name == "plugin.json"
                    or name.endswith("/plugin.json")
                    and "/.claude-plugin/" not in name
                ),
                "",
            )
            require(bool(root), "Portable plugin manifest missing")
            version = object_value(json.loads(archive.read(root)))["version"]
        receipt = {
            "kind": "zip",
            "sha256": hashlib.sha256(package.read_bytes()).hexdigest(),
            "version": version,
        }
    else:
        base = ROOT / str(manifest["package"])
        skill_names = {
            path.parent.name for path in (base / "skills").glob("*/SKILL.md")
        }
        receipt = {
            "kind": "source-tree",
            "version": object_value(json.loads((base / "plugin.json").read_text()))[
                "version"
            ],
        }
    require(
        skill_names == expected,
        "Packaged skill inventory differs from executable scenario map",
    )
    return {**receipt, "skills": sorted(skill_names)}


async def run(args: argparse.Namespace) -> int:
    require(
        os.name == "posix", "This acceptance runner requires POSIX owned process groups"
    )
    output = args.output.resolve()
    require(
        not output.exists(), "Report directory already exists; preserve earlier runs"
    )
    output.mkdir(parents=True, mode=0o700)
    manifest = object_value(
        json.loads(Path(__file__).with_name("scenarios.json").read_text())
    )
    checks = Checks()
    began = time.monotonic()
    package_info: dict[str, object] = {}
    try:
        package_info = inventory(args.plugin_zip, manifest)
        save_json(
            output / "started.json",
            {"mode": args.mode, "status": "running", "package": package_info},
        )
        with tempfile.TemporaryDirectory(prefix="citation-e2e-") as temporary:
            work = Path(temporary).resolve()
            if args.mode == "offline":
                for label, workflow in (
                    ("process", run_process_checks),
                    ("cli", run_cli),
                ):
                    stage = work / label
                    stage.mkdir()
                    async with asyncio.timeout(480):
                        await workflow(stage, checks)
                    save_json(
                        output / (label + ".json"),
                        {"status": "passed", "checks": list(checks.results)},
                    )
                stage = work / "hosted"
                stage.mkdir()
                async with asyncio.timeout(480):
                    await run_local(stage, checks, manifest)
                boundary = "Real local CLI/Git/LFS/Citation HTTP/workers; GitHub and entitlement provider responses are fixtures, not real Ory/GitHub acceptance."
            else:
                require(
                    args.credentials_file is not None,
                    "Live mode requires a0600 credentials file for two authorized accounts",
                )
                primary, secondary = load_credentials(args.credentials_file)
                client = Client(live_base(args.base_url), primary)
                try:
                    async with asyncio.timeout(480):
                        await hosted_flow(client, secondary, checks, manifest)
                finally:
                    await client.close()
                boundary = "Real hosted HTTP with primary OAuth and separately authorized second account; not a native installed assistant or provider review. No CLI/skill behavior execution is claimed by this mode alone."
        completed = {str(item["id"]) for item in checks.results}
        required_raw = manifest[args.mode + "_required"]
        require(isinstance(required_raw, list), "Invalid required scenario list")
        assert isinstance(required_raw, list)
        required = {string(item) for item in required_raw}
        require(
            required <= completed,
            "Requested mode has uncovered scenarios: "
            + ", ".join(sorted(required - completed)),
        )
        save_json(
            output / "report.json",
            {
                "status": "passed",
                "mode": args.mode,
                "seconds": round(time.monotonic() - began, 3),
                "package": package_info,
                "checks": checks.results,
                "metadata": checks.metadata,
                "required_checks": sorted(required),
                "uncovered": [],
                "boundary": boundary,
                "skill_workflow_coverage": manifest["skills"]
                if args.mode == "offline"
                else {},
                "agent_behavior": "Not executed by this deterministic suite. Configured-model agent reports are separate evidence.",
                "semantic_support": "Not inferred from literal matching, hash checks or lexical scores.",
            },
        )
        print(f"Citation {args.mode}: PASS ({len(checks.results)} checks)")
        return 0
    except Exception as error:
        save_json(
            output / "report.json",
            {
                "status": "failed",
                "mode": args.mode,
                "seconds": round(time.monotonic() - began, 3),
                "package": package_info,
                "checks": checks.results,
                "failure_kind": type(error).__name__,
                "metadata": checks.metadata,
                "failure": str(error),
            },
        )
        print(
            f"Citation {args.mode}: FAIL ({type(error).__name__}); inspect the new report",
            file=sys.stderr,
        )
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("offline", "live"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plugin-zip", type=Path)
    parser.add_argument("--credentials-file", type=Path)
    parser.add_argument("--base-url", default="https://citation-audit.aileron-tech.com")
    raise SystemExit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()
