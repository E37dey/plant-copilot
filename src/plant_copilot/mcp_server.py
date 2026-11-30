"""Read-only MCP server over the plant historian (stdio).

Connect from Claude Desktop or Claude Code, then ask in Hebrew:
"מתי קו B יצטרך ניקוי?", "יש חריגות השבוע?", "מה הנוהל כשהעכירות עולה?"
"""

from __future__ import annotations

import json
from typing import Literal, Optional

from mcp.server.fastmcp import FastMCP

from . import tools

INSTRUCTIONS = (
    "Read-only access to a SIMULATED seawater desalination plant (two RO trains A and B). Sea temperature and "
    "waves are real Open-Meteo data; everything inside the plant is simulated. Numbers come only from the tools: "
    "never compute or invent a value. Cite O&M sections by id (OM-x.y). Work orders are proposals that a human "
    "approves in the dashboard. Answer in the user's language."
)

mcp = FastMCP("plant-copilot", instructions=INSTRUCTIONS)
RO = {"readOnlyHint": True}


def _j(name: str, **args) -> str:
    args = {k: v for k, v in args.items() if v is not None}
    return json.dumps(tools.call(name, args, caller="mcp"), ensure_ascii=False)


@mcp.tool(annotations={**RO, "title": "Plant status"}, description=tools.BY_NAME["plant_status"].description)
def plant_status(train: Optional[Literal["A", "B"]] = None) -> str:
    return _j("plant_status", train=train)


@mcp.tool(annotations={**RO, "title": "KPI trend"}, description=tools.BY_NAME["kpi_trend"].description)
def kpi_trend(metric: str, train: Literal["A", "B"] = "A", days: int = 14,
              bucket: Literal["day", "hour"] = "day") -> str:
    return _j("kpi_trend", metric=metric, train=train, days=days, bucket=bucket)


@mcp.tool(annotations={**RO, "title": "Fouling forecast"}, description=tools.BY_NAME["fouling_forecast"].description)
def fouling_forecast(train: Literal["A", "B"]) -> str:
    return _j("fouling_forecast", train=train)


@mcp.tool(annotations={**RO, "title": "Anomalies"}, description=tools.BY_NAME["anomalies"].description)
def anomalies(days: int = 30) -> str:
    return _j("anomalies", days=days)


@mcp.tool(annotations={**RO, "title": "Events"}, description=tools.BY_NAME["plant_events"].description)
def plant_events(train: Optional[Literal["A", "B"]] = None, days: int = 90,
                 kind: Optional[Literal["CIP", "ALARM"]] = None) -> str:
    return _j("plant_events", train=train, days=days, kind=kind)


@mcp.tool(annotations={**RO, "title": "Production summary"}, description=tools.BY_NAME["production_summary"].description)
def production_summary(days: int = 7) -> str:
    return _j("production_summary", days=days)


@mcp.tool(annotations={**RO, "title": "Concession status"}, description=tools.BY_NAME["concession_status"].description)
def concession_status(days: int = 7) -> str:
    return _j("concession_status", days=days)


@mcp.tool(annotations={**RO, "title": "Discharge permit check"}, description=tools.BY_NAME["permit_check"].description)
def permit_check(days: int = 30) -> str:
    return _j("permit_check", days=days)


@mcp.tool(annotations={**RO, "title": "Search O&M manual"}, description=tools.BY_NAME["search_procedures"].description)
def search_procedures(query: str) -> str:
    return _j("search_procedures", query=query)


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "title": "Propose work order"},
          description=tools.BY_NAME["propose_work_order"].description)
def propose_work_order(train: Literal["A", "B", "*"], kind: Literal["cip", "pump_inspection", "sensor_calibration",
                                                                     "pretreatment_check", "other"],
                       title: str, details: str, priority: Literal["low", "medium", "high"] = "medium") -> str:
    return _j("propose_work_order", train=train, kind=kind, title=title, details=details, priority=priority)


@mcp.tool(annotations={**RO, "title": "OPC UA live tags"}, description=tools.BY_NAME["opcua_snapshot"].description)
def opcua_snapshot() -> str:
    return _j("opcua_snapshot")


@mcp.tool(annotations={**RO, "title": "Procurement and contract documents"}, description=tools.BY_NAME["list_documents"].description)
def list_documents() -> str:
    return _j("list_documents")


@mcp.tool(annotations={**RO, "title": "Compare supplier quotes"}, description=tools.BY_NAME["compare_quotes"].description)
def compare_quotes(rfq_id: str) -> str:
    return _j("compare_quotes", rfq_id=rfq_id)


@mcp.tool(annotations={**RO, "title": "Review contract"}, description=tools.BY_NAME["review_contract"].description)
def review_contract(contract_id: str) -> str:
    return _j("review_contract", contract_id=contract_id)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
