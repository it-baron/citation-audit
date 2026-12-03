"""REQ-006: Explicit library onboarding through the real MCP stdio protocol."""

import json
import os
import selectors
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from citation_audit.library import initialize_library
from citation_audit.mcp_server import TOOLS


class ProtocolClient:
    def __init__(self, config, cwd, *extra):
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "citation_audit.mcp_server",
                "--configured",
                "--connection-config",
                str(config),
                *extra,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=cwd,
            env=environment,
        )
        self.identifier = 0
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.process.stdout, selectors.EVENT_READ)

    def close(self):
        self.selector.close()
        if self.process.stdin is not None:
            self.process.stdin.close()
            self.process.stdin = None
        try:
            self.process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.communicate(timeout=10)
            raise AssertionError("MCP did not stop after stdin closed") from None

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def request(self, method, params=None):
        self.identifier += 1
        self.send(
            {
                "jsonrpc": "2.0",
                "id": self.identifier,
                "method": method,
                "params": params or {},
            }
        )
        if not self.selector.select(timeout=20):
            raise AssertionError("MCP response timed out")
        line = self.process.stdout.readline()
        if not line:
            raise AssertionError("MCP exited: " + self.process.stderr.read())
        reply = json.loads(line)
        if reply.get("id") != self.identifier:
            raise AssertionError("Unexpected response identifier")
        return reply

    def initialize(self):
        reply = self.request(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "synthetic-setup-test", "version": "1"},
            },
        )
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return reply

    def call(self, name, **arguments):
        return self.request("tools/call", {"name": name, "arguments": arguments})


class McpSetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.cwd = self.root / "unrelated working directory"
        self.cwd.mkdir()
        self.config = self.root / "settings/connection.json"

    def start(self):
        client = ProtocolClient(self.config, self.cwd)
        self.addCleanup(client.close)
        client.initialize()
        return client

    def payload(self, reply, *, failed=False):
        self.assertNotIn("error", reply, reply)
        result = reply["result"]
        self.assertEqual(result["isError"], failed, result)
        self.assertEqual(
            json.loads(result["content"][0]["text"]), result["structuredContent"]
        )
        return result["structuredContent"]

    def source(self, name, text):
        path = self.root / name
        path.write_text(text)
        return path

    def test_unconfigured_startup_exposes_setup_and_gates_all_library_tools(self):
        # REQ-006: Installing the plugin must not select or create a cwd library.
        client = self.start()
        definitions = client.request("tools/list")["result"]["tools"]
        self.assertEqual(len(definitions), 12)
        names = {row["name"]: row for row in definitions}
        self.assertTrue(names["get_library_connection"]["annotations"]["readOnlyHint"])
        self.assertFalse(names["configure_library"]["annotations"]["readOnlyHint"])
        self.assertFalse(names["configure_library"]["annotations"]["destructiveHint"])
        self.assertEqual(
            [row for row in definitions if row["name"] in {t["name"] for t in TOOLS}],
            list(TOOLS),
        )
        status = self.payload(client.call("get_library_connection"))
        self.assertEqual(status["status"], "setup_required")
        self.assertTrue(status["actions"])
        arguments = {
            "search_quotes": {},
            "list_documents": {},
            "get_document": {"id": "missing"},
            "get_quote": {"id": "missing"},
            "get_quote_context": {"quote_id": "missing"},
            "verify_quote": {"text": "Source wording."},
            "search_evidence_graph": {"graph_path": "graph.json"},
            "get_bibliography": {},
            "index_document": {
                "path": str(self.source("source.txt", "Source wording."))
            },
            "audit_references": {"document_path": "missing.docx"},
        }
        for name, args in arguments.items():
            with self.subTest(tool=name):
                self.assertEqual(
                    self.payload(client.call(name, **args), failed=True)["status"],
                    "setup_required",
                )
        self.assertEqual(list(self.cwd.iterdir()), [])
        self.assertFalse(self.config.exists())

    def test_create_import_connect_context_and_audit_follow_selected_library(self):
        # REQ-006: A live connection switch affects ingestion, search, context and legacy audit.
        client = self.start()
        first = self.root / "first library"
        created = self.payload(
            client.call("configure_library", mode="create", library_path=str(first))
        )
        self.assertEqual(created["status"], "ready")
        self.assertEqual(created["library_root"], str(first))
        self.assertEqual(
            self.payload(client.call("search_quotes", query="alpha"))["total"], 0
        )
        a = self.source(
            "first.txt", "Alpha researchers record literal checking evidence."
        )
        self.payload(client.call("index_document", path=str(a), title="First source"))
        self.assertEqual(
            self.payload(client.call("search_quotes", query="Alpha"))["total"], 1
        )

        second = self.root / "arbitrary parent/second library"
        initialize_library(second)
        (second / "data").rename(second / "legacy-registry")
        policy = second / "policy.json"
        policy.write_text(
            json.dumps({"schema_version": 1, "registry_data": "legacy-registry"})
        )
        before = {
            p.name: p.read_bytes()
            for p in (second / "legacy-registry").glob("*.sqlite")
        }
        connected = self.payload(
            client.call(
                "configure_library",
                mode="connect",
                library_path=str(second),
                policy_path=str(policy),
            )
        )
        self.assertEqual(connected["library_root"], str(second))
        self.assertEqual(connected["registry_data"], "legacy-registry")
        self.assertFalse((second / "data").exists())
        self.assertEqual(
            before,
            {
                p.name: p.read_bytes()
                for p in (second / "legacy-registry").glob("*.sqlite")
            },
        )
        self.assertEqual(
            self.payload(client.call("search_quotes", query="Alpha"))["total"], 0
        )
        b = self.source(
            "second.txt", "Beta researchers preserve evidence for their colleagues."
        )
        imported = self.payload(
            client.call(
                "index_document",
                path=str(b),
                title="Second source",
                doi="10.1234/second",
            )
        )
        found = self.payload(client.call("search_quotes", query="Beta"))
        self.assertEqual(found["total"], 1)
        quote_id = found["records"][0]["id"]
        context = self.payload(client.call("get_quote_context", quote_id=quote_id))
        self.assertEqual(context["selected"]["text"], b.read_text())
        self.assertEqual(context["source"]["id"], imported["document_id"])
        documents = self.payload(client.call("list_documents"))["documents"]
        self.assertEqual([d["id"] for d in documents], [imported["document_id"]])
        xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        for text in (
            "Claim [1].",
            "References",
            "[1] Second source. https://doi.org/10.1234/second",
        ):
            xml += "<w:p><w:r><w:t>" + text + "</w:t></w:r></w:p>"
        with zipfile.ZipFile(second / "draft.docx", "w") as archive:
            archive.writestr("word/document.xml", xml + "</w:body></w:document>")
        audit = self.payload(
            client.call("audit_references", document_path="draft.docx")
        )
        self.assertEqual(audit["references_registered"], 1)
        restarted = self.start()
        self.assertEqual(
            self.payload(restarted.call("get_library_connection"))["library_root"],
            str(second),
        )
        self.assertEqual(
            self.payload(restarted.call("search_quotes", query="Beta"))["total"], 1
        )
        self.assertEqual(list(self.cwd.iterdir()), [])

    def test_failed_switch_preserves_previous_selection_and_configuration(self):
        # REQ-006: An invalid connection never replaces a usable library or initializes it.
        client = self.start()
        selected = self.root / "selected"
        self.payload(
            client.call("configure_library", mode="create", library_path=str(selected))
        )
        before = self.config.read_bytes()
        wrong = self.root / "not a library"
        wrong.mkdir()
        failure = self.payload(
            client.call("configure_library", mode="connect", library_path=str(wrong)),
            failed=True,
        )
        self.assertEqual(failure["status"], "setup_required")
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(
            self.payload(client.call("get_library_connection"))["library_root"],
            str(selected),
        )
        self.assertEqual(self.payload(client.call("list_documents"))["documents"], [])
        self.assertEqual(list(wrong.iterdir()), [])

    def test_malformed_config_remains_repairable_without_cwd_fallback(self):
        # REQ-006: Bad saved settings leave protocol and explicit setup available.
        self.config.parent.mkdir()
        self.config.write_text('{"schema_version":')
        client = self.start()
        status = self.payload(client.call("get_library_connection"))
        self.assertEqual(status["status"], "setup_required")
        self.assertTrue(status["message"])
        self.assertEqual(
            self.payload(client.call("list_documents"), failed=True)["status"],
            "setup_required",
        )
        selected = self.root / "repaired"
        self.assertEqual(
            self.payload(
                client.call(
                    "configure_library", mode="create", library_path=str(selected)
                )
            )["status"],
            "ready",
        )
        self.assertEqual(list(self.cwd.iterdir()), [])

    def test_setup_arguments_reject_unknown_modes_empty_paths_and_extra_fields(self):
        # REQ-006: Invalid tool parameters are rejected before filesystem operations.
        client = self.start()
        for args in (
            {"mode": "delete", "library_path": str(self.root / "unused")},
            {"mode": "create", "library_path": ""},
            {
                "mode": "connect",
                "library_path": str(self.root / "unused"),
                "policy_path": "",
            },
            {"mode": "create", "library_path": 4},
            {"mode": "create", "library_path": "somewhere", "overwrite": True},
            {"library_path": "somewhere"},
        ):
            with self.subTest(args=args):
                self.assertEqual(
                    client.call("configure_library", **args)["error"]["code"], -32602
                )
        self.assertFalse(self.config.exists())

    def test_configured_library_preserves_empty_quote_tool_error(self):
        # REQ-006: Onboarding preserves existing library tool-error response shapes.
        client = self.start()
        self.payload(
            client.call(
                "configure_library",
                mode="create",
                library_path=str(self.root / "library"),
            )
        )
        reply = client.call("verify_quote", text="")
        self.assertNotIn("error", reply, reply)
        self.assertTrue(reply["result"]["isError"])
        self.assertTrue(reply["result"]["content"][0]["text"])

    def test_conflicting_launch_modes_are_rejected_before_selecting_a_library(self):
        # REQ-006: Explicit roots cannot silently override the configured library.
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        for arguments in (
            ["--configured", "--root", str(self.root / "unselected")],
            ["--configured", "--policy", str(self.root / "missing-policy.json")],
            ["--connection-config", str(self.config)],
        ):
            with self.subTest(arguments=arguments):
                process = subprocess.run(
                    [sys.executable, "-m", "citation_audit.mcp_server", *arguments],
                    input="",
                    capture_output=True,
                    text=True,
                    timeout=20,
                    cwd=self.cwd,
                    env=environment,
                )
                self.assertEqual(process.returncode, 2)
                self.assertIn("error:", process.stderr)
                self.assertEqual(process.stdout, "")
        self.assertEqual(list(self.cwd.iterdir()), [])
        self.assertFalse(self.config.exists())

    def test_external_cli_selection_is_visible_to_next_library_call_without_restart(
        self,
    ):
        # REQ-006: Setup/export outside this process changes the next import destination.
        client = self.start()
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])

        def configure(mode, root):
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "citation_audit.cli",
                    "setup",
                    mode,
                    str(root),
                    "--config",
                    str(self.config),
                ],
                text=True,
                capture_output=True,
                timeout=30,
                cwd=self.cwd,
                env=environment,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

        first, second = self.root / "external first", self.root / "external second"
        configure("create", first)
        self.assertEqual(self.payload(client.call("list_documents"))["documents"], [])
        a = self.source("external-a.txt", "Alpha external connection source.")
        self.payload(client.call("index_document", path=str(a)))
        before = {
            str(p.relative_to(first)): p.read_bytes()
            for p in first.rglob("*")
            if p.is_file()
        }
        configure("create", second)
        b = self.source("external-b.txt", "Beta external connection source.")
        self.payload(client.call("index_document", path=str(b)))
        self.assertEqual(
            self.payload(client.call("search_quotes", query="Alpha"))["total"], 0
        )
        self.assertEqual(
            self.payload(client.call("search_quotes", query="Beta"))["total"], 1
        )
        self.assertEqual(
            self.payload(client.call("get_library_connection"))["library_root"],
            str(second),
        )
        self.assertEqual(
            before,
            {
                str(p.relative_to(first)): p.read_bytes()
                for p in first.rglob("*")
                if p.is_file()
            },
        )
        configure("connect", first)
        self.assertEqual(
            self.payload(client.call("get_library_connection"))["library_root"],
            str(first),
        )
        self.assertEqual(
            self.payload(client.call("search_quotes", query="Alpha"))["total"], 1
        )
        self.assertEqual(
            self.payload(client.call("search_quotes", query="Beta"))["total"], 0
        )
        self.assertEqual(list(self.cwd.iterdir()), [])

    def test_invalid_external_configuration_gates_tools_instead_of_using_old_selection(
        self,
    ):
        # REQ-006: Changed invalid configuration must not silently write to a stale library.
        client = self.start()
        first = self.root / "previous library"
        self.payload(
            client.call("configure_library", mode="create", library_path=str(first))
        )
        self.config.write_text('{"schema_version":')
        source = self.source(
            "never-imported.txt", "Do not send this to an old selection."
        )
        failed = self.payload(
            client.call("index_document", path=str(source)), failed=True
        )
        self.assertEqual(failed["status"], "setup_required")
        self.assertEqual(
            self.payload(client.call("get_library_connection"))["status"],
            "setup_required",
        )
        self.assertFalse((first / "research/uploads/index.sqlite").exists())


if __name__ == "__main__":
    unittest.main()
