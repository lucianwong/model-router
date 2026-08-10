#!/usr/bin/env python3
"""model-router-pi 单元测试：python3 -m unittest discover -s tests"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location(
    "model_router_pi",
    os.path.join(os.path.dirname(__file__), "..", "model-router-pi.py"),
)
assert SPEC is not None and SPEC.loader is not None
mrp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mrp)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = os.path.join(self.tmp.name, "settings.json")
        self.agents_dir = os.path.join(self.tmp.name, "agents")
        with open(self.settings, "w") as f:
            json.dump({"theme": "dark", "packages": ["npm:pi-subagents"]}, f)

    def tearDown(self):
        self.tmp.cleanup()

    def run_set(self, argv):
        parser_args = ["--settings", self.settings, "--agents-dir", self.agents_dir, "set"] + argv
        sys.argv = ["model-router-pi"] + parser_args
        return mrp.main()

    def read_settings(self):
        with open(self.settings) as f:
            return json.load(f)


class TestParseModel(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(mrp.parse_model("kimi-coding/k3"), ("kimi-coding", "k3", None))

    def test_with_thinking(self):
        self.assertEqual(mrp.parse_model("kimi-coding/k3:max"), ("kimi-coding", "k3", "max"))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            mrp.parse_model("no-slash")
        with self.assertRaises(ValueError):
            mrp.parse_model("a/b:bogus")


class TestSet(Base):
    def test_main_and_sub_written(self):
        rc = self.run_set(["--main", "zai-coding-cn/glm-5.2:max",
                           "--sub", "zai-coding-cn/glm-5.2,kimi-coding/k3,deepseek/deepseek-v4-flash"])
        self.assertEqual(rc, 0)
        s = self.read_settings()
        self.assertEqual(s["defaultProvider"], "zai-coding-cn")
        self.assertEqual(s["defaultModel"], "glm-5.2")
        self.assertEqual(s["defaultThinkingLevel"], "max")
        sub = s["subagents"]
        self.assertEqual(sub["defaultModel"], "zai-coding-cn/glm-5.2")
        self.assertEqual(sub["agentOverrides"]["reviewer"]["thinking"], "max")
        self.assertEqual(sub["agentOverrides"]["worker"]["thinking"], "high")
        self.assertEqual(sub["agentOverrides"]["worker"]["fallbackModels"],
                         ["kimi-coding/k3", "deepseek/deepseek-v4-flash"])
        self.assertIn("纯文本约束", sub["agentOverrides"]["scout"]["systemPrompt"])
        self.assertFalse(sub["watchdog"]["enabled"])
        # 未相关字段保留
        self.assertEqual(s["theme"], "dark")
        self.assertEqual(s["packages"], ["npm:pi-subagents"])

    def test_main_model_appended_as_final_subagent_fallback(self):
        rc = self.run_set(["--main", "main/strong:max",
                           "--sub", "sub/primary,sub/fallback"])
        self.assertEqual(rc, 0)
        fallbacks = self.read_settings()["subagents"]["agentOverrides"]["worker"]["fallbackModels"]
        self.assertEqual(fallbacks, ["sub/fallback", "main/strong"])

    def test_main_model_not_duplicated_when_already_in_pool(self):
        rc = self.run_set(["--main", "main/strong:max",
                           "--sub", "sub/primary,main/strong"])
        self.assertEqual(rc, 0)
        fallbacks = self.read_settings()["subagents"]["agentOverrides"]["worker"]["fallbackModels"]
        self.assertEqual(fallbacks, ["main/strong"])

    def test_backup_created(self):
        self.run_set(["--main", "a/b", "--sub", "a/b"])
        backups = [f for f in os.listdir(self.tmp.name) if f.startswith("settings.json.bak-")]
        self.assertEqual(len(backups), 1)

    def test_specialist_files(self):
        rc = self.run_set(["--main", "a/b", "--sub", "a/b,c/d",
                           "--frontend", "kimi-coding/k3:max",
                           "--backend", "deepseek/deepseek-v4-flash"])
        self.assertEqual(rc, 0)
        with open(os.path.join(self.agents_dir, "frontend.md")) as f:
            fe = f.read()
        with open(os.path.join(self.agents_dir, "backend.md")) as f:
            be = f.read()
        self.assertIn("model: kimi-coding/k3", fe)
        self.assertIn("thinking: max", fe)
        self.assertIn("fallbackModels: a/b, c/d", fe)
        self.assertIn("model: deepseek/deepseek-v4-flash", be)
        self.assertIn("acceptanceRole: writer", be)

    def test_dry_run_writes_nothing(self):
        with open(self.settings) as f:
            before = f.read()
        rc = self.run_set(["--main", "a/b", "--sub", "a/b", "--frontend", "c/d", "--dry-run"])
        self.assertEqual(rc, 0)
        with open(self.settings) as f:
            after = f.read()
        self.assertEqual(after, before)
        self.assertFalse(os.path.exists(self.agents_dir))

    def test_invalid_model_rejected(self):
        rc = self.run_set(["--main", "bad", "--sub", "a/b"])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
