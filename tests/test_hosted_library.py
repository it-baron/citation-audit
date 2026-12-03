"""REQ-009: hosted libraries isolate separate platform accounts."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from citation_audit.api import ResearchAPI
from citation_audit.hosted_library import account_library


class HostedLibraryTests(unittest.TestCase):
    def test_account_libraries_isolate_uploads_and_survive_reopen(self):
        # REQ-009: Tenant B cannot read Tenant A's uploaded passages.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = ResearchAPI(account_library(root, "account-a"))
            b = ResearchAPI(account_library(root, "account-b"))
            doc = a.upload("sample.txt", b"Tenant alpha synthetic passage.")
            self.assertEqual(a.search("alpha")["total"], 1)
            self.assertEqual(b.search("alpha")["total"], 0)
            with self.assertRaises(KeyError):
                b.document(doc["document_id"])
            self.assertEqual(
                ResearchAPI(account_library(root, "account-a")).search("alpha")[
                    "total"
                ],
                1,
            )

    def test_concurrent_initialization_and_untrusted_account_text(self):
        # REQ-009: Account identity is never interpreted as a filesystem path.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with ThreadPoolExecutor(max_workers=4) as executor:
                stores = list(
                    executor.map(lambda _: account_library(root, "../tenant"), range(4))
                )
            self.assertEqual(len({s.root for s in stores}), 1)
            self.assertEqual(stores[0].root.parent, root.resolve())
            self.assertEqual(ResearchAPI(stores[0]).documents(), {"documents": []})

    def test_tenant_symlink_is_rejected(self):
        # REQ-009: A misconfigured tenant directory cannot expose another library.
        import hashlib

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "other"
            target.mkdir()
            (root / hashlib.sha256(b"account-a").hexdigest()).symlink_to(target)
            with self.assertRaises(ValueError):
                account_library(root, "account-a")
