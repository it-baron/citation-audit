"""REQ-013: Descriptive tool metadata preserves the established request contract."""

import json
import re
import unittest
from pathlib import Path

from citation_audit.hosted_tools import TOOLS as HOSTED_TOOLS
from citation_audit.mcp_server import SETUP_TOOLS, TOOLS


def request_contract(value: object, context: str = "") -> object:
    if isinstance(value, dict):
        return {
            key: request_contract(item, key)
            for key, item in value.items()
            if context == "properties" or key not in ("description", "title")
        }
    if isinstance(value, list):
        return [request_contract(item) for item in value]
    return value


class ToolMetadataTests(unittest.TestCase):
    def test_hosted_descriptions_preserve_the_recorded_live_request_contract(
        self,
    ) -> None:
        # REQ-013: Names, input fields/types/bounds/defaults and safety hints stay compatible.
        receipt = (
            Path(__file__).resolve().parents[1]
            / "docs/e2e-receipts/2026-12-03-v1/live-diagnostic.json"
        )
        previous = json.loads(receipt.read_text())["metadata"]["tools"]
        current = json.loads(json.dumps(HOSTED_TOOLS))
        upload = next(item for item in current if item["name"] == "upload_document")
        # REQ-015: Only the explicitly agreed optional atomic operation is additive.
        operation = upload["inputSchema"]["properties"].pop("operation")
        self.assertNotIn("operation", upload["inputSchema"]["required"])
        self.assertEqual(operation["required"], ["name", "arguments"])
        self.assertFalse(operation["additionalProperties"])
        self.assertEqual(
            set(operation["properties"]["name"]["enum"]),
            {item["name"] for item in current if item["name"] != "upload_document"},
        )
        self.assertEqual(request_contract(current), request_contract(previous))
        self.assertEqual(
            request_contract(
                {
                    "properties": {
                        "title": {"type": "string", "description": "Publication title"}
                    }
                }
            ),
            {"properties": {"title": {"type": "string"}}},
        )

    def test_every_hosted_parameter_and_tool_has_bounded_readable_description(
        self,
    ) -> None:
        # REQ-013: Missing pagination/locator metadata must not become an undocumented default.
        for definition in HOSTED_TOOLS:
            with self.subTest(tool=definition["name"]):
                self.assertTrue(1 <= len(definition["title"].strip()) <= 40)
                self.assertTrue(1 <= len(definition["description"].strip()) <= 900)
                for name, field in definition["inputSchema"]["properties"].items():
                    with self.subTest(parameter=name):
                        self.assertTrue(field.get("description", "").strip())
        self.assertNotEqual(
            next(t for t in HOSTED_TOOLS if t["name"] == "search_quotes")[
                "inputSchema"
            ]["properties"]["page"]["description"],
            next(t for t in HOSTED_TOOLS if t["name"] == "search_quotes")[
                "inputSchema"
            ]["properties"]["pdf_page"]["description"],
        )

    def test_tool_handoffs_resolve_in_the_same_transport(self) -> None:
        # REQ-013: Hosted instructions cannot send a client to a local-only operation.
        pattern = re.compile(
            r"\b(?:get|list|search|verify|upload|index|audit|configure)_[a-z_]+\b"
        )
        for inventory in (HOSTED_TOOLS, TOOLS, TOOLS + SETUP_TOOLS):
            names = {definition["name"] for definition in inventory}
            for definition in inventory:
                descriptions = [definition["description"]] + [
                    field.get("description", "")
                    for field in definition["inputSchema"]["properties"].values()
                ]
                for description in descriptions:
                    self.assertLessEqual(set(pattern.findall(description)), names)
