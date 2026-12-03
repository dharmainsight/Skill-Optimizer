#!/usr/bin/env python3
"""Compare paired outcomes of two optimization procedures under a fixed budget."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean

from optimizer import nonempty, require


def unique_keys(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def fields(value, names, label):
    require(isinstance(value, dict) and set(value) == set(names), f"unexpected or missing fields: {label}")


def compare(plan, results):
    fields(plan, ("protocol", "optimizers", "tasks"), "plan")
    fields(plan["optimizers"], ("old", "new"), "optimizers")
    versions = plan["optimizers"]
    require(nonempty(plan["protocol"]) and all(map(nonempty, versions.values()))
            and versions["old"] != versions["new"], "distinct optimizer versions and protocol required")
    tasks = plan["tasks"]
    require(isinstance(tasks, dict) and len(tasks) >= 2 and all(map(nonempty, tasks)),
            "at least two optimization tasks required")
    fields(results, tasks, "result tasks")
    rows = {}
    for task_id, spec in tasks.items():
        fields(spec, ("seed", "budget", "cases", "repeats", "cohort"), task_id)
        cases = spec["cases"]
        require(spec["cohort"] in ("development", "transfer"), f"invalid cohort: {task_id}")
        require(type(spec["repeats"]) is int and spec["repeats"] > 0, f"invalid repeats: {task_id}")
        require(nonempty(spec["seed"]) and type(spec["budget"]) is int and spec["budget"] > 0,
                f"invalid seed or candidate budget: {task_id}")
        require(isinstance(cases, list) and cases and all(map(nonempty, cases))
                and len(set(cases)) == len(cases), f"invalid case IDs: {task_id}")
        trials = [f"{case_id}/{r}" for case_id in cases for r in range(1, spec["repeats"] + 1)]
        arms = results[task_id]
        fields(arms, ("seed", "old", "new"), task_id)
        rates, used = {}, {}
        for arm, run in arms.items():
            keys = ("revision", "outcomes") if arm == "seed" else ("revision", "outcomes", "used")
            fields(run, keys, f"{task_id}/{arm}")
            require(nonempty(run["revision"]), f"missing returned revision: {task_id}/{arm}")
            if arm == "seed":
                require(run["revision"] == spec["seed"], f"wrong seed: {task_id}")
            else:
                used[arm] = run["used"]
                require(type(run["used"]) is int and 0 <= run["used"] <= spec["budget"],
                        f"invalid candidate count: {task_id}/{arm}")
                require(run["used"] or run["revision"] == spec["seed"],
                        f"new revision with zero candidates: {task_id}/{arm}")
            outcomes = run["outcomes"]
            fields(outcomes, trials, f"{task_id}/{arm} trial IDs")
            require(all(type(x) is bool for x in outcomes.values()), f"missing or invalid outcome: {task_id}/{arm}")
            rates[arm] = mean(outcomes.values())
        rows[task_id] = {
            "cohort": spec["cohort"], "trials": len(trials), "success_rate": rates, "candidates_used": used,
            "gain_over_seed": {arm: rates[arm] - rates["seed"] for arm in versions},
            "regressed_vs_old": [i for i in trials if arms["old"]["outcomes"][i] and not arms["new"]["outcomes"][i]],
        }
    gains = {arm: mean(row["gain_over_seed"][arm] for row in rows.values()) for arm in versions}
    cohort_delta = {}
    for cohort in ("development", "transfer"):
        gains_for_cohort = [row["success_rate"]["new"] - row["success_rate"]["old"]
                            for row in rows.values() if row["cohort"] == cohort]
        cohort_delta[cohort] = mean(gains_for_cohort) if gains_for_cohort else None
    return {"scope": "paired_diagnostic", "new_minus_old_by_cohort": cohort_delta, "protocol": plan["protocol"], "optimizers": versions,
            "tasks": rows, "mean_gain_over_seed": gains, "new_minus_old": gains["new"] - gains["old"]}


def report(plan_path, expected_sha, results_path):
    raw = Path(plan_path).read_bytes()
    actual_sha = hashlib.sha256(raw).hexdigest()
    require(actual_sha == expected_sha, "plan differs from pinned SHA-256")
    results = json.loads(Path(results_path).read_bytes(), object_pairs_hook=unique_keys)
    fields(results, ("plan_sha256", "tasks"), "results")
    require(results["plan_sha256"] == actual_sha, "results reference another plan")
    return {"plan_sha256": actual_sha, **compare(json.loads(raw, object_pairs_hook=unique_keys), results["tasks"])}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan", required=True)
    p.add_argument("--plan-sha256", required=True)
    p.add_argument("--results", required=True)
    args = p.parse_args()
    try:
        outcome = report(args.plan, args.plan_sha256, args.results)
    except (OSError, ValueError) as exc:
        p.exit(2, f"{exc}\n")
    print(json.dumps(outcome, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
