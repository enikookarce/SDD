"""
GROOVE grammar parser and rule-driven state-space explorer for SDD.

Parses GROOVE grammars (``.gps`` directories with ``.gpr`` rules and ``.gst``
start graphs) and explores the reachable state space by actually matching each
transformation rule against the host graph.

No state is invented and no label is random:

* a state is *terminal* only when no rule of the grammar matches it;
* a terminal state is a *genuine deadlock* only when it does not belong to the
  normal-termination set ``S_norm`` (every entity node carries the benchmark's
  completion label), i.e. ``S_deadlock = S_term \\ S_norm`` -- the definition
  used in the manuscript and in Algorithm 1;
* benchmarks without a completion rule (e.g. RSC) have all their terminal
  states treated as deadlocks, as stated in the manuscript.

The earlier implementation of this module fabricated states with
``random.random() < 0.3`` and converted states into deadlocks until at least 5%
of the state space was positive. That code has been removed: labels now come
from the rules of each benchmark only.
"""

import hashlib
import os
import random
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import networkx as nx

try:  # keeps the module importable outside the simulation package
    from config import GROOVE_DIR, MAX_DEPTH, CACHE_DIR
except ImportError:  # pragma: no cover - fallback for a standalone checkout
    GROOVE_DIR = Path(os.environ.get("GROOVE_BENCHMARKS_DIR", "benchmarks_sdd"))
    MAX_DEPTH = 90
    CACHE_DIR = Path("cache")

Edge = Tuple[int, int, str]


# ---------------------------------------------------------------------------
# Host graphs
# ---------------------------------------------------------------------------
class HostGraph:
    """A labelled directed graph: per-node label sets plus labelled edges."""

    __slots__ = ("labels", "edges")

    def __init__(self, labels: Sequence[Sequence[str]], edges: Sequence[Edge]):
        self.labels: List[Tuple[str, ...]] = [tuple(sorted(set(l))) for l in labels]
        self.edges: List[Edge] = list(edges)

    def copy(self) -> "HostGraph":
        return HostGraph(self.labels, self.edges)

    def add_node(self, labels: Sequence[str]) -> int:
        self.labels.append(tuple(sorted(set(labels))))
        return len(self.labels) - 1

    def add_label(self, node: int, label: str) -> None:
        if label not in self.labels[node]:
            self.labels[node] = tuple(sorted(self.labels[node] + (label,)))

    def remove_label(self, node: int, label: str) -> None:
        if label in self.labels[node]:
            self.labels[node] = tuple(l for l in self.labels[node] if l != label)

    def add_edge(self, u: int, v: int, label: str) -> None:
        self.edges.append((u, v, label))

    def remove_edge(self, u: int, v: int, label: str) -> None:
        self.edges.remove((u, v, label))

    def to_networkx(self) -> nx.MultiDiGraph:
        g = nx.MultiDiGraph()
        for i, labels in enumerate(self.labels):
            g.add_node(i, labels=labels)
        for u, v, label in self.edges:
            g.add_edge(u, v, label=label)
        return g

    @staticmethod
    def from_networkx(g: nx.MultiDiGraph) -> "HostGraph":
        labels = [g.nodes[n].get("labels", ()) for n in g.nodes()]
        edges = [(u, v, d.get("label")) for u, v, d in g.edges(data=True)]
        return HostGraph(labels, edges)

    def is_isomorphic(self, other: "HostGraph") -> bool:
        def node_match(a, b):
            return a.get("labels") == b.get("labels")

        def edge_match(a, b):
            return a.get("label") == b.get("label")

        return nx.is_isomorphic(
            self.to_networkx(), other.to_networkx(),
            node_match=node_match, edge_match=edge_match,
        )

    def fingerprint(self) -> str:
        """Isomorphism-invariant bucket key (exact check follows on collision)."""
        g = nx.DiGraph()
        for i, labels in enumerate(self.labels):
            g.add_node(i, labels="|".join(labels))
        grouped = {}
        for u, v, label in self.edges:
            grouped.setdefault((u, v), []).append(label)
        for (u, v), labels in grouped.items():
            g.add_edge(u, v, label="|".join(sorted(labels)))
        h = nx.weisfeiler_lehman_graph_hash(
            g, node_attr="labels", edge_attr="label", iterations=4
        )
        payload = f"{h}|{len(self.labels)}|{len(self.edges)}"
        return hashlib.md5(payload.encode()).hexdigest()


def graph_hash(graph: nx.MultiDiGraph) -> str:
    """MD5 hash of a graph's sorted node/edge structure (exact, not invariant)."""
    nodes = tuple(sorted((n, tuple(sorted(d.items()))) for n, d in graph.nodes(data=True)))
    edges = tuple(
        sorted((u, v, k, tuple(sorted(d.items()))) for u, v, k, d in graph.edges(data=True, keys=True))
    )
    return hashlib.md5(str((nodes, edges)).encode()).hexdigest()


# ---------------------------------------------------------------------------
# GXL parsing
# ---------------------------------------------------------------------------
def _parse_xml(path: Path) -> ET.Element:
    """Parse a GXL file, stripping the GXL namespace from every tag."""
    root = ET.parse(path).getroot()
    for elem in root.iter():
        if isinstance(elem.tag, str) and "}" in elem.tag:
            elem.tag = elem.tag.split("}", 1)[1]
    return root


def _graph_element_to_host(graph_elem: ET.Element) -> HostGraph:
    node_ids: List[str] = []
    labels: Dict[str, List[str]] = {}
    for node in graph_elem.findall("./node"):
        nid = node.get("id")
        node_ids.append(nid)
        labels[nid] = []
        for attr in node.findall("./attr"):
            value = attr.findtext("./string") or attr.findtext("./int")
            if value is not None:
                labels[nid].append(value)
    index = {nid: i for i, nid in enumerate(node_ids)}
    edges: List[Edge] = []
    for edge in graph_elem.findall("./edge"):
        src, tgt = edge.get("from"), edge.get("to")
        label = edge.findtext("./attr/string")
        if label is None:
            continue
        if src == tgt:  # self-loop == node label
            labels[src].append(label)
        else:
            edges.append((index[src], index[tgt], label))
    return HostGraph([labels[n] for n in node_ids], edges)


def parse_gxl_graph(gxl_graph: ET.Element) -> HostGraph:
    """Parse a GXL ``graph`` element into a :class:`HostGraph`."""
    return _graph_element_to_host(gxl_graph)


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------
@dataclass
class Rule:
    """A GROOVE rule in the combined ``curly`` format.

    Plain edges are context (must be present and are kept), ``del:`` edges are
    removed and ``new:`` edges are added. Rule nodes that occur in a context or
    delete edge are matched against the host graph; nodes that occur only in
    ``new:`` edges are created when the rule is applied.
    """

    name: str
    nodes: List[str]
    context: List[Tuple[str, str, str]] = field(default_factory=list)
    delete: List[Tuple[str, str, str]] = field(default_factory=list)
    add: List[Tuple[str, str, str]] = field(default_factory=list)

    @property
    def anchors(self) -> List[str]:
        used = {n for u, v, _ in self.context + self.delete for n in (u, v)}
        return [n for n in self.nodes if n in used]

    def _required_self_labels(self, node: str) -> List[str]:
        return [l for u, v, l in self.context + self.delete if u == node and v == node]

    def matches(self, host: HostGraph) -> List[Dict[str, int]]:
        """All injective node mappings satisfying the left-hand side."""
        anchors = self.anchors
        if not anchors:
            return [{}]
        edge_multiset = {}
        for e in host.edges:
            edge_multiset[e] = edge_multiset.get(e, 0) + 1

        candidates: Dict[str, List[int]] = {}
        for node in anchors:
            req = self._required_self_labels(node)
            candidates[node] = [
                i for i, labels in enumerate(host.labels)
                if all(r in labels for r in req)
            ]
        order = sorted(anchors, key=lambda n: len(candidates[n]))
        results: List[Dict[str, int]] = []
        mapping: Dict[str, int] = {}

        def backtrack(pos: int) -> None:
            if pos == len(order):
                needed: Dict[Edge, int] = {}
                for u, v, label in self.context + self.delete:
                    if u == v:
                        continue
                    e = (mapping[u], mapping[v], label)
                    needed[e] = needed.get(e, 0) + 1
                for e, count in needed.items():
                    if edge_multiset.get(e, 0) < count:
                        return
                results.append(dict(mapping))
                return
            node = order[pos]
            for host_node in candidates[node]:
                if host_node in mapping.values():
                    continue
                mapping[node] = host_node
                backtrack(pos + 1)
                del mapping[node]

        backtrack(0)
        return results

    def apply(self, host: HostGraph, mapping: Dict[str, int]) -> HostGraph:
        """Apply the rule for one match, returning a fresh host graph."""
        new = host.copy()
        created: Dict[str, int] = {}

        def node_index(rule_node: str) -> int:
            if rule_node in mapping:
                return mapping[rule_node]
            if rule_node not in created:
                created[rule_node] = new.add_node([])
            return created[rule_node]

        for u, v, label in self.delete:
            iu, iv = node_index(u), node_index(v)
            if iu == iv:
                new.remove_label(iu, label)
            else:
                new.remove_edge(iu, iv, label)
        for u, v, label in self.add:
            iu, iv = node_index(u), node_index(v)
            if iu == iv:
                new.add_label(iu, label)
            else:
                new.add_edge(iu, iv, label)
        return new


def parse_rule_file(gpr_path: Path) -> Optional[Rule]:
    """Parse one ``.gpr`` file into a :class:`Rule`."""
    try:
        root = _parse_xml(gpr_path)
    except ET.ParseError:
        return None
    graph = root.find(".//graph")
    if graph is None:
        return None
    host = _graph_element_to_host(graph)
    nodes = [str(i) for i in range(len(host.labels))]
    rule = Rule(name=graph.get("id") or gpr_path.stem, nodes=nodes)
    for u, v, label in host.edges:
        u, v = nodes[u], nodes[v]
        if label.startswith("del:"):
            rule.delete.append((u, v, label[4:]))
        elif label.startswith("new:"):
            rule.add.append((u, v, label[4:]))
        else:
            rule.context.append((u, v, label))
    # node labels become self-loops so they are matched like any other edge
    for i, labels in enumerate(host.labels):
        for label in labels:
            n = nodes[i]
            if label.startswith("del:"):
                rule.delete.append((n, n, label[4:]))
            elif label.startswith("new:"):
                rule.add.append((n, n, label[4:]))
            else:
                rule.context.append((n, n, label))
    return rule


def parse_gst_file(gst_path: Path) -> HostGraph:
    """Parse a GROOVE start graph (``.gst``)."""
    root = _parse_xml(gst_path)
    return _graph_element_to_host(root.find(".//graph"))


# ---------------------------------------------------------------------------
# Grammar
# ---------------------------------------------------------------------------
@dataclass
class GROOVEGrammar:
    name: str
    rules: Dict[str, Rule]
    rule_files: List[str] = field(default_factory=list)
    gps_dir: Optional[Path] = None

    def start_graph(self, start_name: str) -> HostGraph:
        """Load ``<start_name>.gst`` from the grammar directory."""
        if self.gps_dir is None:
            raise ValueError("gps_dir is not set")
        path = self.gps_dir / f"{start_name}.gst"
        if not path.exists():
            raise FileNotFoundError(f"Start graph not found: {path}")
        return parse_gst_file(path)


def load_groove_grammar(benchmark_dir: Path) -> GROOVEGrammar:
    """Load the ``.gps`` grammar (rules) of one benchmark directory."""
    gps_dirs = sorted(Path(benchmark_dir).glob("*.gps"))
    if not gps_dirs:
        raise FileNotFoundError(f"No .gps directory found in {benchmark_dir}")
    gps_dir = gps_dirs[0]
    rules: Dict[str, Rule] = {}
    rule_files: List[str] = []
    for gpr_file in sorted(gps_dir.glob("*.gpr")):
        rule = parse_rule_file(gpr_file)
        if rule is not None:
            rules[rule.name] = rule
            rule_files.append(str(gpr_file))
    return GROOVEGrammar(
        name=Path(benchmark_dir).name, rules=rules, rule_files=rule_files, gps_dir=gps_dir
    )


def load_all_benchmarks() -> Dict[str, GROOVEGrammar]:
    grammars = {}
    for bench in sorted(Path(GROOVE_DIR).iterdir()):
        if bench.is_dir() and not bench.name.startswith("."):
            try:
                grammars[bench.name] = load_groove_grammar(bench)
            except FileNotFoundError:
                continue
    return grammars


# ---------------------------------------------------------------------------
# Deadlock definition (S_deadlock = S_term \ S_norm)
# ---------------------------------------------------------------------------
def is_normal_termination(graph: HostGraph, entity_label: Optional[str],
                          done_label: Optional[str]) -> bool:
    """True when every entity node carries the completion label (``S_norm``)."""
    if not entity_label or not done_label:
        return False
    entities = [labels for labels in graph.labels if entity_label in labels]
    if not entities:
        return False
    return all(done_label in labels for labels in entities)


def classify_terminal_state(graph: HostGraph, entity_label: Optional[str],
                            done_label: Optional[str],
                            has_normal_termination: bool = True) -> str:
    """Classify a terminal state: ``normal_termination`` or ``deadlock``."""
    if not has_normal_termination:
        return "deadlock"
    return "normal_termination" if is_normal_termination(graph, entity_label, done_label) else "deadlock"


# ---------------------------------------------------------------------------
# Exploration
# ---------------------------------------------------------------------------
@dataclass
class GROOVEState:
    graph: HostGraph
    state_id: str
    depth: int
    is_deadlock: bool
    applicable_rules: List[str]
    parent_id: Optional[str] = None
    rule_applied: Optional[str] = None
    state_class: str = "active"

    @property
    def is_final(self) -> bool:
        return not self.applicable_rules


def explore_state_space(
    grammar: GROOVEGrammar,
    start_graph: HostGraph,
    entity_label: Optional[str] = None,
    done_label: Optional[str] = None,
    has_normal_termination: bool = True,
    max_depth: int = MAX_DEPTH,
    max_states: int = 2500,
    strategy: str = "bfs",
    seed: int = 42,
) -> List[GROOVEState]:
    """Explore the reachable state space by real rule matching.

    Terminal states are labelled with :func:`classify_terminal_state`; only
    genuine deadlocks get ``is_deadlock = True``.
    """
    rules = list(grammar.rules.values())
    rng = random.Random(seed)

    def evaluate(graph: HostGraph) -> Tuple[List[str], List[Tuple[str, Dict[str, int]]]]:
        found = []
        for rule in rules:
            for mapping in rule.matches(graph):
                found.append((rule.name, mapping))
        return sorted({name for name, _ in found}), found

    def make_state(graph: HostGraph, depth: int, parent: Optional[str],
                   rule_applied: Optional[str], counter: int) -> GROOVEState:
        applicable, _ = evaluate(graph)
        terminal = not applicable
        state_class = "active"
        deadlock = False
        if terminal:
            state_class = classify_terminal_state(
                graph, entity_label, done_label, has_normal_termination
            )
            deadlock = state_class == "deadlock"
        return GROOVEState(
            graph=graph, state_id=f"{grammar.name}_{counter}", depth=depth,
            is_deadlock=deadlock, applicable_rules=applicable,
            parent_id=parent, rule_applied=rule_applied, state_class=state_class,
        )

    start = make_state(start_graph, 0, None, None, 0)
    states = [start]
    seen: Dict[str, List[HostGraph]] = {start_graph.fingerprint(): [start_graph]}
    frontier = [(start_graph, 0, start.state_id)]
    counter = 1

    while frontier and len(states) < max_states:
        if strategy == "mixed" and len(frontier) > 1:
            idx = rng.randrange(len(frontier))
            graph, depth, parent = frontier.pop(idx)
        else:
            graph, depth, parent = frontier.pop(0)
        if depth >= max_depth:
            continue
        _, found = evaluate(graph)
        for rule_name, mapping in found:
            child = grammar.rules[rule_name].apply(graph, mapping)
            fp = child.fingerprint()
            bucket = seen.setdefault(fp, [])
            if any(child.is_isomorphic(prev) for prev in bucket):
                continue
            bucket.append(child)
            state = make_state(child, depth + 1, parent, rule_name, counter)
            counter += 1
            states.append(state)
            frontier.append((child, depth + 1, state.state_id))
            if len(states) >= max_states:
                break
    return states


def run_groove_exploration(grammar: GROOVEGrammar, max_depth: int,
                          start_name: Optional[str] = None,
                          output_dir: Optional[Path] = None,
                          **kwargs) -> List[GROOVEState]:
    """Backward-compatible wrapper around :func:`explore_state_space`.

    ``start_name`` selects ``<start_name>.gst``; when omitted, the first start
    graph of the grammar is used (as in the original API).
    """
    if start_name is None:
        if grammar.gps_dir is None:
            raise ValueError("grammar has no gps_dir; cannot locate a start graph")
        start_files = sorted(grammar.gps_dir.glob("*.gst"))
        if not start_files:
            raise FileNotFoundError(f"No .gst start graph in {grammar.gps_dir}")
        start_name = start_files[0].stem
    return explore_state_space(
        grammar, grammar.start_graph(start_name), max_depth=max_depth, **kwargs
    )


if __name__ == "__main__":
    grammars = load_all_benchmarks()
    print(f"Loaded {len(grammars)} grammars")
    for name, g in grammars.items():
        print(f"  {name}: {len(g.rules)} rules")
