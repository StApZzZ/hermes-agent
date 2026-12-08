"""``hermes tutor``: the learner's record that tutor mode keeps and reads.

Tutor mode itself is the bundled ``tutor`` / ``tutor-practice`` skills, loaded by ``/tutor`` in any
chat as a user turn (system prompt untouched). The method needs state that outlives a conversation:
what the probe found, the lesson's dependency map, which step the learner is on, what has been
taught, what is due for recall. That state lives here, behind a CLI the tutoring agent drives
through its terminal, so it is one record for the bot, the CLI and every client.
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime
from pathlib import Path

from hermes_cli import tutor_graph as graph
from hermes_cli import tutor_store as store
from hermes_cli.tutor_plan import Plan, PlanError, parse_plan, plan_position, render_mermaid, render_outline


def _today() -> date:
    from hermes_time import get_timezone
    return datetime.now(get_timezone()).date()


def _read_input(source: str) -> str:
    return sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8-sig")


def _emit(data) -> int:
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def session_view(session: dict) -> dict:
    """A session as the tutor needs it back: its stored fields plus the derived phase and position."""
    plan = Plan.from_json(session.get("plan"))
    return {**session, "phase": store.session_phase(session),
            "position": plan_position(plan, store.tagged_nodes(session)) if plan.nodes else None}


def status_view() -> dict:
    """Everything a new conversation needs to pick tutoring back up."""
    sessions = [session_view(s) for s in store.list_sessions()]
    nodes = graph.load_graph(store.tutor_root() / "graph").nodes
    reviews = store.load_reviews()
    from hermes_cli.tutor_review import due_ids
    open_sessions = [{key: s[key] for key in ("id", "kind", "goal", "phase", "position", "updated_at")}
                     for s in sessions if s["status"] == "open"]
    return {
        "open_sessions": open_sessions,
        "closed_sessions": sum(1 for s in sessions if s["status"] == "closed"),
        "propositions": len(nodes),
        "in_review": len(reviews),
        "due_today": [pid for pid in due_ids(reviews, _today()) if pid in nodes],
        "next_step": next_step(open_sessions),
    }


def next_step(open_sessions: list[dict]) -> str:
    """What the tutoring agent does right after reading the status. It is said here, in the
    command's own answer, because an agent that only read it in the skill went straight to its
    first question and left the lesson with no session to resume from."""
    if not open_sessions:
        return ('No session is open. Before your first question, open one: hermes tutor start '
                '"<the goal in the learner\'s words>" (practice: add --kind practice).')
    latest = open_sessions[0]
    return (f"Continue {latest['id']} if the learner's request is the same goal (hermes tutor show "
            f"{latest['id']} --json); for a different goal open a new session with hermes tutor start.")


def _status(args) -> int:
    view = status_view()
    if args.json:
        return _emit(view)
    if not view["open_sessions"]:
        print("No open tutor sessions. Start one in a chat: /tutor <what you want to understand>")
    for session in view["open_sessions"]:
        current = (session["position"] or {}).get("current")
        where = f", at '{current}'" if current else ""
        print(f"{session['id']}  [{session['kind']}, {session['phase']}{where}]  {session['goal']}")
    print(f"\nTaught so far: {view['propositions']} propositions; in review: {view['in_review']}, "
          f"due today: {len(view['due_today'])}; closed sessions: {view['closed_sessions']}")
    return 0


def _start(args) -> int:
    session = store.start_session(args.kind, args.goal)
    print(session["id"])
    return 0


def _show(args) -> int:
    view = session_view(store.load_session(args.session))
    if args.json:
        return _emit(view)
    print(f"{view['id']}  [{view['kind']}, {view['phase']}]  {view['goal']}")
    if view.get("assessment"):
        print(f"\nAssessment: {view['assessment']['summary']}")
        for strand in view["assessment"]["strands"]:
            print(f"  - {strand['strand']}: floor: {strand['floor'] or '?'}; ceiling: {strand['ceiling'] or '?'}"
                  + (f"; untested: {strand['untested']}" if strand["untested"] else ""))
    if view.get("plan"):
        print(f"\nPlan (revision {view['plan_revisions']}):")
        print(render_outline(Plan.from_json(view["plan"]), store.tagged_nodes(view)))
    if view["events"]:
        print(f"\nLast answers ({len(view['events'])} recorded):")
    for event in view["events"][-10:]:
        if event["type"] == "problem":
            print(f"  problem [{event['mode']}] {event['outcome']}"
                  + (f", hint rung {event['rung']}" if event["rung"] is not None else "")
                  + (f", miss: {event['miss_class']}" if event["miss_class"] else "")
                  + (" (retest)" if event["retest"] else "") + (f": {event['note']}" if event["note"] else ""))
        else:
            confidence = f", confidence {event['confidence']}" if event["confidence"] is not None else ""
            node = f" @{event['node']}" if event["node"] else ""
            print(f"  {event['type']}{node}: {event['result']}{confidence}"
                  + (f": {event['note']}" if event["note"] else ""))
    return 0


def _assess(args) -> int:
    try:
        data = json.loads(_read_input(args.file))
    except ValueError as exc:
        raise store.TutorError(f"the assessment is not valid JSON: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("strands"), list):
        raise store.TutorError('expected {"summary": "...", "strands": [{"strand": ..., "floor": ..., "ceiling": ...}]}')
    session = store.set_assessment(args.session, str(data.get("summary", "")), data["strands"])
    print(f"Assessment recorded for {session['id']}: {len(session['assessment']['strands'])} strand(s). Next: the plan.")
    return 0


def _plan(args) -> int:
    if args.plan_action == "set":
        try:
            plan = parse_plan(_read_input(args.file))
        except PlanError as exc:
            raise store.TutorError("the plan was not saved:\n  " + "\n  ".join(exc.problems)) from None
        session = store.set_plan(args.session, plan)
        print(f"Plan saved (revision {session['plan_revisions']}, {len(plan.nodes)} nodes):")
        print(render_outline(plan, store.tagged_nodes(session)))
        return 0
    session = store.load_session(args.session)
    plan = Plan.from_json(session.get("plan"))
    if not plan.nodes:
        raise store.TutorError(f"{args.session} has no plan yet")
    if args.format == "json":
        return _emit({**plan.to_json(), "position": plan_position(plan, store.tagged_nodes(session))})
    print(render_mermaid(plan) if args.format == "mermaid" else render_outline(plan, store.tagged_nodes(session)))
    return 0


def _record(args) -> int:
    session = store.record_answer(args.session, answer_type=args.answer_type, result=args.result,
                                  node=args.node, confidence=args.confidence, note=args.note)
    print(f"Recorded (answers in {session['id']}: {len(session['events'])}).")
    return 0


def _problem(args) -> int:
    session = store.record_problem(args.session, mode=args.mode, outcome=args.outcome, targets=args.target,
                                   rung=args.rung, miss_class=args.miss_class, retest=args.retest, note=args.note)
    owed = sum(1 for event in session["events"] if event["type"] == "problem" and event["retest"])
    print(f"Recorded. Retests owed before closing: {owed}.")
    return 0


def _close(args) -> int:
    session = store.close_session(args.session, args.summary)
    print(f"Closed {session['id']}.")
    return 0


def _line(node: graph.Proposition) -> str:
    return f"{node.id}  {node.name}: {node.statement}"


def _graph_add(args) -> int:
    node, is_new = graph.add_proposition(store.graph_dir(), name=args.name, statement=args.statement,
                                         aliases=args.alias, source=args.session)
    print(f"{node.id}" + ("" if is_new else "  (already in the graph; source added)"))
    return 0


def _graph_link(args) -> int:
    chain, is_new = graph.add_chain(store.graph_dir(), premises=args.premise, conclusion=args.conclusion,
                                    source=args.session)
    print(f"{chain.id}" + ("" if is_new else "  (already in the graph)"))
    return 0


def _graph_list(args) -> int:
    nodes = list(graph.load_graph(store.tutor_root() / "graph").nodes.values())
    if args.session:
        nodes = [node for node in nodes if args.session in node.sources]
    if args.json:
        return _emit([node.to_json() for node in nodes])
    print("\n".join(_line(node) for node in nodes) or "No propositions yet.")
    return 0


def _graph_find(args) -> int:
    found = graph.find_propositions(graph.load_graph(store.tutor_root() / "graph"), args.query)
    if args.json:
        return _emit([node.to_json() for node in found])
    print("\n".join(_line(node) for node in found) or "Nothing matches.")
    return 0


def _graph_chains(args) -> int:
    loaded = graph.load_graph(store.tutor_root() / "graph")
    if args.id not in loaded.nodes:
        raise store.TutorError(f"no proposition {args.id}")
    for chain in graph.chains_touching(loaded, args.id):
        premises = " + ".join(loaded.nodes[p].name for p in chain.premises)
        print(f"{chain.id}  {premises}  =>  {loaded.nodes[chain.conclusion].name}")
    return 0


def _graph_export(args) -> int:
    loaded = graph.load_graph(store.tutor_root() / "graph")
    if args.format == "mermaid":
        print(graph.render_mermaid(loaded))
        return 0
    return _emit({"propositions": [node.to_json() for node in loaded.nodes.values()],
                  "chains": [chain.to_json() for chain in loaded.chains.values()]})


def _graph_import(args) -> int:
    if not args.data_dir:
        raise store.TutorError("pass --data-dir: the LearnHarness data folder (it holds graph/nodes.jsonl)")
    added = graph.import_learnharness(store.graph_dir(), Path(args.data_dir).expanduser())
    print(f"Imported {added['propositions']} propositions and {added['chains']} chains.")
    return 0


_GRAPH_ACTIONS = {None: _graph_list, "list": _graph_list, "add": _graph_add, "link": _graph_link,
                  "find": _graph_find, "chains": _graph_chains, "export": _graph_export,
                  "import-learnharness": _graph_import}


def _graph(args) -> int:
    action = getattr(args, "graph_action", None)
    if action is None:
        args.session, args.json = "", False
    return _GRAPH_ACTIONS[action](args)


def _review_due(args) -> int:
    from hermes_cli.tutor_review import due_ids
    nodes = graph.load_graph(store.tutor_root() / "graph").nodes
    reviews = store.load_reviews()
    due = [pid for pid in due_ids(reviews, _today()) if pid in nodes][: max(1, getattr(args, "limit", 20))]
    if getattr(args, "json", False):
        return _emit([{**nodes[pid].to_json(), "schedule": reviews[pid]} for pid in due])
    print("\n".join(_line(nodes[pid]) for pid in due) or "Nothing is due today.")
    return 0


def _review_add(args) -> int:
    nodes = graph.load_graph(store.tutor_root() / "graph").nodes
    unknown = [pid for pid in args.ids if pid not in nodes]
    if unknown:
        raise store.TutorError(f"unknown proposition id(s): {', '.join(unknown)}")
    added = store.enrol_reviews(args.ids, _today())
    print(f"In review now: {len(added)} new (of {len(args.ids)} named).")
    return 0


def _review_rate(args) -> int:
    schedule = store.rate_review(args.id, args.rating, _today())
    print(f"Next recall of {args.id}: {schedule['due']} (in {schedule['interval_days']} day(s)).")
    return 0


_REVIEW_ACTIONS = {None: _review_due, "due": _review_due, "add": _review_add, "rate": _review_rate}


def _review(args) -> int:
    return _REVIEW_ACTIONS[getattr(args, "review_action", None)](args)


def _default(args) -> int:
    args.json = False
    return _status(args)


_ACTIONS = {None: _default, "status": _status, "start": _start, "show": _show, "assess": _assess, "plan": _plan,
            "record": _record, "problem": _problem, "close": _close, "graph": _graph, "review": _review}


def cmd_tutor(args) -> None:
    try:
        code = _ACTIONS[getattr(args, "tutor_action", None)](args)
    except (store.TutorError, graph.GraphError, OSError) as exc:
        print(f"hermes tutor: {exc}", file=sys.stderr)
        code = 2
    if code:
        sys.exit(code)
