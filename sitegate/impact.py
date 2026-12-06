"""Critical path analysis with an explicit, optional hold-delay scenario."""
from __future__ import annotations

from math import isfinite

import networkx as nx

from .project import Project, load
from .schemas import ImpactActivity, ImpactReport


def _network(project: Project) -> tuple[nx.DiGraph, dict[str, float]]:
    graph = nx.DiGraph()
    graph.add_nodes_from(project.schedule)
    durations = {}
    for key, row in project.schedule.items():
        try:
            days = float(row.get("duration_d", ""))
        except ValueError as error:
            raise ValueError(f"schedule.csv activity_id={key}: invalid duration") from error
        if not isfinite(days) or days < 0:
            raise ValueError(f"schedule.csv activity_id={key}: duration must be finite and non-negative")
        durations[key] = days
        for predecessor in filter(None, (item.strip() for item in row.get("predecessors", "").split(";"))):
            if predecessor not in project.schedule:
                raise ValueError(f"schedule.csv activity_id={key}: missing predecessor {predecessor}")
            graph.add_edge(predecessor, key)
    if not nx.is_directed_acyclic_graph(graph):
        raise ValueError("schedule.csv contains a dependency cycle")
    return graph, durations


def _forward(graph, order, durations, release):
    start, finish = {}, {}
    for activity in order:
        start[activity] = max(release.get(activity, 0.0), max((finish[p] for p in graph.predecessors(activity)), default=0.0))
        finish[activity] = start[activity] + durations[activity]
    return start, finish, max(finish.values(), default=0.0)


def assess_impact(asset_id: str, delay_days: float | None = None, *, project: Project | None = None) -> ImpactReport:
    if delay_days is not None and (not isfinite(delay_days) or delay_days < 0):
        raise ValueError("delay_days must be finite and non-negative")
    project = project if project is not None else load()
    graph, durations = _network(project)
    direct = {key for key, row in project.schedule.items() if row.get("asset_id") == asset_id}
    if not direct:
        return ImpactReport(status="not_assessed", assumption="No activities are linked to the asset.",
                            note=f"No schedule.csv row links asset_id={asset_id}.")
    blocked = direct.union(*(nx.descendants(graph, activity) for activity in direct))
    order = list(nx.topological_sort(graph))
    starts, finishes, finish = _forward(graph, order, durations, {})
    latest = {}
    for activity in reversed(order):
        latest[activity] = min((latest[item] for item in graph.successors(activity)), default=finish) - durations[activity]
    floats = {item: max(0.0, latest[item] - starts[item]) for item in blocked}
    if delay_days is None:
        delayed = {}
        project_slip = None
        assumption = "No delay supplied. Blocked activities shown; slip not assessed."
    else:
        _, delayed, delayed_finish = _forward(graph, order, durations,
                                               {item: starts[item] + delay_days for item in direct})
        project_slip = max(0.0, delayed_finish - finish)
        assumption = (f"Asset-linked activities cannot start until {delay_days:g} day(s) after their baseline start; "
                      "durations and finish-to-start dependencies stay fixed. No resource or calendar constraints.")
    activities = []
    for item in order:
        if item in blocked:
            slip = max(0.0, delayed[item] - finishes[item]) if project_slip is not None else None
            activities.append(ImpactActivity(activity_id=item, name=project.schedule[item]["name"],
                                             status="delayed_under_assumption" if slip else "blocked_now",
                                             slip_days=slip, total_float_days=floats[item],
                                             source=project.cite("schedule.csv", f"activity_id={item}; asset_id={asset_id}")))
    return ImpactReport(status="assessed" if delay_days is not None else "not_assessed", assumption=assumption,
                        blocked=activities, project_finish_slip_days=project_slip,
                        critical=any(value < 1e-9 for value in floats.values()))
