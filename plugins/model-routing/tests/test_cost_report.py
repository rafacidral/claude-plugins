"""Tests for skills/cost-report/scripts/cost_report.py, run as a subprocess on a synthetic projects dir."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "skills" / "cost-report" / "scripts" / "cost_report.py"


def weight(i, cc, cr, out):
    return i + 1.25 * cc + 0.1 * cr + 5 * out


def assistant(msg_id, model, day, usage, content=None, hour="10"):
    usage = dict(zip(("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                      "output_tokens"), usage))
    return {"type": "assistant", "timestamp": "%sT%s:00:00.000Z" % (day, hour),
            "message": {"id": msg_id, "model": model, "usage": usage,
                        "content": content or [{"type": "text", "text": "ok"}]}}


def agent_call(call_id, **inp):
    return [{"type": "tool_use", "id": call_id, "name": "Agent", "input": inp}]


def write_jsonl(path, records, extra_lines=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r) for r in records] + list(extra_lines)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_meta(path, **meta):
    path.write_text(json.dumps(meta), encoding="utf-8")


# Usage tuples: (input, cache_creation, cache_read, output)
M1, M2, M3 = (10, 1000, 10000, 100), (20, 0, 5000, 50), (5, 200, 0, 40)
S1, S2, S3 = (3, 100, 1000, 30), (4, 400, 2000, 60), (1, 50, 0, 10)
OTHER = (7, 70, 700, 7)


class CostReportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        proj = self.root / "proj-alpha"
        session = proj / "s1"
        write_jsonl(proj / "s1.jsonl", [
            assistant("m1", "claude-opus-5-5", "2026-11-26", M1),
            # same message.id again (second content block): must not be counted twice
            assistant("m1", "claude-opus-5-5", "2026-11-26", M1,
                      agent_call("toolu_A", subagent_type="Explore", prompt="x")),
            assistant("m2", "claude-opus-5-5", "2026-11-27", M2,
                      agent_call("toolu_B", subagent_type="general-purpose", model="opus")),
            assistant("m3", "claude-sonnet-5-5", "2026-11-29", M3),
            assistant("syn", "<synthetic>", "2026-11-29", (999, 999, 999, 999)),
            {"type": "assistant", "timestamp": "2026-11-29T10:00:00Z",
             "message": {"id": "nousage", "model": "claude-opus-5-5", "content": []}},
            {"type": "user", "timestamp": "2026-11-29T10:00:00Z", "message": {"content": "hi"}},
        ], extra_lines=["{this is not json", '"assistant" but still not json {'])
        # subagent 1: Explore on haiku, launched without a model; two lines with the same id
        write_jsonl(session / "subagents" / "agent-a1.jsonl", [
            assistant("a1m1", "claude-haiku-5-5", "2026-11-26", S1),
            assistant("a1m1", "claude-haiku-5-5", "2026-11-26", S1),
        ])
        write_meta(session / "subagents" / "agent-a1.meta.json", agentType="Explore", toolUseId="toolu_A")
        # subagent 2: general-purpose that ran on opus, launched with an explicit model
        write_jsonl(session / "subagents" / "agent-a2.jsonl", [
            assistant("a2m1", "claude-opus-5-5", "2026-11-29", S2),
        ])
        write_meta(session / "subagents" / "agent-a2.meta.json", agentType="general-purpose",
                   toolUseId="toolu_B")
        # subagent 3: no meta file at all
        write_jsonl(session / "subagents" / "agent-a3.jsonl", [
            assistant("a3m1", "claude-sonnet-5-5", "2026-11-27", S3),
        ])
        # another project, older day
        write_jsonl(self.root / "proj-beta" / "s9.jsonl", [
            assistant("b1", "claude-sonnet-5-5", "2026-11-20", OTHER),
        ])

    def run_script(self, *args, projects=True):
        cmd = [sys.executable, "-I", str(SCRIPT)]
        if projects:
            cmd += ["--projects-dir", str(self.root)]
        return subprocess.run(cmd + list(args), capture_output=True, text=True, encoding="utf-8",
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"))

    def report(self, *args):
        proc = self.run_script("--json", *args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_totals_and_dedup(self):
        rep = self.report("--project", "alpha")
        total = rep["totals"]["all"]
        self.assertEqual(total["messages"], 3 + 2 + 1)  # m1 m2 m3 + a1m1 a2m1 a3m1
        self.assertEqual(total["input"], sum(u[0] for u in (M1, M2, M3, S1, S2, S3)))
        self.assertEqual(total["cache_creation"], sum(u[1] for u in (M1, M2, M3, S1, S2, S3)))
        self.assertEqual(total["cache_read"], sum(u[2] for u in (M1, M2, M3, S1, S2, S3)))
        self.assertEqual(total["output"], sum(u[3] for u in (M1, M2, M3, S1, S2, S3)))
        self.assertAlmostEqual(total["input_equiv"], sum(weight(*u) for u in (M1, M2, M3, S1, S2, S3)))
        self.assertFalse(rep["empty"])

    def test_by_family(self):
        fam = self.report("--project", "alpha")["by_family"]["all"]
        self.assertAlmostEqual(fam["opus"]["input_equiv"], weight(*M1) + weight(*M2) + weight(*S2))
        self.assertAlmostEqual(fam["sonnet"]["input_equiv"], weight(*M3) + weight(*S3))
        self.assertAlmostEqual(fam["haiku"]["input_equiv"], weight(*S1))
        self.assertNotIn("fable", fam)
        self.assertAlmostEqual(sum(f["share_pct"] for f in fam.values()), 100.0, delta=0.2)

    def test_session_vs_subagent(self):
        kind = self.report("--project", "alpha")["by_kind"]["all"]
        self.assertAlmostEqual(kind["session"]["input_equiv"], weight(*M1) + weight(*M2) + weight(*M3))
        self.assertAlmostEqual(kind["subagent"]["input_equiv"], weight(*S1) + weight(*S2) + weight(*S3))
        self.assertEqual(kind["session"]["messages"], 3)
        self.assertEqual(kind["subagent"]["messages"], 3)

    def test_roles_and_no_explicit_model(self):
        roles = {r["role"]: r for r in self.report("--project", "alpha")["by_role"]}
        self.assertEqual(set(roles), {"session", "Explore", "general-purpose", "unknown"})
        self.assertEqual(roles["session"]["count"], 1)
        self.assertEqual(roles["session"]["families"], ["opus", "sonnet"])
        self.assertIsNone(roles["session"]["no_explicit_model"])
        explore = roles["Explore"]
        self.assertEqual((explore["count"], explore["families"]), (1, ["haiku"]))
        self.assertAlmostEqual(explore["input_equiv"], weight(*S1))
        self.assertEqual((explore["no_explicit_model"], explore["no_explicit_model_known"]), (1, 1))
        general = roles["general-purpose"]
        self.assertEqual((general["no_explicit_model"], general["no_explicit_model_known"]), (0, 1))
        # no meta.json: role falls back to "unknown" and the launch call cannot be matched
        self.assertEqual((roles["unknown"]["no_explicit_model"], roles["unknown"]["no_explicit_model_known"]),
                         (0, 0))

    def test_opus_in_subagent_flag(self):
        flag = self.report("--project", "alpha")["opus_in_subagent"]
        self.assertEqual(flag["total"], 1)

    def test_split_periods(self):
        rep = self.report("--project", "alpha", "--split", "2026-11-28")
        self.assertEqual(rep["periods"], ["before", "after"])
        before, after = rep["totals"]["before"], rep["totals"]["after"]
        self.assertAlmostEqual(before["input_equiv"], weight(*M1) + weight(*M2) + weight(*S1) + weight(*S3))
        self.assertAlmostEqual(after["input_equiv"], weight(*M3) + weight(*S2))
        self.assertEqual((before["messages"], after["messages"]), (4, 2))
        self.assertAlmostEqual(rep["by_family"]["after"]["opus"]["input_equiv"], weight(*S2))
        self.assertAlmostEqual(rep["by_family"]["after"]["opus"]["share_pct"],
                               100.0 * weight(*S2) / (weight(*M3) + weight(*S2)), places=1)
        self.assertEqual(rep["opus_in_subagent"]["by_period"], {"before": 0, "after": 1})

    def test_since_until_filtering(self):
        rep = self.report("--project", "alpha", "--since", "2026-11-27", "--until", "2026-11-28")
        self.assertAlmostEqual(rep["totals"]["all"]["input_equiv"], weight(*M2) + weight(*S3))
        self.assertEqual(rep["opus_in_subagent"]["total"], 0)
        everything = self.report("--until", "2026-11-26")
        self.assertAlmostEqual(everything["totals"]["all"]["input_equiv"],
                               weight(*M1) + weight(*S1) + weight(*OTHER))

    def test_stale_file_is_skipped_by_mtime(self):
        old = self.root / "proj-beta" / "s9.jsonl"
        os.utime(old, (1_700_000_000, 1_700_000_000))  # 2023: cannot hold anything newer than --since
        rep = self.report("--since", "2026-11-01")
        self.assertAlmostEqual(rep["totals"]["all"]["input_equiv"],
                               sum(weight(*u) for u in (M1, M2, M3, S1, S2, S3)))

    def test_project_filter(self):
        rep = self.report("--project", "BETA")
        self.assertAlmostEqual(rep["totals"]["all"]["input_equiv"], weight(*OTHER))
        self.assertEqual([r["role"] for r in rep["by_role"]], ["session"])

    def test_missing_main_transcript_leaves_no_model_uncountable(self):
        (self.root / "proj-alpha" / "s1.jsonl").unlink()
        roles = {r["role"]: r for r in self.report("--project", "alpha")["by_role"]}
        self.assertEqual(roles["Explore"]["no_explicit_model_known"], 0)
        self.assertEqual(roles["Explore"]["count"], 1)

    def test_text_output_tables(self):
        proc = self.run_script("--project", "alpha", "--split", "2026-11-28")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for expected in ("By model family", "Session vs subagent", "By role", "Opus in subagent",
                         "before", "after", "opus", "Explore", "general-purpose"):
            self.assertIn(expected, proc.stdout)

    def test_empty_data(self):
        empty = self.root / "nothing-here"
        empty.mkdir()
        text = self.run_script("--projects-dir", str(empty), projects=False)
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("No usage data found", text.stdout)
        js = self.run_script("--json", "--projects-dir", str(empty), projects=False)
        self.assertEqual(js.returncode, 0, js.stderr)
        self.assertTrue(json.loads(js.stdout)["empty"])
        missing = self.run_script("--projects-dir", str(self.root / "does-not-exist"), projects=False)
        self.assertEqual(missing.returncode, 0)
        self.assertIn("No usage data found", missing.stdout)

    def test_bad_arguments(self):
        self.assertNotEqual(self.run_script("--since", "yesterday").returncode, 0)
        self.assertNotEqual(self.run_script("--since", "2026-12-01", "--until", "2026-11-01").returncode, 0)


if __name__ == "__main__":
    unittest.main()
