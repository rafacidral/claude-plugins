"""Tests for hooks/read_guard.py (run as subprocesses, like Claude Code does)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "hooks" / "read_guard.py"
LAUNCHER = ROOT / "hooks" / "run-python.sh"
BIG = 500  # lines in a "big" file (default threshold is 400)


class GuardTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cb-guard-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = self.tmp / "state"
        self.work = self.tmp / "work"
        self.work.mkdir()

    def env(self, extra=None):
        full = {k: v for k, v in os.environ.items() if not k.startswith("CONTEXT_BUDGET_")}
        full["CONTEXT_BUDGET_STATE_DIR"] = str(self.state)
        full.update(extra or {})
        return full

    def run_guard(self, payload, env=None, raw=None):
        """Return parsed stdout, or None when the hook prints nothing. Asserts exit 0."""
        stdin = raw if raw is not None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        p = subprocess.run([sys.executable, "-I", str(SCRIPT)], input=stdin, env=self.env(env),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        out = p.stdout.decode("utf-8")
        return json.loads(out) if out.strip() else None

    def call(self, tool_name, tool_input, env=None, session="s1", cwd=None):
        payload = {"tool_name": tool_name, "tool_input": tool_input, "session_id": session,
                   "cwd": str(cwd or self.work)}
        return self.run_guard(payload, env)

    def read(self, path, env=None, session="s1", **extra):
        return self.call("Read", dict(file_path=str(path), **extra), env, session)

    def bash(self, command, env=None, session="s1", tool="Bash"):
        return self.call(tool, {"command": command}, env, session)

    def make(self, name, lines=BIG, newline=True):
        path = self.work / name
        path.write_bytes(b"line\n" * lines if newline else b"line\n" * (lines - 1) + b"line")
        return path

    def assertDeny(self, out, *fragments):
        self.assertIsNotNone(out, "expected a deny, got no output")
        h = out["hookSpecificOutput"]
        self.assertEqual(h["hookEventName"], "PreToolUse")
        self.assertEqual(h["permissionDecision"], "deny")
        for f in fragments:
            self.assertIn(f, h["permissionDecisionReason"])

    def assertPass(self, out):
        self.assertIsNone(out)


class ReadTests(GuardTestCase):
    def test_small_file_passes(self):
        self.assertPass(self.read(self.make("small.log", 10)))

    def test_big_file_denied_then_retry_passes_then_denied_again(self):
        big = self.make("big.log")
        self.assertDeny(self.read(big), "context-budget:", str(big), "500 lines",
                        "Grep", "offset/limit", "repeat the same call")
        self.assertPass(self.read(big))  # identical retry goes through
        self.assertDeny(self.read(big))  # third call starts a fresh cycle
        self.assertPass(self.read(big))

    def test_different_call_is_denied_on_its_own(self):
        a, b = self.make("a.log"), self.make("b.log")
        self.assertDeny(self.read(a))
        self.assertDeny(self.read(b))  # the retry allowance is only for the same call
        self.assertPass(self.read(a))
        self.assertPass(self.read(b))

    def test_sessions_do_not_share_state(self):
        big = self.make("big.log")
        self.assertDeny(self.read(big, session="one"))
        self.assertDeny(self.read(big, session="two"))
        self.assertPass(self.read(big, session="one"))

    def test_missing_session_id_uses_shared_state(self):
        big = self.make("big.log")
        payload = {"tool_name": "Read", "tool_input": {"file_path": str(big)}}
        self.assertDeny(self.run_guard(payload))
        self.assertPass(self.run_guard(payload))
        self.assertTrue((self.state / "context-budget" / "nosession.json").is_file())

    def test_read_with_limit_passes(self):
        big = self.make("big.log")
        self.assertPass(self.read(big, limit=100))
        self.assertPass(self.read(big, offset=300, limit=50))

    def test_read_with_offset_only_is_still_guarded(self):
        self.assertDeny(self.read(self.make("big.log"), offset=10))

    def test_images_pdf_notebooks_svg_skipped(self):
        for ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".pdf",
                    ".ipynb", ".svg", ".PNG"):
            with self.subTest(ext=ext):
                self.assertPass(self.read(self.make("pic" + ext)))

    def test_binary_file_skipped(self):
        path = self.work / "data.bin"
        path.write_bytes(b"ab\0cd\n" * BIG)
        self.assertPass(self.read(path))

    def test_missing_file_and_directory_pass(self):
        self.assertPass(self.read(self.work / "nope.log"))
        self.assertPass(self.read(self.work))

    def test_guard_off(self):
        env = {"CONTEXT_BUDGET_GUARD": "0"}
        big = self.make("big.log")
        self.assertPass(self.read(big, env))
        self.assertPass(self.bash("cat " + str(big), env))
        self.assertDeny(self.read(big, {"CONTEXT_BUDGET_GUARD": "1"}))

    def test_threshold_env(self):
        env = {"CONTEXT_BUDGET_MAX_LINES": "10"}
        self.assertDeny(self.read(self.make("twenty.log", 20), env), "20 lines")
        self.assertPass(self.read(self.make("ten.log", 10), env))  # exactly the threshold
        env = {"CONTEXT_BUDGET_MAX_LINES": "1000"}
        self.assertPass(self.read(self.make("big.log"), env))

    def test_invalid_threshold_falls_back_to_default(self):
        env = {"CONTEXT_BUDGET_MAX_LINES": "lots"}
        self.assertDeny(self.read(self.make("big.log"), env))
        self.assertPass(self.read(self.make("small.log", 399), env))

    def test_default_threshold_is_400(self):
        self.assertPass(self.read(self.make("edge.log", 400)))
        self.assertDeny(self.read(self.make("over.log", 401)), "401 lines")

    def test_last_line_without_newline_is_counted(self):
        self.assertDeny(self.read(self.make("nonl.log", 401, newline=False)), "401 lines")
        self.assertPass(self.read(self.make("empty.log", 0)))

    def test_relative_path_resolved_against_cwd(self):
        self.make("rel.log")
        self.assertDeny(self.call("Read", {"file_path": "rel.log"}, cwd=self.work), "500 lines")

    def test_non_ascii_path(self):
        name = "relatório_ação.log"
        self.make(name)
        out = self.read(self.work / name)
        self.assertDeny(out, name, "500 lines")
        self.assertPass(self.read(self.work / name))

    def test_other_tools_ignored(self):
        big = self.make("big.log")
        self.assertPass(self.call("Grep", {"pattern": "x", "path": str(big)}))
        self.assertPass(self.call("Write", {"file_path": str(big), "content": "x"}))
        self.assertPass(self.call("Edit", {"file_path": str(big)}))


class BashTests(GuardTestCase):
    def setUp(self):
        super().setUp()
        self.big = self.make("big.log")
        self.other = self.make("other.log")

    def test_cat_big_denied_then_retry_passes(self):
        cmd = "cat " + str(self.big)
        self.assertDeny(self.bash(cmd), "context-budget:", str(self.big), "500 lines",
                        "grep", "head/tail", "script", "repeat the same call")
        self.assertPass(self.bash(cmd))
        self.assertDeny(self.bash(cmd))

    def test_cat_small_passes(self):
        small = self.make("small.log", 10)
        self.assertPass(self.bash("cat " + str(small)))

    def test_whole_file_dump_forms_denied(self):
        for cmd in ("cat big.log", "type big.log", "Get-Content big.log", "gc big.log",
                    "get-content big.log", 'cat "big.log"', "cat 'big.log'",
                    "  cat big.log  ", "Get-Content big.log -Raw", "Get-Content -Raw big.log",
                    "gc -raw big.log"):
            with self.subTest(cmd=cmd):
                self.assertDeny(self.bash(cmd, env={}, session="form:" + cmd), "500 lines")

    def test_powershell_tool(self):
        self.assertDeny(self.bash("Get-Content " + str(self.big), tool="PowerShell"), "500 lines")
        self.assertPass(self.bash("Get-Content " + str(self.big), tool="PowerShell"))

    def test_quoted_path_with_spaces(self):
        spaced = self.make("my big file.log")
        self.assertDeny(self.bash('cat "%s"' % spaced), "500 lines")

    def test_pipes_redirects_and_chains_pass(self):
        for cmd in ("cat big.log | grep x", "cat big.log > out.txt", "cat big.log >> out.txt",
                    "cat < big.log", "cat big.log; ls", "cat big.log && ls", "cat big.log || true",
                    "cat big.log &", "cat big.log 2>/dev/null", "cat big.log\nrm x",
                    "Get-Content big.log | Select-String x", "cat $(echo big.log)",
                    "cat `echo big.log`", "cat *.log", "cat big.log*"):
            with self.subTest(cmd=cmd):
                self.assertPass(self.bash(cmd, session="chain:" + cmd))

    def test_several_files_or_flags_pass(self):
        for cmd in ("cat big.log other.log", "cat -n big.log", "cat -A big.log",
                    "Get-Content big.log -Tail 20", "Get-Content -TotalCount 5 big.log",
                    "Get-Content -Path big.log", "cat -Raw big.log", "cat big.log -Raw",
                    "type big.log -Raw"):
            with self.subTest(cmd=cmd):
                self.assertPass(self.bash(cmd, session="flags:" + cmd))

    def test_other_commands_pass(self):
        for cmd in ("tail -n 50 big.log", "head -n 20 big.log", "grep x big.log", "wc -l big.log",
                    "ls", "catalog big.log", "cat", "echo big.log", "python big.log"):
            with self.subTest(cmd=cmd):
                self.assertPass(self.bash(cmd, session="other:" + cmd))

    def test_missing_file_and_directory_pass(self):
        self.assertPass(self.bash("cat nope.log"))
        self.assertPass(self.bash("cat ."))
        self.assertPass(self.bash("cat " + str(self.work)))

    def test_binary_and_image_skipped(self):
        (self.work / "data.bin").write_bytes(b"x\0y\n" * BIG)
        self.assertPass(self.bash("cat data.bin"))
        self.assertPass(self.bash("cat " + str(self.make("pic.png"))))

    def test_non_ascii_path(self):
        name = "relatório_ação.log"
        self.make(name)
        self.assertDeny(self.bash("cat " + name), name, "500 lines")
        self.assertDeny(self.bash('type "%s"' % name, session="s2"), "500 lines")

    def test_missing_command_or_bad_input_passes(self):
        self.assertPass(self.call("Bash", {}))
        self.assertPass(self.call("Bash", {"command": None}))
        self.assertPass(self.call("Bash", {"command": 5}))
        self.assertPass(self.call("Bash", "cat big.log"))
        self.assertPass(self.call("Read", {}))
        self.assertPass(self.call("Read", {"file_path": 7}))
        self.assertPass(self.call("Read", {"file_path": ""}))


class RelativePathTests(GuardTestCase):
    def test_bash_relative_path_uses_cwd(self):
        sub = self.work / "sub"
        sub.mkdir()
        (sub / "app.log").write_bytes(b"line\n" * BIG)
        self.assertDeny(self.call("Bash", {"command": "cat app.log"}, cwd=sub), "500 lines")
        self.assertDeny(self.call("Bash", {"command": "cat sub/app.log"}, cwd=self.work, session="2"),
                        "500 lines")
        self.assertPass(self.call("Bash", {"command": "cat app.log"}, cwd=self.work, session="3"))

    def test_read_relative_path_uses_cwd(self):
        sub = self.work / "sub"
        sub.mkdir()
        (sub / "app.log").write_bytes(b"line\n" * BIG)
        self.assertDeny(self.call("Read", {"file_path": "app.log"}, cwd=sub), "500 lines")
        self.assertPass(self.call("Read", {"file_path": "app.log"}, cwd=self.work, session="2"))


class StateTests(GuardTestCase):
    def state_path(self, name="s1"):
        return self.state / "context-budget" / (name + ".json")

    def test_state_keeps_newest_200(self):
        path = self.state_path()
        path.parent.mkdir(parents=True)
        old = ["k%d" % i for i in range(200)]
        path.write_text(json.dumps(old), encoding="utf-8")
        big = self.make("big.log")
        self.assertDeny(self.read(big))
        keys = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(keys), 200)
        self.assertNotIn("k0", keys)
        self.assertEqual(keys[:-1], old[1:])
        raw = "s1Read" + json.dumps({"file_path": str(big)}, sort_keys=True)
        self.assertEqual(keys[-1], hashlib.sha256(raw.encode("utf-8")).hexdigest())

    def test_retry_removes_key_from_state(self):
        big = self.make("big.log")
        self.assertDeny(self.read(big))
        self.assertEqual(len(json.loads(self.state_path().read_text(encoding="utf-8"))), 1)
        self.assertPass(self.read(big))
        self.assertEqual(json.loads(self.state_path().read_text(encoding="utf-8")), [])

    def test_corrupt_state_is_ignored(self):
        path = self.state_path()
        path.parent.mkdir(parents=True)
        for junk in ("not json", '{"a": 1}', "[1, null]", ""):
            with self.subTest(junk=junk):
                path.write_text(junk, encoding="utf-8")
                self.assertDeny(self.read(self.make("big.log"), session="s1"))

    def test_session_id_cannot_escape_state_dir(self):
        big = self.make("big.log")
        self.assertDeny(self.read(big, session="../../evil/x"))
        self.assertFalse((self.tmp / "evil").exists())
        files = [p for p in (self.state / "context-budget").iterdir()]
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].name.endswith(".json"))

    def test_unwritable_state_fails_open(self):
        blocker = self.tmp / "blocker"
        blocker.write_text("a file, not a directory", encoding="utf-8")
        env = {"CONTEXT_BUDGET_STATE_DIR": str(blocker)}
        self.assertPass(self.read(self.make("big.log"), env))


class RobustnessTests(GuardTestCase):
    def test_malformed_input_is_fail_open(self):
        for raw in (b"", b"not json", b"{", b'["Read"]', b"null", b"5",
                    b'{"tool_name": "Read"}', b'{"tool_name": "Read", "tool_input": 5}',
                    b'{"tool_name": "Bash", "tool_input": {"command": ["cat", "x"]}}',
                    b"\xff\xfe\x00bad utf8"):
            with self.subTest(raw=raw):
                self.assertPass(self.run_guard(None, raw=raw))

    def test_nul_in_path_is_fail_open(self):
        self.assertPass(self.call("Read", {"file_path": "a\0b.log"}))

    def test_utf8_stdin(self):
        big = self.make("ç.log")
        raw = json.dumps({"tool_name": "Read", "tool_input": {"file_path": str(big)}},
                         ensure_ascii=False).encode("utf-8")
        self.assertDeny(self.run_guard(None, raw=raw), "ç.log")


@unittest.skipUnless(shutil.which("sh"), "sh not available")
class LauncherTests(GuardTestCase):
    def test_launcher_runs_hook(self):
        big = self.make("big.log")
        stdin = json.dumps({"tool_name": "Read", "session_id": "l1",
                            "tool_input": {"file_path": str(big)}}).encode("utf-8")
        p = subprocess.run(["sh", LAUNCHER.as_posix(), str(SCRIPT)], env=self.env(), timeout=30,
                           input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        self.assertDeny(json.loads(p.stdout.decode("utf-8")), "500 lines")

    def test_launcher_without_python_exits_clean(self):
        empty = self.tmp / "empty-path"
        empty.mkdir()
        env = {"PATH": str(empty)}
        for var in ("SYSTEMROOT", "SystemRoot"):
            if var in os.environ:
                env[var] = os.environ[var]
        p = subprocess.run([shutil.which("sh"), LAUNCHER.as_posix(), str(SCRIPT)], env=env,
                           timeout=30, input=b'{"tool_name":"Read","tool_input":{}}',
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, b"")


if __name__ == "__main__":
    unittest.main()
