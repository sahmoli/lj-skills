"""The host makes decisions and verifies bytes. The planner only checks lineage."""
import copy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from _lj import lj, planner


def state(workflow):
    return dict(schema="lj-state/v1", project_id="p", workflow=workflow, privacy="private",
                input_sha256="a"*64, shards={"query": ["q1", "q2"], "work": ["a", "b"]}, receipts=[])


def receipt(task, **extra):
    return dict(schema="lj-receipt/v1", task_id=task["task_id"], task_sha256=task["task_sha256"],
                status="ok", output_sha256=planner.digest(task["task_id"]),
                checks={k: True for k in task["checks"]}, **extra)


class Execution(unittest.TestCase):
    def advance(self, request, *, stop=None):
        decisions = {}
        frontiers = []
        for _ in range(32):
            result = planner.status(request, decisions=decisions, stop_after=stop)
            frontiers.append(result)
            self.assertFalse(result["publication_authorized"])
            if result["status"] == "ok":
                return frontiers, decisions
            self.assertIn(result["status"], ("need_human", "partial"))
            for task in result["ready"]:
                row = receipt(task)
                if task["task_id"] == "reconcile":
                    row["coverage"] = dict(obtained=["a"], missing=["b"], mismatched=[], unresolved=[])
                request["receipts"].insert(0, row)
            for gate in result["gates"]:
                decisions[gate["challenge"]] = "decision-1"
        self.fail("planner never reached a terminal state")

    def test_receipt_cannot_smuggle_approval_or_hide_a_failed_check(self):
        request = state("WF01")
        task = planner.status(request)["ready"][0]
        for extra in ({"approved": True}, {"checks": {"other": False}}, {"checks": {"other": 1}}):
            request["receipts"] = [{**receipt(task), **extra}]
            with self.assertRaises(ValueError):
                planner.status(request)

    def test_all_workflows_complete_in_any_receipt_order(self):
        for wf in ("WF01", "WF02", "WF03", "WF04", "WF05"):
            s = state(wf)
            trace, decisions = self.advance(s)
            s["receipts"].reverse()
            self.assertEqual(planner.status(s, decisions=decisions), trace[-1])
            self.assertTrue(trace[-1]["complete"])
            if wf == "WF03":
                self.assertTrue(any([t["task_id"] for t in f["ready"]] == ["text", "figure"] for f in trace))
                gates = [g for f in trace for g in f["gates"] if g["gate"] == "claim"]
                self.assertEqual(len(gates), 1)
                self.assertEqual(gates[0]["nodes"], ["text", "figure"])
            if wf == "WF04":
                self.assertEqual(trace[0]["ready"], [])
                self.assertEqual(trace[0]["gates"][0]["gate"], "permission")
                self.assertEqual(planner.status(s)["status"], "need_human")
                s["decisions"] = decisions
                with self.assertRaises(ValueError):
                    planner.status(s)

    def test_reconcile_pauses_and_only_obtained_works_reach_readers(self):
        s = state("WF02")
        trace, decisions = self.advance(s, stop="reconcile")
        self.assertEqual(trace[-1]["coverage"]["missing"], ["b"])
        resumed = planner.status(s, decisions=decisions)
        self.assertEqual(resumed["status"], "need_human")
        self.assertEqual(resumed["gates"][0]["gate"], "corpus")
        decisions[resumed["gates"][0]["challenge"]] = "approve-subset"
        self.assertEqual([t["task_id"] for t in planner.status(s, decisions=decisions)["ready"]], ["read/a"])
        invalid = copy.deepcopy(s)
        invalid["receipts"][0]["coverage"]["obtained"].append("b")
        with self.assertRaises(ValueError):
            planner.status(invalid, decisions=decisions)
        s["input_sha256"] = "b" * 64
        with self.assertRaisesRegex(RuntimeError, "409"):
            planner.status(s, decisions=decisions)

    def test_same_key_in_query_and_work_still_joins_all_queries(self):
        s = state("WF02")
        s["shards"] = {"query": ["same", "other"], "work": ["same"]}
        for _ in range(2):
            s["receipts"].extend(receipt(task) for task in planner.status(s)["ready"])

        def next_work():
            challenge = planner.status(s)["gates"][0]["challenge"]
            task, = planner.status(s, decisions={challenge: "approved"})["ready"]
            self.assertEqual(task["task_id"], "obtain/same")
            self.assertEqual(task["approval_challenge"], challenge)
            return task

        first = next_work()
        next(r for r in s["receipts"] if r["task_id"] == "search/other")["output_sha256"] = "b" * 64
        second = next_work()
        self.assertNotEqual(first["inputs"]["search"], second["inputs"]["search"])
        self.assertNotEqual(first["approval_challenge"], second["approval_challenge"])
        self.assertNotEqual(first["task_sha256"], second["task_sha256"])

    def test_ambiguous_medium_is_not_a_default(self):
        for wf in ("WF05", "WF02"):
            for invalid in ("", False, 0):
                with self.assertRaises(ValueError):
                    planner.status(dict(state(wf), medium=invalid))

    def test_retries_conflicts_and_checks(self):
        request = state("WF01")
        first = planner.status(request)["ready"][0]
        row = receipt(first)
        request["receipts"] = [row, dict(row)]
        self.assertEqual(planner.status(request)["complete"], ["question"])
        request["receipts"][1]["output_sha256"] = "b"*64
        with self.assertRaisesRegex(RuntimeError, "409"):
            planner.status(request)
        request["receipts"] = [dict(row, status="retryable")]
        self.assertEqual(planner.status(request)["status"], "retryable")
        request["receipts"] = []
        request["shards"]["work"] = ["a", "a"]
        with self.assertRaises(ValueError):
            planner.status(request)
        s = state("WF05")
        s["receipts"].append(dict(receipt(planner.status(s)["ready"][0]), checks={}))
        with self.assertRaises(ValueError):
            planner.status(s)

    def test_named_options_and_legacy_aliases(self):
        self.assertEqual(lj.route("lj-fetch"), {"op": "acquire", "skill": "lj-fetch"})
        self.assertEqual(lj.route("acquire"), {"op": "acquire", "skill": "lj-fetch"})
        self.assertEqual(lj.route("capture"), {"op": "capture", "skill": "lj-capture"})
        for workflow in ("WF01", "WF02"):
            owners = {node["id"]: node["skill"] for node in planner.plan(workflow)}
            self.assertEqual(owners["search"], "lj-search")
            self.assertEqual(owners["obtain"], "lj-fetch")
        self.assertEqual(lj.route("lj-design")["skill"], "lj-question")
        self.assertEqual(lj.route("lj-journal")["skill"], "lj-review")
        self.assertEqual(lj.route("lj-workflow")["op"], "frame")
        self.assertEqual(lj.route("grant"), {"op": "grant", "skill": "lj-grant"})
        self.assertEqual(lj.route("lj-grant"), {"skill": "lj-grant", "op": None})
        self.assertNotIn("figure", [n["id"] for n in planner.plan("WF03", text_only=True)])
        self.assertIn("lj-web", [n["skill"] for n in planner.plan("WF05", medium="web")])
        self.assertIn("lj-concept", [n["skill"] for n in planner.plan("WF05")])
        self.assertNotIn("figure", [n["id"] for n in planner.plan("WF03", stop_after="text")])
        with self.assertRaises(ValueError):
            planner.plan("WF01", stop_after="missing")
        with self.assertRaises(ValueError):
            planner.plan("WF02", text_only=True)

    def test_plain_cli_from_empty_directory(self):
        with TemporaryDirectory() as tmp:
            def run(*argv, data=None):
                completed = subprocess.run([sys.executable, "-I", "-S", "-B", str(ROOT/"_lj/lj.py"), *argv],
                                           cwd=tmp, capture_output=True, input=data)
                value = json.loads(completed.stdout)
                self.assertEqual(value["exit"], completed.returncode)
                self.assertFalse(completed.stderr)
                return value
            self.assertEqual(run("plan", "WF02")["status"], "ok")
            self.assertEqual(run("status", "-", data=json.dumps(state("WF04")).encode())["exit"], 10)
            self.assertEqual(run("status", "-", data=b'{"bad":null, "bad":0}')["exit"], 2)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            path, selector = Path(tmp)/"paper.md", Path(tmp)/"locator.json"
            path.write_bytes(b"An exact phrase.")
            selector.write_text(json.dumps(dict(exact="exact phrase", source_id="work")))
            anchor = run("anchor", path, selector)["anchor"]
            selector.write_text(json.dumps(anchor))
            path.write_bytes(b"Now: An exact phrase.")
            self.assertEqual(run("anchor", path, selector)["code"], 409)
            self.assertEqual(run("anchor", path, selector, "--relocate")["exit"], 10)


if __name__ == "__main__":
    unittest.main()
