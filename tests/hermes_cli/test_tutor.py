"""``hermes tutor``: the learner's record behind tutor mode (sessions, plan, graph, reviews)."""

import argparse
import io
import json
from datetime import date

import pytest

from hermes_cli import tutor_graph as graph
from hermes_cli import tutor_review as review
from hermes_cli import tutor_store as store
from hermes_cli.subcommands.tutor import build_tutor_parser
from hermes_cli.tutor_plan import PlanError, parse_plan, plan_position

PLAN = "limits: What a limit says\nslope: Secant slope\nderivative: Derivative\nlimits -> derivative\nslope -> derivative\n"


def run(capsys, monkeypatch, *argv, stdin=None):
    """Run ``hermes tutor <argv>`` through the real parser; returns (exit code, stdout, stderr)."""
    parser = argparse.ArgumentParser()
    build_tutor_parser(parser.add_subparsers(dest="command"))
    args = parser.parse_args(["tutor", *argv])
    if stdin is not None:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    code = 0
    try:
        args.func(args)
    except SystemExit as exc:
        code = exc.code
    out = capsys.readouterr()
    return code, out.out, out.err


def test_a_plan_with_defects_is_rejected_whole_and_names_each_one():
    with pytest.raises(PlanError) as caught:
        parse_plan("a: A\na: again\na -> missing\na -> a\nnot a statement\n")
    text = " | ".join(caught.value.problems)
    assert "defined twice" in text and "missing" in text and "own prerequisite" in text and "not a statement" in text


def test_a_cycle_is_not_a_plan():
    with pytest.raises(PlanError, match="cycle"):
        parse_plan("a: A\nb: B\na -> b\nb -> a\n")


def test_position_follows_the_tagged_answers_and_survives_a_rewrite_that_keeps_slugs():
    plan = parse_plan(PLAN)
    assert plan_position(plan, ["limits", "slope"]) == {
        "current": "slope", "visited": ["limits"], "upcoming": ["derivative"]}
    # The tutor found a missing foundation: a rewrite adds a node and drops none of the old slugs.
    rewritten = parse_plan("ratio: Ratios\n" + PLAN + "ratio -> slope\n")
    position = plan_position(rewritten, ["limits", "slope", "gone-node"])
    assert position["current"] == "slope" and position["visited"] == ["limits"]
    assert position["upcoming"] == ["ratio", "derivative"]


def test_a_session_moves_probe_plan_teach_by_what_it_holds():
    session = store.start_session("teach", "why d/dx x^2 = 2x")
    sid = session["id"]
    assert store.session_phase(session) == "probe"
    store.record_answer(sid, answer_type="probe", result="right", confidence=40)
    assert store.session_phase(store.load_session(sid)) == "probe"
    store.set_assessment(sid, "slopes solid, limits shaky", [{"strand": "limits", "floor": "tables", "ceiling": "epsilon"}])
    assert store.session_phase(store.load_session(sid)) == "plan"
    store.set_plan(sid, parse_plan(PLAN))
    assert store.session_phase(store.load_session(sid)) == "plan"
    store.record_answer(sid, answer_type="check", node="limits", result="right", confidence=80)
    assert store.session_phase(store.load_session(sid)) == "teach"
    assert store.session_phase(store.close_session(sid, "done")) == "closed"


def test_a_check_must_point_at_a_node_of_the_plan():
    sid = store.start_session("teach", "goal")["id"]
    store.set_plan(sid, parse_plan(PLAN))
    with pytest.raises(store.TutorError, match="bogus"):
        store.record_answer(sid, answer_type="check", node="bogus", result="right")
    assert store.load_session(sid)["events"] == []


def test_i_dont_know_is_a_gap_and_carries_no_confidence():
    sid = store.start_session("teach", "goal")["id"]
    store.set_plan(sid, parse_plan(PLAN))
    event = store.record_answer(sid, answer_type="predict", node="slope", result="unknown", confidence=90)["events"][-1]
    assert event["result"] == "unknown" and event["confidence"] is None


def test_problems_belong_to_practice_sessions():
    teach = store.start_session("teach", "goal")["id"]
    with pytest.raises(store.TutorError):
        store.record_problem(teach, mode="recall", outcome="solved", targets=[])
    practice = store.start_session("practice", "derivatives")["id"]
    events = store.record_problem(practice, mode="recall", outcome="hinted", targets=["p_1"], rung=3,
                                  miss_class="cue", retest=True)["events"]
    assert events[-1]["rung"] == 3 and events[-1]["retest"] is True


def test_the_same_statement_taught_twice_is_one_proposition_with_both_sources():
    directory = store.graph_dir()
    first, new_first = graph.add_proposition(directory, name="Secant slope", source="s1",
                                             statement="The slope of a secant is rise over run.")
    again, new_again = graph.add_proposition(directory, name="Slope of a chord", source="s2",
                                             statement="the slope of a  secant is rise over run.")
    assert new_first and not new_again and first.id == again.id
    node = graph.load_graph(directory).nodes[first.id]
    assert node.name == "Secant slope" and node.sources == ["s1", "s2"] and "Slope of a chord" in node.aliases


def test_a_chain_is_its_premise_set_and_needs_known_propositions():
    directory = store.graph_dir()
    a, _ = graph.add_proposition(directory, name="A", statement="A holds.")
    b, _ = graph.add_proposition(directory, name="B", statement="B holds.")
    c, _ = graph.add_proposition(directory, name="C", statement="C holds.")
    chain, is_new = graph.add_chain(directory, premises=[a.id, b.id], conclusion=c.id)
    same, is_new_again = graph.add_chain(directory, premises=[b.id, a.id], conclusion=c.id)
    assert is_new and not is_new_again and chain.id == same.id
    with pytest.raises(graph.GraphError, match="unknown"):
        graph.add_chain(directory, premises=[a.id], conclusion="p_missing")
    with pytest.raises(graph.GraphError, match="own premises"):
        graph.add_chain(directory, premises=[a.id, c.id], conclusion=c.id)
    assert [x.id for x in graph.chains_touching(graph.load_graph(directory), a.id)] == [chain.id]


def test_a_torn_last_line_does_not_cost_the_rest_of_the_graph():
    directory = store.graph_dir()
    node, _ = graph.add_proposition(directory, name="A", statement="A holds.")
    with open(directory / "nodes.jsonl", "a", encoding="utf-8") as ledger:
        ledger.write('{"id": "p_torn", "name": "B", "stat')
    assert list(graph.load_graph(directory).nodes) == [node.id]


def test_importing_a_learnharness_graph_twice_adds_nothing_the_second_time(tmp_path):
    source = tmp_path / "LearnHarness" / "data" / "graph"
    source.mkdir(parents=True)
    (source / "nodes.jsonl").write_text(
        json.dumps({"id": "n_aaaaaaaaaaaa", "name": "Limit", "statement": "A limit is the value approached.",
                    "aliases": ["lim"], "createdAt": "2026-01-01T00:00:00Z"}) + "\n"
        + json.dumps({"id": "n_bbbbbbbbbbbb", "name": "Derivative", "statement": "A derivative is a limit of slopes."}) + "\n"
        + json.dumps({"id": "../evil", "name": "x", "statement": "x"}) + "\n", encoding="utf-8")
    (source / "chains.jsonl").write_text(
        json.dumps({"id": "arg_cccccccccccc", "premises": ["n_aaaaaaaaaaaa"], "conclusion": "n_bbbbbbbbbbbb"}) + "\n"
        + json.dumps({"id": "arg_dddddddddddd", "premises": ["n_missing"], "conclusion": "n_bbbbbbbbbbbb"}) + "\n",
        encoding="utf-8")
    directory = store.graph_dir()
    assert graph.import_learnharness(directory, source.parent) == {"propositions": 2, "chains": 1}
    assert graph.import_learnharness(directory, source.parent) == {"propositions": 0, "chains": 0}
    loaded = graph.load_graph(directory)
    assert loaded.nodes["n_aaaaaaaaaaaa"].aliases == ["lim"] and "arg_cccccccccccc" in loaded.chains


def test_reviews_space_out_on_success_and_restart_on_a_miss():
    day = date(2026, 12, 1)
    item = review.new_item(day)
    assert review.due_ids({"p": item}, day) == ["p"]
    first = review.rate(item, "good", day)
    second = review.rate(first, "good", date.fromisoformat(first["due"]))
    third = review.rate(second, "good", date.fromisoformat(second["due"]))
    assert (first["interval_days"], second["interval_days"]) == (1, 6)
    assert third["interval_days"] > second["interval_days"]
    missed = review.rate(third, "again", date.fromisoformat(third["due"]))
    assert missed["interval_days"] == 1 and missed["reps"] == 0 and missed["lapses"] == 1
    assert missed["ease"] == third["ease"]  # a miss restarts the item without changing its ease
    assert review.due_ids({"p": first}, day) == []


def test_the_most_overdue_review_comes_first():
    items = {"late": {**review.new_item(date(2026, 11, 1))}, "today": {**review.new_item(date(2026, 12, 1))},
             "future": {**review.new_item(date(2026, 12, 9))}}
    assert review.due_ids(items, date(2026, 12, 1)) == ["late", "today"]


def test_the_cli_carries_a_lesson_from_start_to_a_resumable_status(capsys, monkeypatch, tmp_path):
    code, out, _ = run(capsys, monkeypatch, "start", "why d/dx x^2 = 2x")
    sid = out.strip()
    assert code == 0 and sid.startswith("teach-")
    assessment = tmp_path / "assessment.json"
    assessment.write_text(json.dumps({"summary": "ok", "strands": [{"strand": "limits", "floor": "f", "ceiling": "c"}]}),
                          encoding="utf-8")
    assert run(capsys, monkeypatch, "assess", sid, "--file", str(assessment))[0] == 0
    assert run(capsys, monkeypatch, "plan", "set", sid, stdin=PLAN)[0] == 0
    assert run(capsys, monkeypatch, "record", sid, "--type", "check", "--node", "slope", "--result", "wrong",
               "--confidence", "70", "--note", "thinks slope is constant")[0] == 0
    code, out, _ = run(capsys, monkeypatch, "status", "--json")
    (session,) = json.loads(out)["open_sessions"]
    assert session["id"] == sid and session["phase"] == "teach" and session["position"]["current"] == "slope"


def test_status_tells_the_agent_to_open_a_session_until_one_exists(capsys, monkeypatch):
    _, out, _ = run(capsys, monkeypatch, "status", "--json")
    assert "hermes tutor start" in json.loads(out)["next_step"]
    sid = store.start_session("teach", "goal")["id"]
    _, out, _ = run(capsys, monkeypatch, "status", "--json")
    step = json.loads(out)["next_step"]
    assert sid in step and "No session is open" not in step
    store.close_session(sid)
    _, out, _ = run(capsys, monkeypatch, "status", "--json")
    assert "No session is open" in json.loads(out)["next_step"]


def test_the_cli_refuses_a_bad_plan_with_every_defect_and_keeps_the_old_one(capsys, monkeypatch):
    sid = store.start_session("teach", "goal")["id"]
    assert run(capsys, monkeypatch, "plan", "set", sid, stdin=PLAN)[0] == 0
    code, _, err = run(capsys, monkeypatch, "plan", "set", sid, stdin="a: A\na -> b\nb -> b\n")
    assert code == 2 and "undefined node" in err
    assert set(store.load_session(sid)["plan"]["nodes"][0]) == {"id", "label"}
    assert len(store.load_session(sid)["plan"]["nodes"]) == 3


def test_review_due_lists_only_enrolled_propositions_that_are_due(capsys, monkeypatch):
    _, out, _ = run(capsys, monkeypatch, "graph", "add", "--name", "A", "--statement", "A holds.")
    pid = out.split()[0]
    assert run(capsys, monkeypatch, "review", "add", "p_unknown")[0] == 2
    assert run(capsys, monkeypatch, "review", "add", pid)[0] == 0
    assert pid in run(capsys, monkeypatch, "review", "due")[1]
    assert run(capsys, monkeypatch, "review", "rate", pid, "good")[0] == 0
    assert pid not in run(capsys, monkeypatch, "review", "due")[1]


def test_each_profile_has_its_own_record(tmp_path, monkeypatch):
    first, second = tmp_path / "one", tmp_path / "two"
    for home in (first, second):
        home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(first))
    sid = store.start_session("teach", "only in the first home")["id"]
    monkeypatch.setenv("HERMES_HOME", str(second))
    assert store.list_sessions() == []
    with pytest.raises(store.TutorError):
        store.load_session(sid)
    monkeypatch.setenv("HERMES_HOME", str(first))
    assert [s["id"] for s in store.list_sessions()] == [sid]
