"""The learner's record on disk: sessions, their plans and evidence, the review schedule.

Layout under ``<HERMES_HOME>/tutor/`` (per profile; resolved at call time, never at import)::

    format.json               {"version": 1}
    sessions/<id>.json        one learning session: goal, assessment, plan, evidence events
    graph/nodes.jsonl         propositions (tutor_graph)
    graph/chains.jsonl        reasoning chains (tutor_graph)
    reviews.json              the spaced-review schedule (tutor_review)

A session's phase is never stored: it is read off what the session holds (an assessment, a plan,
a node-tagged answer), so a record edited by hand or written by an older version cannot disagree
with itself.
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import UTC, date, datetime
from pathlib import Path

from hermes_cli import tutor_review
from hermes_cli.tutor_plan import Plan
from hermes_constants import get_hermes_home, mkdir_under_hermes_home
from utils.files import atomic_json_write

FORMAT_VERSION = 1
KINDS = ("teach", "practice")
ANSWER_TYPES = ("probe", "predict", "check")
RESULTS = ("right", "wrong", "unknown")
PRACTICE_MODES = ("recall", "discrimination", "composition")
OUTCOMES = ("solved", "hinted", "moved_on", "surrendered")
MISS_CLASSES = ("cue", "discrimination", "execution", "careless", "structural")

_SESSION_ID = re.compile(r"^(teach|practice)-\d{8}-[0-9a-f]{4,}$")


class TutorError(ValueError):
    """A request the record cannot honour (unknown session, wrong kind, bad value)."""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def tutor_root() -> Path:
    return get_hermes_home() / "tutor"


def _ensure(path: Path) -> Path:
    mkdir_under_hermes_home(path)
    marker = tutor_root() / "format.json"
    if not marker.exists():
        atomic_json_write(marker, {"version": FORMAT_VERSION})
    return path


def sessions_dir() -> Path:
    return _ensure(tutor_root() / "sessions")


def graph_dir() -> Path:
    return _ensure(tutor_root() / "graph")


def _session_path(session_id: str) -> Path:
    if not _SESSION_ID.match(session_id):
        raise TutorError(f"not a session id: {session_id!r}")
    return tutor_root() / "sessions" / f"{session_id}.json"


def load_session(session_id: str) -> dict:
    path = _session_path(session_id)
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise TutorError(f"no learning session {session_id}") from None


def _save(session: dict) -> dict:
    session["updated_at"] = now_iso()
    atomic_json_write(sessions_dir() / f"{session['id']}.json", session)
    return session


def start_session(kind: str, goal: str, *, today: date | None = None) -> dict:
    goal = goal.strip()
    if kind not in KINDS:
        raise TutorError(f"kind must be one of {', '.join(KINDS)}")
    if not goal:
        raise TutorError("a session needs a goal: what the learner wants to understand or practise")
    stamp = (today or datetime.now(UTC).date()).strftime("%Y%m%d")
    created = now_iso()
    return _save({"id": f"{kind}-{stamp}-{secrets.token_hex(3)}", "kind": kind, "goal": goal, "status": "open",
                  "created_at": created, "updated_at": created, "assessment": None, "plan": None,
                  "plan_revisions": 0, "events": [], "summary": ""})


def list_sessions() -> list[dict]:
    """Every readable session, most recently touched first."""
    directory = tutor_root() / "sessions"
    sessions = []
    for path in directory.glob("*.json") if directory.is_dir() else []:
        try:
            session = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(session, dict) and session.get("id") == path.stem:
            sessions.append(session)
    return sorted(sessions, key=lambda s: s.get("updated_at", ""), reverse=True)


def session_phase(session: dict) -> str:
    """Where the session stands, read off its contents."""
    if session.get("status") == "closed":
        return "closed"
    if session["kind"] == "practice":
        return "practice"
    if not session.get("assessment"):
        return "probe"
    if not any(event.get("node") for event in session.get("events", []) if event["type"] in ("predict", "check")):
        return "plan"
    return "teach"


def tagged_nodes(session: dict) -> list[str]:
    return [event["node"] for event in session.get("events", [])
            if event["type"] in ("predict", "check") and event.get("node")]


def set_assessment(session_id: str, summary: str, strands: list[dict]) -> dict:
    """Record the probe's finding: per prerequisite strand, what the learner reliably reasons from
    (floor), where the reasoning ran out (ceiling), and what was never tested."""
    session = load_session(session_id)
    if session["kind"] != "teach":
        raise TutorError("only a teach session has a probe assessment")
    cleaned = []
    for strand in strands:
        name = str(strand.get("strand", "")).strip()
        if not name:
            raise TutorError("every strand needs a 'strand' name")
        cleaned.append({"strand": name, **{key: str(strand.get(key, "")).strip()
                                           for key in ("floor", "ceiling", "untested")}})
    if not cleaned:
        raise TutorError("an assessment needs at least one strand")
    session["assessment"] = {"summary": summary.strip(), "strands": cleaned, "at": now_iso()}
    return _save(session)


def set_plan(session_id: str, plan: Plan) -> dict:
    session = load_session(session_id)
    if session["kind"] != "teach":
        raise TutorError("only a teach session has a plan")
    session["plan"] = plan.to_json()
    session["plan_revisions"] = int(session.get("plan_revisions", 0)) + 1
    return _save(session)


def _confidence(value: int | None) -> int | None:
    if value is None:
        return None
    if not 0 <= value <= 100:
        raise TutorError("confidence is a percentage, 0-100")
    return value


def record_answer(session_id: str, *, answer_type: str, result: str, node: str | None = None,
                  confidence: int | None = None, note: str = "") -> dict:
    """Record one answered question. ``unknown`` is "I don't know": a gap, never a wrong answer,
    and it carries no confidence."""
    session = load_session(session_id)
    if answer_type not in ANSWER_TYPES or result not in RESULTS:
        raise TutorError(f"type is one of {', '.join(ANSWER_TYPES)}; result one of {', '.join(RESULTS)}")
    if answer_type in ("predict", "check"):
        nodes = Plan.from_json(session.get("plan")).nodes
        if node not in nodes:
            known = ", ".join(nodes) or "none: set a plan first"
            raise TutorError(f"a {answer_type} is tagged with a plan node; '{node}' is not one (nodes: {known})")
    session["events"].append({"at": now_iso(), "type": answer_type, "node": node, "result": result,
                              "confidence": None if result == "unknown" else _confidence(confidence),
                              "note": note.strip()})
    return _save(session)


def record_problem(session_id: str, *, mode: str, outcome: str, targets: list[str], rung: int | None = None,
                   miss_class: str | None = None, retest: bool = False, note: str = "") -> dict:
    """Record one concluded practice problem: what it exercised and how it went."""
    session = load_session(session_id)
    if session["kind"] != "practice":
        raise TutorError("problems are recorded in a practice session")
    if mode not in PRACTICE_MODES or outcome not in OUTCOMES:
        raise TutorError(f"mode is one of {', '.join(PRACTICE_MODES)}; outcome one of {', '.join(OUTCOMES)}")
    if rung is not None and not 0 <= rung <= 5:
        raise TutorError("rung is the deepest hint used, 0-5")
    if miss_class is not None and miss_class not in MISS_CLASSES:
        raise TutorError(f"miss class is one of {', '.join(MISS_CLASSES)}")
    session["events"].append({"at": now_iso(), "type": "problem", "mode": mode, "outcome": outcome,
                              "targets": targets, "rung": rung, "miss_class": miss_class, "retest": retest,
                              "note": note.strip()})
    return _save(session)


def close_session(session_id: str, summary: str = "") -> dict:
    session = load_session(session_id)
    session["status"] = "closed"
    if summary.strip():
        session["summary"] = summary.strip()
    return _save(session)


def _reviews_path() -> Path:
    return tutor_root() / "reviews.json"


def load_reviews() -> dict[str, dict]:
    try:
        data = json.loads(_reviews_path().read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, ValueError):
        return {}
    items = data.get("items") if isinstance(data, dict) else None
    return items if isinstance(items, dict) else {}


def _save_reviews(items: dict[str, dict]) -> None:
    _ensure(tutor_root())
    atomic_json_write(_reviews_path(), {"version": FORMAT_VERSION, "items": items})


def enrol_reviews(proposition_ids: list[str], today: date) -> list[str]:
    """Put propositions into spaced review; returns the ones that were not already there."""
    items = load_reviews()
    added = [pid for pid in dict.fromkeys(proposition_ids) if pid not in items]
    for pid in added:
        items[pid] = tutor_review.new_item(today)
    if added:
        _save_reviews(items)
    return added


def rate_review(proposition_id: str, rating: str, today: date) -> dict:
    items = load_reviews()
    if proposition_id not in items:
        raise TutorError(f"{proposition_id} is not in review: enrol it first")
    if rating not in tutor_review.RATINGS:
        raise TutorError(f"rating is one of {', '.join(tutor_review.RATINGS)}")
    items[proposition_id] = tutor_review.rate(items[proposition_id], rating, today)
    _save_reviews(items)
    return items[proposition_id]
