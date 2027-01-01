import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from scripts.catalog import common
from scripts.publication import github
from scripts.publication.exchange import publish


SHA = "a" * 40


def archive(sha, *, broken=False):
    data = BytesIO()
    with ZipFile(data, "w") as bundle:
        for name in github.RESOURCES:
            content = "[]" if name.startswith("data/") else name
            if broken and name == "data/sessions.json":
                content = "invalid"
            bundle.writestr(f"hvkurs-{sha}/{name}", content)
        bundle.writestr(f"hvkurs-{sha}/scripts/ignored.py", "unused")
    data.seek(0)
    return data


class GitHubTest(unittest.TestCase):
    def setUp(self):
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.main = self.enterContext(patch.object(github, "main_sha", return_value=SHA))
        self.get = self.enterContext(patch.object(github, "urlopen", return_value=archive(SHA)))

    def test_one_commit_offline_and_reuse(self):
        folder = github.snapshot(self.cache)
        self.assertEqual(folder.name, SHA)
        self.assertIn(SHA, self.get.call_args.args[0])
        self.assertFalse((folder / "scripts").exists())
        self.assertEqual(github.snapshot(self.cache), folder)
        self.get.assert_called_once()
        self.main.side_effect = OSError("offline")
        self.assertEqual(github.snapshot(self.cache), folder)
        self.main.reset_mock()
        self.assertEqual(github.snapshot(self.cache, offline=True), folder)
        self.main.assert_not_called()
        (folder / "site/app.js").write_text("changed")
        with self.assertRaisesRegex(ValueError, "modified"):
            github.cached(self.cache)

    def test_bad_update_keeps_previous_snapshot(self):
        folder = github.snapshot(self.cache)
        self.main.return_value = "b" * 40
        self.get.return_value = archive(self.main.return_value, broken=True)
        with self.assertRaises(ValueError):
            github.snapshot(self.cache)
        self.assertEqual(github.cached(self.cache), folder)

    def test_no_silent_empty_baseline_or_local_publish(self):
        with self.assertRaisesRegex(ValueError, "No cached"):
            github.snapshot(self.cache, offline=True)
        with patch.multiple(common, WORKSPACE=self.cache, SITE_ROOT=None):
            with self.assertRaisesRegex(ValueError, "HVKURS_SITE"):
                publish(self.cache)
        self.get.assert_not_called()

    @patch.dict(os.environ, GH_TOKEN="test-only")
    @patch.object(github, "api")
    def test_submit_paths_and_stale_base(self, api):
        files = {name: b"[]" for name in common.PUBLIC_FILES}
        files["manifest.json"] = b"private"
        with self.assertRaisesRegex(ValueError, "main changed"):
            github.submit("b" * 40, files)
        api.assert_not_called()
        api.side_effect = [{"tree": {"sha": "base"}}, {"sha": "tree"}, {"sha": "commit"},
                           {}, {"html_url": "test-url"}]
        result = github.submit(SHA, files)
        self.assertEqual(result["url"], "test-url")
        tree = api.call_args_list[1].args[1]
        self.assertEqual(tree["base_tree"], "base")
        self.assertEqual([item["path"] for item in tree["tree"]],
                         [f"data/{name}" for name in common.PUBLIC_FILES])
        self.assertEqual(api.call_args_list[2].args[1]["parents"], [SHA])
        self.assertTrue(api.call_args_list[3].args[1]["ref"].startswith("refs/heads/catalog/"))
        self.assertEqual(api.call_args_list[4].args[1]["base"], "main")
