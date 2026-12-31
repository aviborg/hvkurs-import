import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.catalog.common import configured_paths


class ConfigurationTest(unittest.TestCase):
    def test_importer_env_and_shell_precedence(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        root = base / "hvkurs-import"
        root.mkdir()
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(configured_paths(root), (root, base / "hvkurs"))
            (root / ".env").write_text(
                "HVKURS_WORKSPACE=../hvkurs-cache\nHVKURS_SITE=../website\n",
                encoding="utf-8-sig",
            )
            self.assertEqual(configured_paths(root), (base / "hvkurs-cache", base / "website"))
            os.environ["HVKURS_WORKSPACE"] = str(base / "override")
            self.assertEqual(configured_paths(root)[0], base / "override")
