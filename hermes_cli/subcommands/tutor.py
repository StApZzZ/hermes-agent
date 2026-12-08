"""``hermes tutor`` subcommand parser."""

from __future__ import annotations

import argparse


def _session(parser) -> None:
    parser.add_argument("session", metavar="SESSION", help="Session id from `hermes tutor start` / `status`")


def _build_session_parsers(sub) -> None:
    from hermes_cli import tutor_store as store

    status = sub.add_parser("status", help="Open sessions, where each stands, reviews due")
    status.add_argument("--json", action="store_true", help="Machine-readable output")

    start = sub.add_parser("start", help="Open a session and print its id")
    start.add_argument("goal", help="What the learner wants to understand or practise")
    start.add_argument("--kind", choices=store.KINDS, default="teach")

    show = sub.add_parser("show", help="One session: goal, assessment, plan, recorded answers")
    _session(show)
    show.add_argument("--json", action="store_true")

    assess = sub.add_parser(
        "assess", help="Record the probe's finding (JSON on stdin or --file)",
        description='Input: {"summary": "...", "strands": [{"strand": "...", "floor": "...", '
                    '"ceiling": "...", "untested": "..."}]}')
    _session(assess)
    assess.add_argument("--file", default="-", help="JSON file (default: stdin)")

    plan = sub.add_parser(
        "plan", help="Set (text on stdin or --file) or show the lesson's dependency map",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Plan text, one statement per line:\n"
                    "  slug: label         a landmark of understanding\n"
                    "  slug -> slug        the first is a prerequisite of the second\n"
                    "Setting a plan replaces the previous one whole; keep the slugs of nodes that stay.")
    psub = plan.add_subparsers(dest="plan_action", required=True)
    plan_set = psub.add_parser("set", help="Replace the plan (text on stdin or --file)")
    _session(plan_set)
    plan_set.add_argument("--file", default="-", help="Plan text file (default: stdin)")
    plan_show = psub.add_parser("show", help="Show the plan with the current node marked")
    _session(plan_show)
    plan_show.add_argument("--format", choices=("outline", "mermaid", "json"), default="outline")

    record = sub.add_parser("record", help="Record one answered question")
    _session(record)
    record.add_argument("--type", dest="answer_type", choices=store.ANSWER_TYPES, required=True)
    record.add_argument("--result", choices=store.RESULTS, required=True,
                        help="unknown = the learner said they don't know (a gap, not a wrong answer)")
    record.add_argument("--node", default=None, help="Plan node the question belongs to (predict/check)")
    record.add_argument("--confidence", type=int, default=None, metavar="0-100")
    record.add_argument("--note", default="", help="What the answer showed about the learner's model")

    problem = sub.add_parser("problem", help="Record one concluded practice problem")
    _session(problem)
    problem.add_argument("--mode", choices=store.PRACTICE_MODES, required=True)
    problem.add_argument("--outcome", choices=store.OUTCOMES, required=True)
    problem.add_argument("--target", action="append", default=[], metavar="PROPOSITION",
                         help="Proposition id the problem exercised (repeatable)")
    problem.add_argument("--rung", type=int, default=None, metavar="0-5", help="Deepest hint used")
    problem.add_argument("--miss", dest="miss_class", choices=store.MISS_CLASSES, default=None)
    problem.add_argument("--retest", action="store_true", help="Pose it again on a fresh surface before closing")
    problem.add_argument("--note", default="")

    close = sub.add_parser("close", help="Close a session")
    _session(close)
    close.add_argument("--summary", default="")


def _build_graph_parser(sub) -> None:
    graph = sub.add_parser("graph", help="The knowledge graph: propositions taught and the reasoning between them")
    gsub = graph.add_subparsers(dest="graph_action")

    add = gsub.add_parser("add", help="Record a proposition and print its id")
    add.add_argument("--name", required=True, help="Short glossary-style label")
    add.add_argument("--statement", required=True, help="One true, self-contained statement about the subject")
    add.add_argument("--alias", action="append", default=[])
    add.add_argument("--session", default="", help="The session that taught it")

    link = gsub.add_parser("link", help="Record that premises jointly entail a conclusion")
    link.add_argument("--premise", action="append", default=[], required=True, metavar="ID")
    link.add_argument("--conclusion", required=True, metavar="ID")
    link.add_argument("--session", default="")

    listing = gsub.add_parser("list", help="List propositions")
    listing.add_argument("--session", default="", help="Only those a session taught")
    listing.add_argument("--json", action="store_true")

    find = gsub.add_parser("find", help="Search names, statements and aliases")
    find.add_argument("query")
    find.add_argument("--json", action="store_true")

    chains = gsub.add_parser("chains", help="Chains a proposition is a premise or conclusion of")
    chains.add_argument("id")

    export = gsub.add_parser("export", help="The whole graph")
    export.add_argument("--format", choices=("json", "mermaid"), default="json")

    imp = gsub.add_parser("import-learnharness", help="Copy the graph of a LearnHarness desktop app")
    imp.add_argument("--data-dir", default=None, help="Its data folder (default: the app's standard location)")


def _build_review_parser(sub) -> None:
    review = sub.add_parser("review", help="Spaced review of propositions")
    rsub = review.add_subparsers(dest="review_action")

    due = rsub.add_parser("due", help="Propositions due for recall today")
    due.add_argument("--limit", type=int, default=20)
    due.add_argument("--json", action="store_true")

    enrol = rsub.add_parser("add", help="Put propositions into review")
    enrol.add_argument("ids", nargs="+", metavar="PROPOSITION")

    rate = rsub.add_parser("rate", help="Record how a recall went")
    rate.add_argument("id", metavar="PROPOSITION")
    rate.add_argument("rating", choices=("again", "hard", "good", "easy"))


def build_tutor_parser(subparsers) -> None:
    """Attach the ``tutor`` subcommand to ``subparsers``."""
    from hermes_cli.tutor import cmd_tutor

    parser = subparsers.add_parser(
        "tutor", help="The learner's record behind /tutor: sessions, lesson plans, knowledge graph, reviews",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Tutor mode teaches from where your understanding ends to a goal you name: it probes,\n"
                    "plans a dependency map, teaches one reasoning step at a time, then drills recall.\n"
                    "Start it in any chat with /tutor <what you want to understand> (or /tutor-practice).\n\n"
                    "This command is the record the tutor keeps and reads, per profile:\n"
                    "  hermes tutor status               open sessions and reviews due\n"
                    "  hermes tutor graph list           what has been taught so far\n"
                    "  hermes tutor review due           what to recall today")
    sub = parser.add_subparsers(dest="tutor_action")
    _build_session_parsers(sub)
    _build_graph_parser(sub)
    _build_review_parser(sub)
    parser.set_defaults(func=cmd_tutor)
