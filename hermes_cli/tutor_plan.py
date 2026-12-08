"""The lesson plan of a learning session: a dependency map from what the learner holds to the goal.

A plan is a small DAG. Nodes are landmarks of understanding (not turns), an edge ``a -> b`` says
"b is reasoned from a". The tutor writes the whole map at once and rewrites it wholesale when the
learner's answers contradict it; node slugs are permanent so recorded answers keep pointing at the
same landmark across rewrites.

Plan text, one statement per line::

    limits: What a limit says
    slope: Slope of a secant line
    derivative: The derivative as a limit of slopes
    limits -> derivative
    slope -> derivative
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_SLUG = r"[a-z0-9][a-z0-9_-]*"
_NODE_LINE = re.compile(rf"^({_SLUG})\s*:\s*(\S.*)$")
_EDGE_LINE = re.compile(rf"^({_SLUG})\s*-+>\s*({_SLUG})$")


class PlanError(ValueError):
    """The plan text is not a usable dependency map. ``problems`` lists every defect at once, so
    the tutor fixes the plan in one rewrite instead of one error per attempt."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Plan:
    nodes: dict[str, str] = field(default_factory=dict)
    """slug -> label, in the order written."""
    edges: tuple[tuple[str, str], ...] = ()
    """(prerequisite, dependent) pairs."""

    def to_json(self) -> dict:
        return {"nodes": [{"id": slug, "label": label} for slug, label in self.nodes.items()],
                "edges": [list(edge) for edge in self.edges]}

    @classmethod
    def from_json(cls, data: dict | None) -> Plan:
        if not data:
            return cls()
        return cls(nodes={node["id"]: node["label"] for node in data.get("nodes", [])},
                   edges=tuple((a, b) for a, b in data.get("edges", [])))


def topological_order(nodes: dict[str, str], edges: tuple[tuple[str, str], ...]) -> tuple[list[str], set[str]]:
    """Prerequisites-first order, ties broken by the order written, and the nodes left on a cycle."""
    waiting = {slug: 0 for slug in nodes}
    dependents: dict[str, list[str]] = {slug: [] for slug in nodes}
    for before, after in edges:
        waiting[after] += 1
        dependents[before].append(after)
    order: list[str] = []
    ready = [slug for slug in nodes if waiting[slug] == 0]
    while ready:
        slug = ready.pop(0)
        order.append(slug)
        for dependent in dependents[slug]:
            waiting[dependent] -= 1
            if waiting[dependent] == 0:
                ready.append(dependent)
    return order, set(nodes) - set(order)


def parse_plan(text: str) -> Plan:
    """Parse plan text into a validated DAG, or raise :class:`PlanError` naming every defect."""
    nodes: dict[str, str] = {}
    raw_edges: list[tuple[int, str, str]] = []
    problems: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if edge := _EDGE_LINE.match(line):
            raw_edges.append((number, edge.group(1), edge.group(2)))
        elif node := _NODE_LINE.match(line):
            slug, label = node.group(1), node.group(2).strip()
            if slug in nodes:
                problems.append(f"line {number}: node '{slug}' is defined twice")
            else:
                nodes[slug] = label
        else:
            problems.append(f"line {number}: expected 'slug: label' or 'slug -> slug', got {line!r}")

    edges: list[tuple[str, str]] = []
    for number, before, after in raw_edges:
        missing = [slug for slug in dict.fromkeys((before, after)) if slug not in nodes]
        if missing:
            problems.append(f"line {number}: edge uses undefined node(s) {', '.join(missing)}")
        elif before == after:
            problems.append(f"line {number}: '{before}' cannot be its own prerequisite")
        elif (before, after) not in edges:
            edges.append((before, after))

    if not nodes and not problems:
        problems.append("the plan has no nodes")
    if not problems:
        _, cyclic = topological_order(nodes, tuple(edges))
        if cyclic:
            problems.append(f"the plan has a cycle through: {', '.join(sorted(cyclic))}")
    if problems:
        raise PlanError(problems)
    return Plan(nodes=nodes, edges=tuple(edges))


def plan_position(plan: Plan, tagged_nodes: list[str]) -> dict[str, list[str] | str | None]:
    """Where the lesson stands, derived from the nodes the recorded questions were tagged with.

    Nothing is ever marked done: the latest tagged node is the current one, earlier tagged nodes
    were visited, the rest are upcoming. A tag whose node a later rewrite removed is ignored.
    """
    seen = [slug for slug in tagged_nodes if slug in plan.nodes]
    current = seen[-1] if seen else None
    visited = [slug for slug in dict.fromkeys(seen) if slug != current]
    order, _ = topological_order(plan.nodes, plan.edges)
    upcoming = [slug for slug in order if slug != current and slug not in visited]
    return {"current": current, "visited": visited, "upcoming": upcoming}


_MARKS = {"current": "▶", "visited": "✓", "upcoming": "·"}


def render_outline(plan: Plan, tagged_nodes: list[str]) -> str:
    """The plan as plain lines in teaching order: readable in a terminal and in a chat bubble."""
    position = plan_position(plan, tagged_nodes)
    state = {slug: "visited" for slug in position["visited"] or []}
    if position["current"]:
        state[str(position["current"])] = "current"
    needs: dict[str, list[str]] = {slug: [] for slug in plan.nodes}
    for before, after in plan.edges:
        needs[after].append(before)
    order, _ = topological_order(plan.nodes, plan.edges)
    lines = []
    for slug in order:
        after = f"  (needs: {', '.join(needs[slug])})" if needs[slug] else ""
        lines.append(f"{_MARKS[state.get(slug, 'upcoming')]} {slug}: {plan.nodes[slug]}{after}")
    return "\n".join(lines)


def render_mermaid(plan: Plan) -> str:
    """The plan as a Mermaid flowchart, for surfaces that draw one."""
    lines = ["graph TD"]
    for slug, label in plan.nodes.items():
        lines.append(f'    {slug}["{label.replace(chr(34), "#quot;")}"]')
    lines.extend(f"    {before} --> {after}" for before, after in plan.edges)
    return "\n".join(lines)
