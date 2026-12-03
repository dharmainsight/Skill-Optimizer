import tempfile
import unittest
from pathlib import Path

from meta_compare import compare, report
from optimizer import sha, write


class MetaComparisonTests(unittest.TestCase):
    def setUp(self):
        self.plan = {"protocol": "fixture", "optimizers": {"old": "o", "new": "n"}, "tasks": {}}
        self.runs = {}
        # Unequal panel sizes, with a loss on the smaller task.
        for name, old, new in (("a", [False, False, False], [True, True, True]), ("b", [True], [False])):
            ids = [str(i) for i in range(len(old))]
            self.plan["tasks"][name] = {"seed": name, "budget": 1, "cohort": "development", "cases": ids, "repeats": 1}
            ids = [i + "/1" for i in ids]
            self.runs[name] = {
                "seed": {"revision": name, "outcomes": dict.fromkeys(ids, False)},
                "old": {"revision": "o1", "used": 1, "outcomes": dict(zip(ids, old))},
                "new": {"revision": "n1", "used": 1, "outcomes": dict(zip(ids, new))},
            }

    def test_macro_average_and_regression(self):
        r = compare(self.plan, self.runs)
        self.assertEqual(r["mean_gain_over_seed"], {"old": .5, "new": .5})
        self.assertEqual(r["new_minus_old"], 0)
        self.assertEqual(r["tasks"]["b"]["regressed_vs_old"], ["0/1"])

    def test_cohorts_and_missing_repeat(self):
        self.plan["tasks"]["b"]["cohort"] = "transfer"
        self.assertEqual(compare(self.plan, self.runs)["new_minus_old_by_cohort"],
                         {"development": 1, "transfer": -1})
        self.plan["tasks"]["b"]["repeats"] = 2
        with self.assertRaises(ValueError): compare(self.plan, self.runs)

    def test_missing_task_or_trial(self):
        del self.runs["b"]["old"]["outcomes"]["0/1"]
        with self.assertRaises(ValueError): compare(self.plan, self.runs)
        del self.runs["b"]
        with self.assertRaises(ValueError): compare(self.plan, self.runs)

    def test_invalid_outcome(self):
        for value in (None, 1, "false"):
            self.runs["b"]["new"]["outcomes"]["0/1"] = value
            with self.subTest(value=value), self.assertRaises(ValueError): compare(self.plan, self.runs)

    def test_retain_seed_and_enforce_budget(self):
        r = self.runs["a"]["new"]
        for value in (0, 2, True, -1):
            r["used"] = value
            with self.subTest(value=value), self.assertRaises(ValueError): compare(self.plan, self.runs)
        r.update(revision="a", used=0, outcomes=dict(self.runs["a"]["seed"]["outcomes"]))
        self.assertEqual(compare(self.plan, self.runs)["tasks"]["a"]["gain_over_seed"]["new"], 0)

    def test_duplicate_trials_and_wrong_seed(self):
        self.runs["a"]["seed"]["revision"] = "b"
        with self.assertRaises(ValueError): compare(self.plan, self.runs)
        self.runs["a"]["seed"]["revision"] = "a"
        self.plan["tasks"]["a"]["cases"].append("0")
        with self.assertRaises(ValueError): compare(self.plan, self.runs)

    def test_duplicate_json_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan, results = Path(tmp)/"plan", Path(tmp)/"results"
            write(plan, self.plan)
            results.write_text('{"tasks":{},"tasks":{}}')
            with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
                report(plan, sha(plan), results)

    def test_plan_pin_and_result_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan, results = Path(tmp)/"plan", Path(tmp)/"results"
            write(plan, self.plan)
            pinned = sha(plan)
            write(results, {"plan_sha256": pinned, "tasks": self.runs})
            self.assertEqual(report(plan, pinned, results)["plan_sha256"], pinned)
            self.plan["tasks"]["b"]["budget"] += 1
            write(plan, self.plan)
            with self.assertRaises(ValueError): report(plan, pinned, results)
            with self.assertRaises(ValueError): report(plan, sha(plan), results)
