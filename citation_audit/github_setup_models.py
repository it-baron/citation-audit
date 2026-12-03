"""Typed GitHub setup results and deterministic workflow rendering."""

import json
from dataclasses import dataclass
from typing import Literal, TypedDict


@dataclass(frozen=True)
class SetupProblem:
    code: str
    message: str
    actions: tuple[str, ...]


class SetupFailure(Exception):
    """An adapter failure with a stable machine-readable reason."""

    def __init__(self, code: str, message: str, *actions: str):
        self.problem = SetupProblem(code, message, tuple(actions))
        super().__init__(message)


@dataclass(frozen=True)
class RegisteredFile:
    path: str
    sha256: str


class GitHubReady(TypedDict):
    status: Literal["ready"]
    repository: str
    remote: str
    repository_url: str
    library: str
    registry_data: str
    snapshot: bool
    action_ref: str
    previous_library_root: str
    active_library_root: str
    created_paths: list[str]
    lfs_paths: list[str]
    next_commands: list[str]


class GitHubBlocked(TypedDict):
    status: Literal["blocked"]
    code: str
    message: str
    actions: list[str]
    created_paths: list[str]


GitHubResult = GitHubReady | GitHubBlocked


def render_workflow(
    documents: tuple[str, ...], library: str, policy: str, action_ref: str
) -> str:
    lines = [
        "name: Citation audit",
        "on:",
        "  push:",
        "  pull_request:",
        "  workflow_dispatch:",
        "permissions:",
        "  contents: read",
        "jobs:",
        "  audit:",
        "    runs-on: ubuntu-latest",
        "    timeout-minutes: 30",
        "    steps:",
        "      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "        with:",
        "          lfs: true",
        "      - name: Install PDF utilities",
        "        run: sudo apt-get update -qq && sudo apt-get install -y poppler-utils",
    ]
    for number, document in enumerate(documents, 1):
        lines.extend(
            [
                f"      - name: Audit document {number}",
                f"        uses: {action_ref}",
                "        with:",
                "          document: " + json.dumps(document),
                "          library: " + json.dumps(library),
                "          policy: " + json.dumps(policy),
                f"          output: citation-audit-reports/document-{number}.json",
                "          mode: observe",
            ]
        )
    lines.extend(
        [
            "      - name: Save audit reports",
            "        if: always()",
            "        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
            "        with:",
            "          name: citation-audit-reports",
            "          path: citation-audit-reports/",
            "          retention-days: 7",
        ]
    )
    return "\n".join(lines) + "\n"
