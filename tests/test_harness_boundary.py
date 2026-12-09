"""Keep the v0 harness separate from the lab controller."""

import ast
import unittest
from pathlib import Path


ADAPTER = Path(__file__).resolve().parents[1] / "anl4" / "harness" / "adapters" / "deepagents"


class HarnessBoundaryTest(unittest.TestCase):
    def test_adapter_imports_only_contract_and_its_own_modules(self):
        for path in ADAPTER.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("anl4."):
                    self.assertEqual(node.module, "anl4.harness.contract", path.name)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(alias.name.startswith("anl4.network"), path.name)


if __name__ == "__main__":
    unittest.main()
