"""Tests for hooks/agent_guard.py (run as subprocesses, like Claude Code does)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "hooks" / "agent_guard.py"
LAUNCHER = ROOT / "hooks" / "run-python.sh"
MODES = ("padrao", "lite", "full")


def agent_file(path, model, frontmatter=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "name: x\ndescription: test agent\n"
    if model is not None:
        body += "model: %s\n" % model
    path.write_text(("---\n%s---\nBody.\n" % body) if frontmatter
                    else "Body.\nmodel: %s\n" % model, encoding="utf-8")


class GuardTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mr-guard-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.cwd = self.tmp / "project"
        self.home.mkdir()
        self.cwd.mkdir()

    def run_guard(self, payload, env=None, script=SCRIPT, raw=None):
        """Return (returncode, parsed stdout or None). Asserts clean exit."""
        full = {k: v for k, v in os.environ.items() if not k.startswith("MODEL_ROUTING_")}
        full["MODEL_ROUTING_HOME"] = str(self.home)
        full.update(env or {})
        stdin = raw if raw is not None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        p = subprocess.run([sys.executable, "-I", str(script)], input=stdin, env=full,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        out = p.stdout.decode("utf-8")
        return json.loads(out) if out.strip() else None

    def call(self, tool_input=None, env=None, tool_name="Agent", **extra):
        payload = {"tool_name": tool_name, "tool_input": tool_input or {}, "cwd": str(self.cwd)}
        payload.update(extra)
        return self.run_guard(payload, env)

    def assertDeny(self, out, *fragments):
        self.assertIsNotNone(out, "expected a deny, got no output")
        h = out["hookSpecificOutput"]
        self.assertEqual(h["hookEventName"], "PreToolUse")
        self.assertEqual(h["permissionDecision"], "deny")
        for f in fragments:
            self.assertIn(f, h["permissionDecisionReason"])

    def assertUpdate(self, out, model, **kept):
        self.assertIsNotNone(out, "expected an update, got no output")
        h = out["hookSpecificOutput"]
        self.assertEqual(h["hookEventName"], "PreToolUse")
        self.assertNotIn("permissionDecision", h)
        self.assertEqual(h["updatedInput"]["model"], model)
        for k, v in kept.items():
            self.assertEqual(h["updatedInput"][k], v)

    def mode(self, mode, **env):
        return dict(env, MODEL_ROUTING_MODE=mode)


class BasicTests(GuardTestCase):
    def test_non_agent_tool_ignored(self):
        self.assertIsNone(self.call({"command": "ls"}, tool_name="Bash"))
        self.assertIsNone(self.call({"subagent_type": "fork"}, tool_name="Read"))

    def test_task_tool_name_is_guarded(self):
        self.assertDeny(self.call({"model": "opus"}, tool_name="Task"), "opus")

    def test_guard_off(self):
        env = {"MODEL_ROUTING_GUARD": "0"}
        self.assertIsNone(self.call({"subagent_type": "fork"}, env))
        self.assertIsNone(self.call({"model": "opus"}, env))
        self.assertIsNone(self.call({}, self.mode("padrao", **env)))

    def test_fork_denied_in_every_mode(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertDeny(self.call({"subagent_type": "fork"}, self.mode(mode)),
                                "forks run on the session model")

    def test_fork_not_lifted_by_allow_opus(self):
        env = self.mode("padrao", MODEL_ROUTING_ALLOW_OPUS="1")
        self.assertDeny(self.call({"subagent_type": "fork"}, env), "forks")

    def test_haiku_and_sonnet_allowed(self):
        for mode in MODES:
            for model in ("haiku", "sonnet", "claude-haiku-5-5", "Claude-Sonnet-5-5"):
                with self.subTest(mode=mode, model=model):
                    self.assertIsNone(self.call({"model": model}, self.mode(mode)))

    def test_opus_denied_in_padrao(self):
        out = self.call({"model": "opus", "prompt": "Opus-reason: hard"}, self.mode("padrao"))
        self.assertDeny(out, "do not run on opus", "MODEL_ROUTING_ALLOW_OPUS=1")
        self.assertNotIn("Opus-reason", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_opus_without_reason_denied_in_lite_and_full(self):
        for mode in ("lite", "full"):
            with self.subTest(mode=mode):
                out = self.call({"model": "claude-opus-5", "prompt": "do it"}, self.mode(mode))
                self.assertDeny(out, "do not run on claude-opus-5", "Opus-reason: <why>")

    def test_opus_with_reason_allowed_in_lite_and_full(self):
        prompt = "Context.\n  Opus-reason: hard task, small context\nMore."
        for mode in ("lite", "full"):
            with self.subTest(mode=mode):
                self.assertIsNone(self.call({"model": "opus", "prompt": prompt}, self.mode(mode)))

    def test_empty_opus_reason_denied(self):
        out = self.call({"model": "opus", "prompt": "Opus-reason:   "}, self.mode("lite"))
        self.assertDeny(out)

    def test_fable_not_covered_by_opus_reason(self):
        out = self.call({"model": "fable", "prompt": "Opus-reason: why"}, self.mode("full"))
        self.assertDeny(out, "do not run on fable")

    def test_allow_opus_lifts(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                env = self.mode(mode, MODEL_ROUTING_ALLOW_OPUS="1")
                self.assertIsNone(self.call({"model": "opus"}, env))
                self.assertIsNone(self.call({"model": "fable"}, env))

    def test_allowed_models_override(self):
        out = self.call({"model": "sonnet"}, {"MODEL_ROUTING_ALLOWED_MODELS": "haiku"})
        self.assertDeny(out, "do not run on sonnet")
        env = {"MODEL_ROUTING_ALLOWED_MODELS": "Haiku, sonnet ,opus"}
        self.assertIsNone(self.call({"model": "opus"}, env))

    def test_mode_is_case_insensitive_and_invalid_means_padrao(self):
        self.assertIsNone(self.call({"model": "opus", "prompt": "Opus-reason: x"},
                                    self.mode("FULL")))
        for bad in ("bogus", ""):
            with self.subTest(mode=bad):
                self.assertDeny(self.call({}, self.mode(bad)), "name the model")
                self.assertDeny(self.call({"model": "opus", "prompt": "Opus-reason: x"},
                                          self.mode(bad)))


class NoModelTests(GuardTestCase):
    def test_unpinned_denied_in_padrao(self):
        out = self.call({"subagent_type": "general-purpose"}, self.mode("padrao"))
        self.assertDeny(out, "name the model", "model-routing:collector", "model-routing:executor")
        self.assertDeny(self.call({}))  # default mode is padrao

    def test_unpinned_updated_in_lite_and_full(self):
        for mode in ("lite", "full"):
            with self.subTest(mode=mode):
                tool_input = {"subagent_type": "general-purpose", "prompt": "p", "description": "d"}
                out = self.call(tool_input, self.mode(mode))
                self.assertUpdate(out, "sonnet", **tool_input)
                self.assertUpdate(self.call({"prompt": "p"}, self.mode(mode)), "sonnet", prompt="p")

    def test_light_builtin_agents_get_haiku(self):
        for st in ("Explore", "web-fetch", "claude-code-guide", "statusline-setup"):
            with self.subTest(agent=st):
                out = self.call({"subagent_type": st, "prompt": "find x"}, self.mode("lite"))
                self.assertUpdate(out, "haiku", subagent_type=st, prompt="find x")

    def test_update_keeps_non_ascii(self):
        out = self.call({"prompt": "ação: análise de configuração"}, self.mode("lite"))
        self.assertUpdate(out, "sonnet", prompt="ação: análise de configuração")

    def test_malformed_input_is_fail_open(self):
        for raw in (b"", b"not json", b"{", b'["Agent"]', b"null",
                    b'{"tool_name": "Agent"}', b'{"tool_name": "Agent", "tool_input": 5}'):
            with self.subTest(raw=raw):
                self.assertIsNone(self.run_guard(None, raw=raw))

    def test_utf8_stdin(self):
        raw = '{"tool_name":"Agent","tool_input":{"model":"opus","prompt":"ç"}}'.encode("utf-8")
        self.assertDeny(self.run_guard(None, raw=raw), "opus")


class PinnedAgentTests(GuardTestCase):
    def test_plugin_agent_of_this_plugin_pinned_haiku_allowed(self):
        # Use a throwaway copy of the plugin so the test does not depend on real agent files.
        fake = self.tmp / "fake-plugin"
        (fake / "hooks").mkdir(parents=True)
        shutil.copy(SCRIPT, fake / "hooks" / "agent_guard.py")
        agent_file(fake / "agents" / "collector.md", "haiku")
        agent_file(fake / "agents" / "boss.md", "opus")
        agent_file(fake / "agents" / "loose.md", "inherit")
        script = fake / "hooks" / "agent_guard.py"
        payload = lambda st: {"tool_name": "Agent", "tool_input": {"subagent_type": st},
                              "cwd": str(self.cwd)}
        env = self.mode("padrao")
        self.assertIsNone(self.run_guard(payload("model-routing:collector"), env, script))
        self.assertDeny(self.run_guard(payload("model-routing:boss"), env, script), "opus")
        self.assertDeny(self.run_guard(payload("model-routing:loose"), env, script), "name the model")
        self.assertDeny(self.run_guard(payload("model-routing:missing"), env, script), "name the model")

    def test_plugin_agent_from_installed_plugins_json(self):
        install = self.tmp / "elsewhere" / "other-plugin"
        agent_file(install / "agents" / "helper.md", "sonnet")
        agent_file(install / "agents" / "heavy.md", "claude-opus-5")
        index = self.home / ".claude" / "plugins" / "installed_plugins.json"
        index.parent.mkdir(parents=True)
        index.write_text(json.dumps({"version": 2, "plugins": {
            "other-plugin@market": [{"installPath": str(install), "version": "1"}]}}),
            encoding="utf-8")
        self.assertIsNone(self.call({"subagent_type": "other-plugin:helper"}))
        self.assertDeny(self.call({"subagent_type": "other-plugin:heavy"}), "claude-opus-5")
        self.assertDeny(self.call({"subagent_type": "wrong-plugin:helper"}), "name the model")

    def test_plugin_agent_from_plugins_glob(self):
        base = self.home / ".claude" / "plugins" / "cache" / "market"
        agent_file(base / "glob-plugin" / "1.0" / "agents" / "helper.md", "haiku")
        agent_file(base / "other" / "1.0" / "agents" / "helper.md", "opus")
        self.assertIsNone(self.call({"subagent_type": "glob-plugin:helper"}))
        self.assertDeny(self.call({"subagent_type": "other:helper"}), "opus")

    def test_user_agent_pinned_opus_denied(self):
        agent_file(self.home / ".claude" / "agents" / "boss.md", "opus")
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertDeny(self.call({"subagent_type": "boss"}, self.mode(mode)), "opus")

    def test_user_agent_pinned_opus_with_reason_in_lite(self):
        agent_file(self.home / ".claude" / "agents" / "boss.md", "opus")
        out = self.call({"subagent_type": "boss", "prompt": "Opus-reason: hard"}, self.mode("lite"))
        self.assertIsNone(out)

    def test_user_agent_pinned_cheap_allowed(self):
        agent_file(self.home / ".claude" / "agents" / "cheap.md", '"haiku"')
        agent_file(self.home / ".claude" / "agents" / "mid.md", "'Sonnet'")
        self.assertIsNone(self.call({"subagent_type": "cheap"}))
        self.assertIsNone(self.call({"subagent_type": "mid"}))

    def test_project_agent_wins_over_user_agent(self):
        agent_file(self.cwd / ".claude" / "agents" / "dual.md", "haiku")
        agent_file(self.home / ".claude" / "agents" / "dual.md", "opus")
        self.assertIsNone(self.call({"subagent_type": "dual"}))

    def test_inherit_is_unpinned(self):
        agent_file(self.home / ".claude" / "agents" / "loose.md", "inherit")
        self.assertDeny(self.call({"subagent_type": "loose"}, self.mode("padrao")), "name the model")
        self.assertUpdate(self.call({"subagent_type": "loose"}, self.mode("lite")), "sonnet")

    def test_agent_without_model_or_frontmatter_is_unpinned(self):
        agent_file(self.home / ".claude" / "agents" / "nomodel.md", None)
        agent_file(self.home / ".claude" / "agents" / "nofront.md", "opus", frontmatter=False)
        self.assertDeny(self.call({"subagent_type": "nomodel"}), "name the model")
        self.assertDeny(self.call({"subagent_type": "nofront"}), "name the model")

    def test_explicit_model_beats_pinned_agent(self):
        agent_file(self.home / ".claude" / "agents" / "boss.md", "opus")
        self.assertIsNone(self.call({"subagent_type": "boss", "model": "haiku"}))

    def test_unsafe_agent_names_are_not_resolved(self):
        self.assertDeny(self.call({"subagent_type": "../../etc/passwd"}), "name the model")
        self.assertDeny(self.call({"subagent_type": "a:b/../c"}), "name the model")


@unittest.skipUnless(shutil.which("sh"), "sh not available")
class LauncherTests(GuardTestCase):
    def test_launcher_runs_hook(self):
        full = {k: v for k, v in os.environ.items() if not k.startswith("MODEL_ROUTING_")}
        p = subprocess.run(["sh", LAUNCHER.as_posix(), str(SCRIPT)], env=full, timeout=30,
                           input=b'{"tool_name":"Agent","tool_input":{"subagent_type":"fork"}}',
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        out = json.loads(p.stdout.decode("utf-8"))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_launcher_without_python_exits_clean(self):
        empty = self.tmp / "empty-path"
        empty.mkdir()
        sh = shutil.which("sh")
        env = {"PATH": str(empty)}
        for var in ("SYSTEMROOT", "SystemRoot"):
            if var in os.environ:
                env[var] = os.environ[var]
        p = subprocess.run([sh, LAUNCHER.as_posix(), str(SCRIPT)], env=env, timeout=30,
                           input=b'{"tool_name":"Agent","tool_input":{"subagent_type":"fork"}}',
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, b"")


if __name__ == "__main__":
    unittest.main()
