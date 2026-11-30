"""Where an approved work order goes: one small interface for the maintenance system (CMMS).

  AirtableCMMS   what the demo pushes to today (a stand-in, works live)
  SapPmCMMS      SAP S/4HANA Plant Maintenance, OData service API_MAINTENANCEORDER.
                 The payload is mapped and unit-tested here; the POST is written to the
                 published API shape but NOT tested against a real SAP system (the SAP API
                 sandbox is read-only). Reads would use SAP's own pyodata library.

The point for a real plant: the copilot never talks to SAP directly from the model.
A person approves, and only then this adapter creates the order, with the approver's name.
Field names follow API_MAINTENANCEORDER v2 as documented on api.sap.com; the codes
(order type, plant, work centre, functional location) are site configuration and must be
taken from the client's system, never guessed.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.request

PRIORITY = {"high": "1", "medium": "2", "low": "3"}
ACTIVITY = {"cip": "CLN", "pump_inspection": "INS", "sensor_calibration": "CAL",
            "pretreatment_check": "INS", "other": "GEN"}


def sap_payload(order: dict, who: str, site: dict | None = None) -> dict:
    """An approved Plant Copilot order as an API_MAINTENANCEORDER create body."""
    site = site or json.loads(os.environ.get("SAP_SITE", "{}"))
    train = order.get("train", "*")
    return {
        "MaintenanceOrderType": site.get("order_type", "PM01"),
        "MaintenanceOrderDesc": order["title"][:40],
        "MaintPriority": PRIORITY.get(order.get("priority", "medium"), "2"),
        "MaintenancePlanningPlant": site.get("planning_plant", ""),
        "MainWorkCenter": site.get("work_center", ""),
        "FunctionalLocation": site.get("functional_location", {}).get(train, ""),
        "MaintenanceActivityType": ACTIVITY.get(order.get("kind", "other"), "GEN"),
        "to_MaintenanceOrderLongText": {"results": [{"MaintenanceOrderLongText":
            f"{order.get('details', '')}\n\nApproved by: {who}. Proposed in Plant Copilot (local id {order.get('id')})."}]},
    }


class SapPmCMMS:
    name = "sap-pm"

    def __init__(self, url: str | None = None, user: str | None = None, password: str | None = None):
        self.url = (url or os.environ.get("SAP_ODATA_URL", "")).rstrip("/")
        self.user = user or os.environ.get("SAP_USER", "")
        self.password = password or os.environ.get("SAP_PASSWORD", "")

    def enabled(self) -> bool:
        return bool(self.url and self.user)

    def push(self, order: dict, who: str) -> tuple[str | None, str | None]:
        if not self.enabled():
            return None, "SAP PM לא מוגדר (SAP_ODATA_URL)"
        auth = base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
        try:  # OData v2 needs a CSRF token fetched with a GET first
            head = urllib.request.Request(f"{self.url}/MaintenanceOrder?$top=1",
                                          headers={"Authorization": f"Basic {auth}", "x-csrf-token": "fetch"})
            with urllib.request.urlopen(head, timeout=15) as r:
                token = r.headers.get("x-csrf-token", "")
                cookie = r.headers.get("set-cookie", "")
            req = urllib.request.Request(f"{self.url}/MaintenanceOrder", method="POST",
                                         data=json.dumps(sap_payload(order, who)).encode("utf-8"),
                                         headers={"Authorization": f"Basic {auth}", "x-csrf-token": token,
                                                  "Cookie": cookie, "Content-Type": "application/json",
                                                  "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)["d"]["MaintenanceOrder"], None
        except Exception as e:  # keep the approval, report what SAP said
            return None, f"SAP PM: {type(e).__name__}: {str(e)[:150]}"


def target() -> str:
    """Which CMMS approvals go to: SAP when configured, else Airtable, else local only."""
    from .workorders import airtable_enabled

    if SapPmCMMS().enabled():
        return "sap-pm"
    return "airtable" if airtable_enabled() else "local"
