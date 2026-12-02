"""One tool registry, shared by the MCP server and the web assistant.

Each tool has a JSON schema, a classification level, and a function. Calls go
through `call()`, which opens the historian read-only, masks fields above the
allowed level, and writes the audit log. The only tool that writes anything is
`propose_work_order`, and it only creates a PENDING proposal for a human.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from . import analytics, config, governance, guard, procedures, procurement, workorders
from .historian import meta, open_ro

TRAIN = {"type": "string", "enum": ["A", "B"], "description": "RO train: A or B"}


@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    level: str
    fn: Callable[..., Any]
    read_only: bool = True


def _status(con, train: str | None = None):
    out = analytics.plant_status(con, train)
    out["clock"] = meta(con).get("clock")
    return out


def _search_documents(con, query: str, tag: str | None = None):
    from . import docs_rag  # imported on first use: PyMuPDF is not needed to start the MCP server

    return docs_rag.tool_search(query, tag)


TOOLS: list[Tool] = [
    Tool("plant_status",
         "Current state of the plant: per train status (RUN/CIP), recovery, salt rejection, specific energy (kWh/m3), "
         "feed pressure, pressure drop, and normalized change since the last clean. Start here.",
         {"type": "object", "properties": {"train": TRAIN}, "additionalProperties": False}, "internal", _status),
    Tool("kpi_trend",
         "Daily (or hourly) series of one metric for one train over N days. Metrics: sec_kwh_m3, feed_pressure_bar, "
         "dp_bar, perm_cond, salt_rejection_pct, recovery_pct, feed_temp_c, turbidity_ntu, power_kw, production_m3, npf_pct.",
         {"type": "object", "properties": {"metric": {"type": "string"}, "train": TRAIN,
                                           "days": {"type": "integer", "minimum": 1, "maximum": 90},
                                           "bucket": {"type": "string", "enum": ["day", "hour"]}},
          "required": ["metric"], "additionalProperties": False}, "internal",
         lambda con, metric, train="A", days=14, bucket="day": analytics.trend(con, metric, train, days, bucket)),
    Tool("fouling_forecast",
         "Predicts when a train will need a membrane clean (CIP): normalized flow and pressure-drop trends since the "
         "last clean, extrapolated to the CIP limits (-10% flow, +15% pressure drop). Returns date, window, confidence.",
         {"type": "object", "properties": {"train": TRAIN}, "required": ["train"], "additionalProperties": False},
         "internal", lambda con, train: analytics.fouling_forecast(con, train)),
    Tool("anomalies",
         "Rule-based anomaly checks over the last N days: pump efficiency loss, sensor drift between redundant "
         "sensors, intake turbidity events. Each finding has evidence and a suggested action for a human.",
         {"type": "object", "properties": {"days": {"type": "integer", "minimum": 3, "maximum": 90}},
          "additionalProperties": False}, "internal", lambda con, days=30: analytics.anomalies(con, days)),
    Tool("plant_events",
         "Logged events (CIP starts, alarms) with notes. Operator names are masked unless the server allows confidential data.",
         {"type": "object", "properties": {"train": TRAIN, "days": {"type": "integer", "minimum": 1, "maximum": 90},
                                           "kind": {"type": "string", "enum": ["CIP", "ALARM"]}},
          "additionalProperties": False}, "internal",
         lambda con, train=None, days=90, kind=None: analytics.events(con, train, days, kind)),
    Tool("concession_status",
         "Water delivered against the committed daily volume of the concession (BOO/BOT, example figures), and whether "
         "the next CIP windows of the two trains overlap (cleaning both at once drops production below the commitment).",
         {"type": "object", "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 30}},
          "additionalProperties": False}, "internal", lambda con, days=7: analytics.concession_status(con, days)),
    Tool("permit_check",
         "Brine discharge against the (example) environmental discharge permit: brine conductivity and flow per train, "
         "percent of the limit, hours over it, trend and days until the limit. An early warning only.",
         {"type": "object", "properties": {"days": {"type": "integer", "minimum": 7, "maximum": 90}},
          "additionalProperties": False}, "internal", lambda con, days=30: analytics.permit_check(con, days)),
    Tool("production_summary",
         "Production, energy, specific energy and availability for the whole plant over the last N days.",
         {"type": "object", "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 90}},
          "additionalProperties": False}, "internal", lambda con, days=7: analytics.production_summary(con, days)),
    Tool("search_procedures",
         "Search the plant O&M manual (written in Hebrew; Hebrew keywords work best, common English technical terms are "
         "mapped). Returns sections with ids (e.g. OM-3.1) to cite, or found=false: then say "
         "the manual does not cover it. Use for any question about rules, limits, or what to do.",
         {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"],
          "additionalProperties": False}, "public", lambda con, query: procedures.search(query)),
    Tool("propose_work_order",
         "Propose a maintenance work order (for example a CIP, a pump inspection, a sensor calibration). It is only a "
         "PROPOSAL: it waits for an engineer to approve it in the dashboard. Never claim it was done.",
         {"type": "object", "properties": {
             "train": {"type": "string", "enum": ["A", "B", "*"]},
             "kind": {"type": "string", "enum": ["cip", "pump_inspection", "sensor_calibration", "pretreatment_check", "other"]},
             "title": {"type": "string"}, "details": {"type": "string"},
             "priority": {"type": "string", "enum": ["low", "medium", "high"]}},
          "required": ["train", "kind", "title", "details"], "additionalProperties": False}, "internal",
         lambda con, train, kind, title, details, priority="medium", _actor=None, _source="ai": workorders.propose(
             train, kind, title, details, priority, source=_source, proposed_by=_actor),
         read_only=False),
    Tool("opcua_snapshot",
         "Read the live tags of both trains over OPC UA (the industrial protocol of the plant gateway), as a read-only "
         "client: pressures, flows, conductivity, power, status, with their OPC UA node ids.",
         {"type": "object", "properties": {}, "additionalProperties": False}, "internal",
         lambda con: __import__("plant_copilot.opcua_link", fromlist=["read_snapshot"]).read_snapshot()),
    Tool("list_documents",
         "List procurement RFQs and contracts that can be checked (ids and titles).",
         {"type": "object", "properties": {}, "additionalProperties": False}, "internal",
         lambda con: procurement.list_documents()),
    Tool("compare_quotes",
         "Procurement: check each supplier quote for an RFQ against the technical spec and budget, and rank only the "
         "compliant quotes by cost per warranty year. Returns gaps per supplier. A recommendation for the buyer.",
         {"type": "object", "properties": {"rfq_id": {"type": "string"}}, "required": ["rfq_id"], "additionalProperties": False},
         "internal", lambda con, rfq_id: procurement.compare_quotes(rfq_id)),
    Tool("review_contract",
         "Legal: check every clause of a contract against the company playbook (response time, delivery time, quality "
         "certificate, liability cap, payment terms, penalties, price changes, termination, remote access to control "
         "systems, data location and use, breach notice, confidentiality, data return). Cites clause numbers. Flags only; "
         "a lawyer decides.",
         {"type": "object", "properties": {"contract_id": {"type": "string"}}, "required": ["contract_id"], "additionalProperties": False},
         "internal", lambda con, contract_id: procurement.review_contract(contract_id)),
    Tool("search_documents",
         "Search the plant's engineering documents (PDF datasheets, membrane spec, maintenance and operating "
         "procedures; Hebrew and English): pump limits (vibration mm/s RMS, bearing temperature, NPSH), torque "
         "values, inspection intervals, membrane pressure/temperature/pH/cleaning limits, ERD and pretreatment. "
         "Returns chunks with a ready citation like [DS-HPP-101 p.3] to put after each claim, or found=false: then "
         "say the documents do not cover it. Optional tag filters by equipment, e.g. P-101, RO-A, ERD-A.",
         {"type": "object", "properties": {"query": {"type": "string"},
                                           "tag": {"type": "string", "description": "equipment tag, e.g. P-101"}},
          "required": ["query"], "additionalProperties": False}, "internal", _search_documents),
]
BY_NAME = {t.name: t for t in TOOLS}


def validate(tool: Tool, args: dict) -> dict:
    """Check arguments against the tool's JSON schema (the subset we use). Raises ValueError."""
    props = tool.schema.get("properties", {})
    for k in args:
        if k not in props:
            raise ValueError(f"{tool.name}: unknown argument {k!r}")
    for k in tool.schema.get("required", []):
        if args.get(k) in (None, ""):
            raise ValueError(f"{tool.name}: missing required argument {k!r}")
    for k, v in args.items():
        spec = props[k]
        if v is None:
            continue
        if spec.get("type") == "integer":
            try:
                v = args[k] = int(v)
            except (TypeError, ValueError):
                raise ValueError(f"{tool.name}: {k} must be an integer")
            if "minimum" in spec and v < spec["minimum"] or "maximum" in spec and v > spec["maximum"]:
                raise ValueError(f"{tool.name}: {k}={v} out of range {spec.get('minimum')}..{spec.get('maximum')}")
        elif spec.get("type") == "string":
            if not isinstance(v, str):
                raise ValueError(f"{tool.name}: {k} must be a string")
            if "enum" in spec and v not in spec["enum"]:
                raise ValueError(f"{tool.name}: {k} must be one of {spec['enum']}")
            if len(v) > 2000:
                raise ValueError(f"{tool.name}: {k} is too long")
    return args


def call(name: str, args: dict | None = None, caller: str = "mcp", max_level: str | None = None,
         actor: str | None = None, source: str = "ai") -> Any:
    """Validate, enforce the data level and the kill switch, run read-only, mask, audit.

    actor/source are set by the server (never by the model): who the proposal is attributed to."""
    args = dict(args or {})
    tool = BY_NAME.get(name)
    if not tool:
        raise KeyError(f"unknown tool {name}")
    args = validate(tool, args)
    if not guard.agent_may(caller, name):
        governance.audit("scope_denied", {"tool": name}, None, caller, 0)
        raise PermissionError(f"{caller} is not allowed to call {name}")
    if not governance.allowed(tool.level, max_level):
        raise PermissionError(f"{name} returns {tool.level} data; this server allows up to {max_level or config.MAX_LEVEL}")
    if not tool.read_only and guard.killed():
        raise PermissionError("kill switch is on: proposals are stopped")
    t0 = time.perf_counter()
    con = open_ro()
    try:
        extra = {} if tool.read_only else {"_actor": actor, "_source": source}
        result = tool.fn(con, **args, **extra)
    finally:
        con.close()
    result = governance.mask(result, max_level)
    governance.audit(name, args | ({"by": actor} if actor else {}), result, caller, (time.perf_counter() - t0) * 1000)
    return result
