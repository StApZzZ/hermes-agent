"""The learner's knowledge graph: what has been taught, as propositions and the reasoning between them.

A proposition is one true, self-contained statement about the subject (never about the learner).
A chain says a set of premises JOINTLY entails a conclusion; two independent arguments for the same
conclusion are two chains. The graph is a map of what was taught, not a mastery record: a
proposition being present does not mean it is understood, and reviews (``tutor_review``) are where
recall is measured.

Both ledgers are append-only JSONL, merged on read, so two conversations teaching at once cannot
lose each other's lines: the first line for an id fixes its name and statement, a later differing
wording becomes an alias, provenance is unioned.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class GraphError(ValueError):
    pass


@dataclass
class Proposition:
    id: str
    name: str
    statement: str
    created_at: str
    aliases: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    """Session ids (or import source labels) that taught it, first one first."""

    def to_json(self) -> dict:
        return {"id": self.id, "name": self.name, "statement": self.statement, "aliases": self.aliases,
                "created_at": self.created_at, "sources": self.sources}


@dataclass
class Chain:
    id: str
    premises: list[str]
    conclusion: str
    created_at: str
    sources: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {"id": self.id, "premises": self.premises, "conclusion": self.conclusion,
                "created_at": self.created_at, "sources": self.sources}


@dataclass
class Graph:
    nodes: dict[str, Proposition] = field(default_factory=dict)
    chains: dict[str, Chain] = field(default_factory=dict)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def proposition_id(statement: str) -> str:
    """Content-derived, so the same statement taught twice (or in two conversations at once) lands
    on one proposition instead of two."""
    return "p_" + hashlib.sha256(_normalize(statement).encode("utf-8")).hexdigest()[:12]


def chain_id(premises: list[str], conclusion: str) -> str:
    """A chain IS its premise set and conclusion; the order premises were listed in is not identity."""
    key = "\x1f".join([*sorted(set(premises)), "=>", conclusion])
    return "c_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _read_ledger(path: Path) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return []
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            # A torn last line from a crash mid-append: every complete line is still good.
            continue
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            rows.append(row)
    return rows


def _append(path: Path, row: dict) -> None:
    with open(path, "a", encoding="utf-8") as ledger:
        ledger.write(json.dumps(row, ensure_ascii=False) + "\n")


def _extend_unique(target: list[str], values) -> None:
    for value in values or []:
        if isinstance(value, str) and value and value not in target:
            target.append(value)


def load_graph(graph_dir: Path) -> Graph:
    graph = Graph()
    for row in _read_ledger(graph_dir / "nodes.jsonl"):
        node = graph.nodes.get(row["id"])
        name, statement = str(row.get("name", "")), str(row.get("statement", ""))
        if node is None:
            node = graph.nodes[row["id"]] = Proposition(
                id=row["id"], name=name, statement=statement, created_at=str(row.get("created_at", "")))
        else:
            _extend_unique(node.aliases, [text for text in (name, statement)
                                          if text and text not in (node.name, node.statement)])
        _extend_unique(node.aliases, row.get("aliases"))
        _extend_unique(node.sources, row.get("sources"))
    for row in _read_ledger(graph_dir / "chains.jsonl"):
        premises = [p for p in row.get("premises", []) if isinstance(p, str)]
        conclusion = row.get("conclusion")
        # A chain naming a proposition the node ledger does not hold is unusable, not fatal.
        if not premises or conclusion not in graph.nodes or any(p not in graph.nodes for p in premises):
            continue
        chain = graph.chains.setdefault(row["id"], Chain(
            id=row["id"], premises=premises, conclusion=conclusion, created_at=str(row.get("created_at", ""))))
        _extend_unique(chain.sources, row.get("sources"))
    return graph


def add_proposition(graph_dir: Path, *, name: str, statement: str, aliases: list[str] | None = None,
                    source: str = "") -> tuple[Proposition, bool]:
    """Record a proposition; returns it and whether it is new. Restating a known statement adds
    the new source (and any new name, as an alias) to the proposition already there."""
    name, statement = name.strip(), statement.strip()
    if not name or not statement:
        raise GraphError("a proposition needs both a name and a statement")
    node_id = proposition_id(statement)
    is_new = node_id not in load_graph(graph_dir).nodes
    _append(graph_dir / "nodes.jsonl", {
        "id": node_id, "name": name, "statement": statement, "aliases": aliases or [],
        "created_at": _now(), "sources": [source] if source else []})
    return load_graph(graph_dir).nodes[node_id], is_new


def add_chain(graph_dir: Path, *, premises: list[str], conclusion: str, source: str = "") -> tuple[Chain, bool]:
    """Record that ``premises`` jointly entail ``conclusion``; returns the chain and whether it is new."""
    graph = load_graph(graph_dir)
    premises = list(dict.fromkeys(premises))
    unknown = [node_id for node_id in [*premises, conclusion] if node_id not in graph.nodes]
    if unknown:
        raise GraphError(f"unknown proposition id(s): {', '.join(unknown)}")
    if not premises:
        raise GraphError("a chain needs at least one premise")
    if conclusion in premises:
        raise GraphError("a conclusion cannot be one of its own premises")
    new_id = chain_id(premises, conclusion)
    _append(graph_dir / "chains.jsonl", {
        "id": new_id, "premises": premises, "conclusion": conclusion,
        "created_at": _now(), "sources": [source] if source else []})
    return load_graph(graph_dir).chains[new_id], new_id not in graph.chains


def find_propositions(graph: Graph, query: str) -> list[Proposition]:
    """Case-insensitive substring match over name, statement and aliases."""
    needle = _normalize(query)
    return [node for node in graph.nodes.values()
            if any(needle in _normalize(text) for text in (node.name, node.statement, *node.aliases))]


def chains_touching(graph: Graph, node_id: str) -> list[Chain]:
    """Chains where the proposition is a premise or the conclusion (one step, no transitive walk)."""
    return [chain for chain in graph.chains.values() if chain.conclusion == node_id or node_id in chain.premises]


def render_mermaid(graph: Graph) -> str:
    """The graph as a Mermaid flowchart: each chain is a junction its premises feed into."""
    lines = ["graph TD"]
    for node in graph.nodes.values():
        lines.append(f'    {node.id}["{node.name.replace(chr(34), "#quot;")}"]')
    for chain in graph.chains.values():
        if len(chain.premises) == 1:
            lines.append(f"    {chain.premises[0]} --> {chain.conclusion}")
            continue
        lines.append(f"    {chain.id}(( ))")
        lines.extend(f"    {premise} --- {chain.id}" for premise in chain.premises)
        lines.append(f"    {chain.id} --> {chain.conclusion}")
    return "\n".join(lines)


def import_learnharness(graph_dir: Path, data_dir: Path) -> dict[str, int]:
    """Copy a LearnHarness desktop app's graph (``<data>/graph/{nodes,chains}.jsonl``) into this one.

    Only the documented on-disk records are read; ids are kept, so importing again adds nothing.
    """
    source_dir = data_dir / "graph"
    if not (source_dir / "nodes.jsonl").is_file():
        raise GraphError(f"no LearnHarness graph at {source_dir}")
    before = load_graph(graph_dir)
    seen_nodes, seen_chains = set(before.nodes), set(before.chains)
    added = {"propositions": 0, "chains": 0}
    for row in _read_ledger(source_dir / "nodes.jsonl"):
        if not _ID.match(row["id"]) or not row.get("statement"):
            continue
        if row["id"] not in seen_nodes:
            seen_nodes.add(row["id"])
            added["propositions"] += 1
            _append(graph_dir / "nodes.jsonl", {
                "id": row["id"], "name": str(row.get("name") or row["statement"])[:120],
                "statement": str(row["statement"]),
                "aliases": [a for a in row.get("aliases", []) if isinstance(a, str)],
                "created_at": str(row.get("createdAt") or _now()), "sources": ["learnharness"]})
    for row in _read_ledger(source_dir / "chains.jsonl"):
        premises = [p for p in row.get("premises", []) if isinstance(p, str)]
        conclusion = row.get("conclusion")
        if (not _ID.match(row["id"]) or row["id"] in seen_chains or not premises
                or conclusion not in seen_nodes or any(p not in seen_nodes for p in premises)):
            continue
        seen_chains.add(row["id"])
        added["chains"] += 1
        _append(graph_dir / "chains.jsonl", {
            "id": row["id"], "premises": premises, "conclusion": conclusion,
            "created_at": str(row.get("createdAt") or _now()), "sources": ["learnharness"]})
    return added
