"""Unit tests for node_identity (pure, no Flask)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "kytran_system_operations", "services"))
from node_identity import node_identity, DEFAULT_ORG_SLUG  # noqa: E402


class NodeIdentityTests(unittest.TestCase):
    def test_defaults(self):
        ident = node_identity({})
        self.assertEqual(ident["org_slug"], DEFAULT_ORG_SLUG)
        self.assertEqual(ident["label"], "")
        self.assertFalse(ident["support_opt_in"])
        self.assertEqual(ident["version"], "1.0.0")

    def test_values(self):
        ident = node_identity({
            "KSO_ORG_SLUG": "acme-corp",
            "KSO_NODE_LABEL": "ACME - KSO",
            "KSO_SUPPORT_OPT_IN": "true",
            "KSO_VERSION": "1.2.3",
        })
        self.assertEqual(ident["org_slug"], "acme-corp")
        self.assertEqual(ident["label"], "ACME - KSO")
        self.assertTrue(ident["support_opt_in"])
        self.assertEqual(ident["version"], "1.2.3")

    def test_truthy_variants(self):
        for v in ("1", "TRUE", "yes", "On"):
            self.assertTrue(node_identity({"KSO_SUPPORT_OPT_IN": v})["support_opt_in"], v)
        for v in ("0", "false", "no", "", "off"):
            self.assertFalse(node_identity({"KSO_SUPPORT_OPT_IN": v})["support_opt_in"], v)

    def test_whitespace_is_trimmed(self):
        ident = node_identity({"KSO_ORG_SLUG": "  acme  ", "KSO_NODE_LABEL": " n1 "})
        self.assertEqual(ident["org_slug"], "acme")
        self.assertEqual(ident["label"], "n1")

    def test_reads_os_environ_by_default(self):
        old = os.environ.get("KSO_ORG_SLUG")
        os.environ["KSO_ORG_SLUG"] = "from-env"
        try:
            self.assertEqual(node_identity()["org_slug"], "from-env")
        finally:
            if old is None:
                os.environ.pop("KSO_ORG_SLUG", None)
            else:
                os.environ["KSO_ORG_SLUG"] = old


if __name__ == "__main__":
    unittest.main()
