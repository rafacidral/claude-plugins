"""Tests for hooks/session_start.py (run as subprocesses, like Claude Code does)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "hooks" / "session_start.py"
CONTEXT = ROOT / "context"
MODES = ("padrao", "lite", "full")

NOTE = ("\n\nNote: this session runs on {model}, not Opus. The orchestrator role works best "
        "on Opus: switch with /model opus, or run the model-routing setup skill.")


def read(name):
    return (CONTEXT / name).read_text(encoding="utf-8-sig").rstrip()


def expected(mode):
    return read("rule-base.md") + "\n\n" + read("mode-%s.md" % mode)


class SessionStartTests(unittest.TestCase):
    def run_hook(self, payload=None, env=None, script=SCRIPT, raw=None):
        """Return (stdout text, parsed JSON or None). Asserts a clean exit."""
        full = {k: v for k, v in os.environ.items() if not k.startswith("MODEL_ROUTING_")}
        full.update(env or {})
        stdin = raw if raw is not None else json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        p = subprocess.run([sys.executable, "-I", str(script)], input=stdin, env=full,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        out = p.stdout.decode("utf-8")
        return out, (json.loads(out) if out.strip() else None)

    def context_of(self, payload=None, env=None):
        _, data = self.run_hook(payload, env)
        self.assertIsNotNone(data, "expected output, got none")
        return data["hookSpecificOutput"]["additionalContext"]

    def test_output_shape(self):
        _, data = self.run_hook({"source": "startup", "cwd": "x"})
        self.assertEqual(list(data), ["hookSpecificOutput"])
        h = data["hookSpecificOutput"]
        self.assertEqual(h["hookEventName"], "SessionStart")
        self.assertEqual(set(h), {"hookEventName", "additionalContext"})

    def test_base_and_mode_text_per_mode(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                text = self.context_of({}, {"MODEL_ROUTING_MODE": mode})
                self.assertEqual(text, expected(mode))
                self.assertIn("## Mode: %s" % mode, text)
                self.assertTrue(text.startswith("# model-routing"))

    def test_default_is_padrao(self):
        self.assertEqual(self.context_of({}), expected("padrao"))

    def test_mode_case_insensitive(self):
        self.assertEqual(self.context_of({}, {"MODEL_ROUTING_MODE": " LiTe "}), expected("lite"))

    def test_invalid_mode_falls_back_to_padrao(self):
        for bad in ("bogus", "", "../full", "full lite"):
            with self.subTest(mode=bad):
                self.assertEqual(self.context_of({}, {"MODEL_ROUTING_MODE": bad}), expected("padrao"))

    def test_inject_off_prints_nothing(self):
        out, data = self.run_hook({}, {"MODEL_ROUTING_INJECT": "0"})
        self.assertEqual(out, "")
        self.assertIsNone(data)

    def test_inject_other_values_stay_on(self):
        for value in ("1", "", "off"):
            with self.subTest(value=value):
                self.assertEqual(self.context_of({}, {"MODEL_ROUTING_INJECT": value}), expected("padrao"))

    def test_note_for_non_opus_models(self):
        for model in ("claude-sonnet-5-5", "haiku", "claude-haiku-5-5", "sonnet[1m]"):
            for mode in MODES:
                with self.subTest(model=model, mode=mode):
                    text = self.context_of({"model": model}, {"MODEL_ROUTING_MODE": mode})
                    self.assertEqual(text, expected(mode) + NOTE.format(model=model))
                    self.assertTrue(text.endswith("or run the model-routing setup skill."))

    def test_no_note_for_opus_or_fable(self):
        for model in ("opus", "claude-opus-5", "Claude-Opus-5[1m]", "fable", "claude-fable-1"):
            with self.subTest(model=model):
                self.assertEqual(self.context_of({"model": model}), expected("padrao"))

    def test_no_note_without_usable_model(self):
        for payload in ({}, {"model": ""}, {"model": "  "}, {"model": None}, {"model": 5},
                        {"model": ["sonnet"]}):
            with self.subTest(payload=payload):
                self.assertEqual(self.context_of(payload), expected("padrao"))

    def test_deterministic(self):
        payload = {"model": "claude-sonnet-5-5", "source": "startup"}
        first, _ = self.run_hook(payload)
        second, _ = self.run_hook(payload)
        self.assertEqual(first, second)

    def test_non_ascii_survives(self):
        # Output is UTF-8 with real characters (ensure_ascii=False), not \u escapes.
        out, data = self.run_hook({"model": "modelo-ação"})
        self.assertIn("modelo-ação", out)
        self.assertIn("modelo-ação", data["hookSpecificOutput"]["additionalContext"])

    def test_malformed_stdin_is_fail_open(self):
        for raw in (b"", b"not json", b"{", b"\xff\xfe"):
            with self.subTest(raw=raw):
                out, _ = self.run_hook(raw=raw)
                self.assertEqual(out, "")

    def test_non_object_json_still_injects(self):
        out, data = self.run_hook(raw=b"[]")
        self.assertEqual(data["hookSpecificOutput"]["additionalContext"], expected("padrao"))

    def test_missing_context_files_is_fail_open(self):
        tmp = Path(tempfile.mkdtemp(prefix="mr-session-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "hooks").mkdir()
        shutil.copy(SCRIPT, tmp / "hooks" / "session_start.py")
        out, _ = self.run_hook({}, script=tmp / "hooks" / "session_start.py")
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
