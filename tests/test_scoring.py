from anl4.scoring.score import leaderboard, rca_score, score_run, trend_points
from anl4.topology.generator import expand, load_spec

TOPOLOGY = expand(load_spec("laptop-3cran"))


def at(seconds):
    return f"2026-01-01T00:{seconds // 60:02d}:{seconds % 60:02d}+00:00"


def run(*injections):
    return {"id": "run", "kind": "scenario", "started_at": at(0), "ended_at": at(600),
            "injections": [{"id": f"inj{n}", "fault": fault, "target": target, "injected_at": at(t), "error": None}
                           for n, (fault, target, t) in enumerate(injections)]}


def incident(id, scope, opened, finding=None, resolved=None):
    return {"id": id, "scope": scope, "opened_at": at(opened), "diagnosed_at": at(opened + 8) if finding else None,
            "resolved_at": at(resolved) if resolved else None, "finding": finding,
            "symptoms": [{"first_seen": at(opened)}]}


def test_a_correct_diagnosis_and_action_score_fully_with_timings():
    report = score_run(run(("gnb-down", "cran-1-gnb-1", 10)),
                       [incident("i1", "cran-1-gnb-1", 17, {"fault_class": "gnb-down", "root_entity": "cran-1-gnb-1"}, 40)],
                       [{"incident_id": "i1", "action": "restart_gnb", "target": "cran-1-gnb-1",
                         "executed_at": at(26), "state": "verified"}], [], TOPOLOGY)
    row = report["injections"][0]
    assert (row["detect_s"], row["diagnose_s"], row["rca"], row["action_correct"], row["mttr_s"]) == (7, 8, 1.0, True, 30)
    [point] = trend_points([report], at(0))
    assert (point["diagnose_s"], point["rca"], point["mttr_s"]) == (8, 1.0, 30)
    assert trend_points([report], at(60)) == []


def test_unrelated_incidents_are_false_positives_and_undetected_faults_are_missed():
    report = score_run(run(("n6-route-lost", "cran-3-upf", 10)), [incident("i1", "cran-1-gnb-1", 15)], [], [], TOPOLOGY)
    assert report["summary"]["missed"] == 1 and report["summary"]["false_positives"] == 1


def test_rca_gives_half_credit_for_right_entity_wrong_class():
    assert rca_score({"fault_class": "n3-latency", "root_entity": "cran-1-gnb-1"}, "n3-blackhole", "cran-1-gnb-1") == 0.5
    assert rca_score(None, "gnb-down", "cran-1-gnb-1") == 0.0


def test_leaderboard_ranks_harnesses_on_the_same_program_by_accuracy_then_fix_time():
    def solo(harness, finding_class, resolved, state="verified", **program):
        data = run(("gnb-down", "cran-1-gnb-1", 10), ("n6-route-lost", "cran-3-upf", 200))
        data["params"] = {"seed": 1, **program, "harness": harness}
        data["kind"] = "chaos"
        finding = {"fault_class": finding_class, "root_entity": "cran-1-gnb-1", "harness": harness}
        return score_run(data, [incident("i1", "cran-1-gnb-1", 17, finding, resolved)],
                         [{"incident_id": "i1", "action": "restart_gnb", "target": "cran-1-gnb-1",
                           "executed_at": at(26), "state": state}], [], TOPOLOGY)
    boards = leaderboard([solo("wrong", "n3-latency", 20), solo("slow", "gnb-down", 80), solo("fast", "gnb-down", 40),
                          solo("unfixed", "gnb-down", 30, "failed"), solo("other", "gnb-down", 40, seed=2)])
    assert sorted(len(board["rows"]) for board in boards) == [1, 4]  # another seed is another table
    rows = max((board["rows"] for board in boards), key=len)
    assert [row["harness"] for row in rows] == ["fast", "slow", "unfixed", "wrong"]
    assert (rows[0]["fix_s"], rows[2]["fix_s"], rows[3]["rca"]) == (30, None, 0.5)
    assert rows[0]["by_fault"] == {"gnb-down": {"rca": 1.0, "count": 1}}  # the undetected route does not count
