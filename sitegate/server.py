"""SiteGate MCP tools over stdio."""
from __future__ import annotations

from anyio.to_thread import run_sync
from mcp.server.mcpserver import MCPServer

from . import engine, impact
from .ledger import Ledger
from .schemas import Gate

server = MCPServer("sitegate")


@server.tool()
async def inspect_equipment(photo_paths: list[str], gate: Gate = "pre_installation",
                            asset_hint: str | None = None) -> dict:
    """Inspect equipment-only photos in configured local photo folders. Returns an advisory decision with check citations and evidence requests. Never include people, reflections of people, or confidential site data."""
    decision = await run_sync(engine.inspect, photo_paths, gate, asset_hint)
    return decision.model_dump(mode="json")


@server.tool()
async def get_next_evidence(decision_id: str) -> list[dict]:
    """Return the next photos or documents requested by a saved decision, most urgent first."""
    record = await run_sync(Ledger().get, decision_id)
    return [request.model_dump(mode="json") for request in record.next_evidence]


@server.tool()
async def add_evidence(decision_id: str, photo_paths: list[str]) -> dict:
    """Reinspect using existing and new equipment-only photos without modifying the original decision."""
    record = await run_sync(engine.add_evidence, decision_id, photo_paths)
    return record.model_dump(mode="json")


@server.tool()
async def assess_impact(asset_id: str, delay_days: float | None = None) -> dict:
    """List blocked activities and assess finish slip only if you supply a delay in days."""
    result = await run_sync(impact.assess_impact, asset_id, delay_days)
    return result.model_dump(mode="json")


@server.tool()
async def revalidate_decisions() -> list[dict]:
    """Compare decision revisions to project files and list STALE decisions and changed files."""
    return await run_sync(Ledger().revalidate)


@server.tool()
async def get_decision_record(decision_id: str) -> dict:
    """Fetch a saved decision, including its original evidence and revision fingerprints."""
    record = await run_sync(Ledger().get, decision_id)
    return record.model_dump(mode="json")


def main():
    server.run("stdio")


if __name__ == "__main__":
    main()
