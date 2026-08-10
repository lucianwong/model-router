#!/usr/bin/env python3
"""model-router-claude 单元测试：python3 -m unittest discover -s tests"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

SPEC = importlib.util.spec_from_file_location(
    "model_router_claude",
    os.path.join(os.path.dirname(__file__), "..", "model-router-claude.py"),
)
assert SPEC is not None and SPEC.loader is not None
mrc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mrc)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = os.path.join(self.tmp.name, "settings.json")
        self.agents_dir = os.path.join(self.tmp.name, "agents")
        with open(self.settings, "w") as f:
            json.dump({"env": {"ANTHROPIC_AUTH_TOKEN": "test-token-value-abcdef1234"},
                       "enabledPlugins": {"x@y": True}}, f)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, argv):
        sys.argv = ["model-router-claude",
                    "--settings", self.settings, "--agents-dir", self.agents_dir] + argv
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = mrc.main()
        return rc, out.getvalue(), err.getvalue()

    def read_settings(self):
        with open(self.settings) as f:
            return json.load(f)


class TestSet(Base):
    def test_main_and_sub_written(self):
        rc, _, _ = self.run_cli(["set", "--main", "opus", "--sub", "sonnet"])
        self.assertEqual(rc, 0)
        s = self.read_settings()
        self.assertEqual(s["model"], "opus")
        self.assertEqual(s["env"]["CLAUDE_CODE_SUBAGENT_MODEL"], "sonnet")
        self.assertEqual(s["fallbackModel"], ["opus"])
        # 未相关字段保留
        self.assertEqual(s["env"]["ANTHROPIC_AUTH_TOKEN"], "test-token-value-abcdef1234")
        self.assertEqual(s["enabledPlugins"], {"x@y": True})

    def test_backup_created(self):
        self.run_cli(["set", "--main", "opus", "--sub", "sonnet"])
        backups = [f for f in os.listdir(self.tmp.name) if f.startswith("settings.json.bak-")]
        self.assertEqual(len(backups), 1)

    def test_specialist_files(self):
        rc, _, _ = self.run_cli(["set", "--main", "opus", "--sub", "sonnet",
                                 "--frontend", "k3", "--backend", "sonnet",
                                 "--text-only"])
        self.assertEqual(rc, 0)
        with open(os.path.join(self.agents_dir, "frontend.md")) as f:
            fe = f.read()
        with open(os.path.join(self.agents_dir, "backend.md")) as f:
            be = f.read()
        self.assertIn("model: k3", fe)
        self.assertIn("纯文本约束", fe)
        self.assertIn("model: sonnet", be)
        self.assertIn("name: backend", be)

    def test_no_text_only_by_default(self):
        self.run_cli(["set", "--main", "opus", "--sub", "sonnet", "--frontend", "k3"])
        with open(os.path.join(self.agents_dir, "frontend.md")) as f:
            fe = f.read()
        self.assertNotIn("纯文本约束", fe)

    def test_dry_run_writes_nothing_and_masks(self):
        with open(self.settings) as f:
            before = f.read()
        rc, out, _ = self.run_cli(["set", "--main", "opus", "--sub", "sonnet", "--dry-run"])
        self.assertEqual(rc, 0)
        with open(self.settings) as f:
            after = f.read()
        self.assertEqual(after, before)
        self.assertNotIn("test-token-value-abcdef1234", out)
        self.assertIn("…1234", out)

    def test_illegal_model_rejected(self):
        rc, _, _ = self.run_cli(["set", "--main", "bad model", "--sub", "sonnet"])
        self.assertEqual(rc, 2)


class TestStatus(Base):
    def test_status_masks_secrets(self):
        self.run_cli(["set", "--main", "opus", "--sub", "sonnet"])
        rc, out, _ = self.run_cli(["status"])
        self.assertEqual(rc, 0)
        self.assertNotIn("test-token-value-abcdef1234", out)
        self.assertIn("…1234", out)
        self.assertIn("model = opus", out)
        self.assertIn("CLAUDE_CODE_SUBAGENT_MODEL", out)
        self.assertIn("全局 fallback（best-effort）: opus", out)


if __name__ == "__main__":
    unittest.main()
