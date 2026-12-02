"""Tests for skills/context-report/scripts/context_report.py, run as a subprocess on a synthetic projects dir."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "skills" / "context-report" / "scripts" / "context_report.py"
MTIME = datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp()


def call(cid, name, inp, text="", day="2026-11-26", cwd="", error=False, blocks=None):
    """The two transcript lines of one tool call: the assistant tool_use and the user tool_result."""
    use = {"type": "assistant", "timestamp": "%sT10:00:00.000Z" % day, "cwd": cwd, "sessionId": "s",
           "message": {"id": "m" + cid, "content": [{"type": "tool_use", "id": cid, "name": name, "input": inp}]}}
    item = {"type": "tool_result", "tool_use_id": cid, "content": blocks if blocks is not None else text}
    if error:
        item["is_error"] = True
    res = {"type": "user", "timestamp": "%sT10:00:05.000Z" % day, "cwd": cwd, "message": {"content": [item]}}
    return [use, res]


def write_jsonl(path, records, extra_lines=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r) for r in records] + list(extra_lines)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.utime(path, (MTIME, MTIME))


class ContextReportBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.projects = self.base / "projects"

    def run_script(self, *args, projects=None):
        cmd = [sys.executable, "-I", str(SCRIPT), "--projects-dir", str(projects or self.projects)]
        return subprocess.run(cmd + list(args), capture_output=True, text=True, encoding="utf-8",
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"))

    def report(self, *args, projects=None):
        proc = self.run_script("--json", *args, projects=projects)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def write_one(self, records):
        """A fresh projects dir holding one transcript."""
        mini = Path(tempfile.mkdtemp(dir=str(self.base)))
        write_jsonl(mini / "p" / "s.jsonl", records)
        return mini

    def mini(self, records, *args):
        return self.report(*args, projects=self.write_one(records))


class ContextReportTest(ContextReportBase):
    def setUp(self):
        super().setUp()
        self.root = self.base / "repo"
        for rel in ("docs/a.md", "docs/b.md", "docs/sub/c.md", "domains/x.md", ".claude/rules/r.md",
                    "src/code.py", "src/notes.md", "registry/index.yaml", "mydocs/n.md"):
            f = self.root / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("x\n", encoding="utf-8")
        R = str(self.root)
        a_md, code, rules = (str(self.root / p) for p in ("docs/a.md", "src/code.py", ".claude/rules/r.md"))
        s1 = (call("t1", "Read", {"file_path": a_md}, "A" * 40, cwd=R)                     # 10 tokens
              + call("t2", "Read", {"file_path": code}, "C" * 400, cwd=R)                   # 100
              + call("t3", "Read", {"file_path": a_md}, "A" * 40, cwd=R)                    # 10  re-read of t1
              + call("t4", "Edit", {"file_path": code, "old_string": "x"}, "ok" * 4, cwd=R)  # 2
              + call("t5", "Read", {"file_path": code}, "C" * 400, cwd=R)                   # 100 after the Edit
              + call("t6", "Read", {"file_path": a_md}, "A" * 40, cwd=R)                    # 10  re-read of t1
              + call("t7", "Bash", {"command": "git   log\n--oneline"}, "L" * 4000, cwd=R)  # 1000
              + call("t8", "Bash", {"command": "git log --oneline"}, "L" * 2000, cwd=R)     # 500
              + call("t9", "Grep", {"pattern": "TODO", "path": "src"}, "G" * 80, day="2026-11-28", cwd=R)  # 20
              + call("t10", "Read", {"file_path": rules}, "R" * 8, day="2026-11-28", cwd=R)  # 2
              + call("t11", "Skill", {"skill": "x"}, "S" * 8, cwd=R)                        # 2
              + call("t12", "Glob", {"pattern": "*.md"}, blocks=[                           # 10: image ignored
                  {"type": "text", "text": "g" * 40}, {"type": "image", "source": {"data": "z" * 9999}}], cwd=R)
              + call("t13", "Read", {"file_path": str(self.root / "docs" / "missing.md")},
                     "File does not exist.", error=True, cwd=R)                              # 5, not a real read
              + [{"type": "api-request-blob", "message": {"content": [
                  {"type": "tool_result", "tool_use_id": "t7", "content": "Z" * 4000}]}}])
        noise = ["{this is not json", '"tool_use" but still not json {', '["tool_result"]',
                 json.dumps({"type": "user", "timestamp": "2026-11-26T10:00:00Z", "message": {"content": "hi"}})]
        write_jsonl(self.projects / "proj-alpha" / "s1.jsonl", s1, noise)
        sub = (call("u1", "Read", {"file_path": a_md}, "A" * 40, cwd=R)                      # 10, own transcript
               + call("u2", "Read", {"file_path": str(self.root / "domains" / "x.md")}, "X" * 100, cwd=R)  # 25
               + call("u3", "Read", {"file_path": str(self.root / "mydocs" / "n.md")}, "N" * 8, cwd=R))    # 2
        write_jsonl(self.projects / "proj-alpha" / "s1" / "subagents" / "agent-1.jsonl", sub)
        # a resumed session copies old history (t7 again): it must not be counted twice
        s3 = (call("t7", "Bash", {"command": "git log --oneline"}, "L" * 4000, cwd=R)
              + call("v1", "Agent", {"prompt": "p"}, "P" * 16, cwd=R)                        # 4
              + call("v2", "Bash", {"command": "git log --oneline"}, "L" * 400, cwd=R))      # 100
        write_jsonl(self.projects / "proj-alpha" / "s3.jsonl", s3)
        # Windows-style paths in three spellings must merge; a Write between reads starts a new streak
        guide = "D:\\Work\\Repo\\docs\\guide.md"
        b = (call("b1", "Read", {"file_path": guide}, "G" * 400, day="2026-11-30", cwd="D:\\Work\\Repo")
             + call("b2", "Read", {"file_path": guide.lower()}, "G" * 400, day="2026-11-30", cwd="d:\\work\\repo")
             + call("b3", "Read", {"file_path": "d:/work/repo/docs/guide.md"}, "G" * 400, day="2026-11-30",
                    cwd="D:\\Work\\Repo")
             + call("b4", "Write", {"file_path": guide}, "ok" * 2, day="2026-11-30", cwd="D:\\Work\\Repo")
             + call("b5", "Read", {"file_path": guide}, "G" * 400, day="2026-11-30", cwd="D:\\Work\\Repo"))
        write_jsonl(self.projects / "proj-beta" / "s2.jsonl", b)

    def consumers(self, rep):
        return {(r["tool"], r["target"]): r for r in rep["consumers"]}

    def test_consumers_grouping_and_sizes(self):
        rep = self.report("--project", "alpha")
        rows = self.consumers(rep)
        bash = rows[("Bash", "git log --oneline")]  # whitespace collapsed; t7 + t8 + v2, t7 copy skipped
        self.assertEqual((bash["calls"], bash["tokens_est"], bash["max_tokens_est"], bash["sessions"]),
                         (3, 1600, 1000, 2))
        code = rows[("Read", str(self.root / "src" / "code.py"))]
        self.assertEqual((code["calls"], code["tokens_est"], code["max_tokens_est"]), (2, 200, 100))
        a_md = rows[("Read", str(self.root / "docs" / "a.md"))]
        self.assertEqual((a_md["calls"], a_md["tokens_est"], a_md["sessions"]), (4, 40, 1))  # main + subagent
        self.assertEqual(rows[("Grep", "TODO @ src")]["tokens_est"], 20)
        self.assertEqual(rows[("Glob", "Glob")]["tokens_est"], 10)  # image block ignored
        self.assertEqual(rows[("Skill", "Skill")]["calls"], 1)
        self.assertEqual(rows[("Read", str(self.root / "docs" / "missing.md"))]["tokens_est"], 5)
        self.assertEqual(rows[("Agent", "Agent")]["tokens_est"], 4)
        self.assertEqual(len(rep["consumers"]), 12)
        self.assertEqual([r["tokens_est"] for r in rep["consumers"]], sorted(
            (r["tokens_est"] for r in rep["consumers"]), reverse=True))

    def test_summary(self):
        s = self.report("--project", "alpha")["summary"]
        self.assertEqual((s["results"], s["targets"], s["tokens_est"]), (18, 12, 1912))
        self.assertEqual(s["top10_tokens_est"], 1912 - 4)  # the two smallest of four 2-token targets fall out
        self.assertAlmostEqual(s["top10_share_pct"], 100.0 * 1908 / 1912, places=1)

    def test_rereads_need_no_write_in_between(self):
        rep = self.report("--project", "alpha")
        self.assertEqual(len(rep["rereads"]), 1)  # code.py was Edited between its reads; u1 is another transcript
        row = rep["rereads"][0]
        self.assertEqual(row["file"], str(self.root / "docs" / "a.md"))
        self.assertEqual((row["redundant_reads"], row["tokens_est"], row["sessions"]), (2, 20, 1))

    def test_case_variants_merge_and_write_starts_new_streak(self):
        rep = self.report("--project", "beta")
        self.assertEqual(len(rep["consumers"]), 2)
        read = self.consumers(rep)[("Read", "D:\\Work\\Repo\\docs\\guide.md")]  # first spelling seen is shown
        self.assertEqual((read["calls"], read["tokens_est"]), (4, 400))
        self.assertEqual([(r["redundant_reads"], r["tokens_est"]) for r in rep["rereads"]], [(2, 200)])
        self.assertEqual(self.consumers(rep)[("Write", "D:\\Work\\Repo\\docs\\guide.md")]["calls"], 1)

    def test_ranged_reads_are_not_rereads(self):
        f, cwd = "/work/big.log", "/work"
        rep = self.mini(call("r1", "Read", {"file_path": f, "offset": 1, "limit": 50}, "a" * 40, cwd=cwd)
                        + call("r2", "Read", {"file_path": f, "offset": 51, "limit": 50}, "b" * 40, cwd=cwd)
                        + call("r3", "Read", {"file_path": f, "offset": 1, "limit": 50}, "a" * 40, cwd=cwd))
        self.assertEqual([(r["file"], r["redundant_reads"], r["tokens_est"]) for r in rep["rereads"]],
                         [(f, 1, 10)])

    def test_knowledge_usage_and_never_read(self):
        k = self.report("--project", "alpha")["knowledge"]
        self.assertEqual(k["label"], "activity, not savings")
        self.assertEqual([(Path(r["file"]).name, r["reads"], r["tokens_est"]) for r in k["reads"]],
                         [("a.md", 4, 40), ("x.md", 1, 25), ("r.md", 1, 2)])  # not mydocs/n.md, src/, or the failed read
        never = k["never_read"]
        self.assertEqual(never["root"], str(self.root))  # most frequent cwd
        self.assertTrue(never["root_found"])
        self.assertEqual((never["total_docs"], never["count"]), (5, 2))
        self.assertEqual(sorted(Path(p).relative_to(self.root).as_posix() for p in never["paths"]),
                         ["docs/b.md", "docs/sub/c.md"])

    def test_knowledge_dirs_and_root_options(self):
        k = self.report("--project", "alpha", "--knowledge-dirs", "src", "--root", str(self.root))["knowledge"]
        self.assertEqual([(Path(r["file"]).name, r["reads"], r["tokens_est"]) for r in k["reads"]],
                         [("code.py", 2, 200)])
        self.assertEqual((k["never_read"]["total_docs"], k["never_read"]["count"]), (1, 1))
        self.assertTrue(k["never_read"]["paths"][0].endswith("notes.md"))
        gone = self.report("--project", "alpha", "--root", str(self.base / "nope"))["knowledge"]["never_read"]
        self.assertEqual((gone["root_found"], gone["count"], gone["paths"]), (False, 0, []))

    def test_knowledge_is_judged_relative_to_the_cwd(self):
        cwd = "D:\\docs\\proj"
        rep = self.mini(call("k1", "Read", {"file_path": "D:\\docs\\proj\\src\\a.md"}, "a" * 8, cwd=cwd)
                        + call("k2", "Read", {"file_path": "D:\\docs\\proj\\Docs\\b.md"}, "b" * 8, cwd=cwd)
                        + call("k3", "Read", {"file_path": "E:\\other\\docs\\c.md"}, "c" * 8, cwd=cwd))
        self.assertEqual(sorted(Path(r["file"].replace("\\", "/")).name for r in rep["knowledge"]["reads"]),
                         ["b.md", "c.md"])  # a docs folder ABOVE the project root does not count

    def test_default_root_is_the_most_frequent_cwd(self):
        self.assertEqual(self.report("--project", "beta")["knowledge"]["never_read"]["root"], "D:\\Work\\Repo")
        self.assertEqual(self.report()["knowledge"]["never_read"]["root"], str(self.root))

    def test_top_limits_rows_not_counts(self):
        rep = self.report("--project", "alpha", "--top", "1")
        self.assertEqual(len(rep["consumers"]), 1)
        self.assertEqual(len(rep["rereads"]), 1)
        self.assertEqual(len(rep["knowledge"]["reads"]), 1)
        never = rep["knowledge"]["never_read"]
        self.assertEqual((never["count"], len(never["paths"])), (2, 1))
        self.assertEqual(rep["summary"]["targets"], 12)
        self.assertIn("... and 1 more", self.run_script("--project", "alpha", "--top", "1").stdout)

    def test_since_until_filtering_is_inclusive(self):
        late = self.report("--project", "alpha", "--since", "2026-11-27", "--until", "2026-11-29")
        self.assertEqual(sorted(r["tool"] for r in late["consumers"]), ["Grep", "Read"])
        self.assertEqual(late["summary"]["tokens_est"], 22)
        self.assertEqual(late["rereads"], [])
        self.assertEqual(late["knowledge"]["never_read"]["count"], 4)  # only r.md was read in range
        early = self.report("--project", "alpha", "--until", "2026-11-26")
        self.assertEqual(early["summary"]["tokens_est"], 1912 - 22)
        same_day = self.report("--project", "alpha", "--since", "2026-11-26", "--until", "2026-11-26")
        self.assertEqual(same_day["summary"]["tokens_est"], 1912 - 22)
        self.assertTrue(self.report("--project", "beta", "--until", "2026-11-29")["empty"])

    def test_old_file_is_skipped_by_mtime(self):
        os.utime(self.projects / "proj-alpha" / "s1.jsonl", (1_700_000_000, 1_700_000_000))  # 2023
        rep = self.report("--project", "alpha", "--since", "2026-11-01")
        # without s1: the subagent (10+25+2), v1, v2 and the t7 copy in s3 that s1 no longer shadows
        self.assertEqual(rep["summary"]["tokens_est"], 10 + 25 + 2 + 4 + 100 + 1000)
        self.assertTrue(self.report("--since", "2026-12-02")["empty"])  # every file is older than that

    def test_project_filter_is_case_insensitive(self):
        self.assertEqual(self.report("--project", "BETA")["summary"]["tokens_est"], 4 * 100 + 1)
        self.assertTrue(self.report("--project", "nothing-like-this")["empty"])

    def test_reads_nothing_but_writes_nothing(self):
        def snapshot():
            return sorted((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in self.base.rglob("*"))
        before = snapshot()
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(self.run_script("--json").returncode, 0)
        self.assertEqual(snapshot(), before)

    def test_text_output_has_every_section(self):
        proc = self.run_script("--project", "alpha")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for expected in ("1. Biggest context consumers", "2. Re-reads", "3. Local knowledge usage",
                         "activity, not savings", "Never read in this range: 2 of 5", "4. Summary",
                         "git log --oneline", "tokens_est", "docs", "b.md", "1.6k"):
            self.assertIn(expected, proc.stdout)
        beta = self.run_script("--project", "beta").stdout
        self.assertIn("redundant reads", beta)
        if not os.path.isdir("D:\\Work\\Repo"):
            self.assertIn("no existing project root", beta)

    def test_json_sections_and_fields(self):
        rep = self.report("--project", "alpha")
        self.assertEqual(set(rep), {"filters", "estimate", "empty", "consumers", "rereads", "knowledge", "summary"})
        self.assertFalse(rep["empty"])
        self.assertEqual(set(rep["consumers"][0]), {"tool", "target", "calls", "tokens_est", "max_tokens_est",
                                                    "sessions"})
        self.assertEqual(set(rep["rereads"][0]), {"file", "redundant_reads", "tokens_est", "sessions"})
        self.assertEqual(set(rep["knowledge"]), {"label", "reads", "never_read"})
        self.assertEqual(set(rep["knowledge"]["reads"][0]), {"file", "reads", "tokens_est"})
        self.assertEqual(set(rep["knowledge"]["never_read"]),
                         {"root", "root_found", "total_docs", "count", "paths"})
        self.assertEqual(set(rep["summary"]), {"results", "targets", "tokens_est", "top10_tokens_est",
                                               "top10_share_pct"})
        self.assertEqual(rep["filters"]["project"], "alpha")


class EdgeCaseTest(ContextReportBase):
    def test_empty_and_missing_projects_dir(self):
        empty = self.base / "nothing-here"
        empty.mkdir()
        for target in (empty, self.base / "does-not-exist"):
            text = self.run_script(projects=target)
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertIn("No tool results found", text.stdout)
            rep = self.report(projects=target)
            self.assertTrue(rep["empty"])
            self.assertEqual((rep["consumers"], rep["rereads"], rep["knowledge"]["reads"]), ([], [], []))
            self.assertEqual(rep["summary"]["tokens_est"], 0)

    def test_call_without_result_and_result_without_call_are_ignored(self):
        use_only = call("x1", "Read", {"file_path": "/a/b.md"}, "A" * 40)[:1]
        result_only = call("x2", "Bash", {"command": "ls"}, "B" * 40)[1:]
        self.assertTrue(self.mini(use_only + result_only)["empty"])

    def test_bash_target_is_the_first_80_characters(self):
        command = "echo " + "word " * 40
        rep = self.mini(call("c1", "PowerShell", {"command": command}, "o" * 8))
        target = rep["consumers"][0]["target"]
        self.assertEqual(target, " ".join(command.split())[:80])
        self.assertEqual(len(target), 80)

    def test_records_without_timestamp_only_count_when_unbounded(self):
        records = call("n1", "Skill", {"skill": "s"}, "S" * 8)
        for rec in records:
            del rec["timestamp"]
        self.assertEqual(self.mini(records)["summary"]["results"], 1)
        self.assertTrue(self.mini(records, "--since", "2020-01-01")["empty"])

    def test_non_ascii_path_and_text_output(self):
        path = "/proj/docs/caf\u00e9 \u00fcber.md"
        proc = self.run_script(projects=self.write_one(call("e1", "Read", {"file_path": path}, "A" * 8, cwd="/proj")))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("caf\u00e9 \u00fcber.md", proc.stdout)

    def test_bad_arguments(self):
        self.assertNotEqual(self.run_script("--since", "yesterday").returncode, 0)
        self.assertNotEqual(self.run_script("--since", "2026-12-01", "--until", "2026-11-01").returncode, 0)
        self.assertNotEqual(self.run_script("--top", "0").returncode, 0)


if __name__ == "__main__":
    unittest.main()
