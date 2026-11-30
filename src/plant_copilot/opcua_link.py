"""OPC UA: the plant speaks the industrial protocol, the copilot only reads.

A small OPC UA server (standing in for the plant's SCADA/PLC gateway) publishes
live tags for both trains, updated every simulated hour. The copilot connects as
an OPC UA *client* and only browses and reads. No write call exists in this
module, and the server marks every tag read-only (AccessLevel = CurrentRead).

  opc.tcp://127.0.0.1:4840/plant   namespace "urn:plant-copilot:demo"
  Plant/TrainA/FeedPressure_bar, .../DifferentialPressure_bar, .../PermeateFlow_m3h,
  .../PermeateConductivity_uScm, .../Power_kW, .../Status ; Plant/Sea/Temperature_C
"""

from __future__ import annotations

import asyncio
import logging
import threading

logging.getLogger("asyncua").setLevel(logging.ERROR)

ENDPOINT = "opc.tcp://127.0.0.1:4840/plant"
NS_URI = "urn:plant-copilot:demo"
TAGS = {
    "FeedPressure_bar": "feed_pressure",
    "DifferentialPressure_bar": "dp",
    "PermeateFlow_m3h": "perm_flow",
    "PermeateConductivity_uScm": "perm_cond_1",
    "Power_kW": "power_kw",
    "Status": "status",
}


class OpcServer:
    """Runs an asyncua server in its own thread. update(rows) pushes the latest reading."""

    def __init__(self, endpoint: str = ENDPOINT):
        self.endpoint = endpoint
        self.loop = asyncio.new_event_loop()
        self.nodes: dict[str, object] = {}
        self.ready = threading.Event()
        self.error: str | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> "OpcServer":
        self.thread.start()
        self.ready.wait(15)
        return self

    def _run(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._serve())
        except Exception as e:  # port busy, etc.: the dashboard keeps working without OPC UA
            self.error = f"{type(e).__name__}: {e}"
            self.ready.set()

    async def _serve(self):
        from asyncua import Server, ua

        srv = Server()
        await srv.init()
        srv.set_endpoint(self.endpoint)
        srv.set_server_name("Plant Copilot demo gateway (simulated)")
        idx = await srv.register_namespace(NS_URI)
        plant = await srv.nodes.objects.add_object(idx, "Plant")
        for t in ("A", "B"):
            obj = await plant.add_object(idx, f"Train{t}")
            for tag in TAGS:
                init = "" if tag == "Status" else 0.0
                v = await obj.add_variable(idx, tag, init)
                self.nodes[f"Train{t}.{tag}"] = v
        sea = await plant.add_object(idx, "Sea")
        self.nodes["Sea.Temperature_C"] = await sea.add_variable(idx, "Temperature_C", 0.0)
        self.ua = ua
        async with srv:
            self.ready.set()
            while True:
                await asyncio.sleep(3600)

    def update(self, rows: list[tuple]) -> None:
        """rows as written by the simulator: (ts, train, status, feed_flow, perm_flow, feed_pressure, dp, feed_cond,
        perm_cond_1, perm_cond_2, feed_temp, turbidity, power_kw, wave_m, sea_source)"""
        if not self.nodes or self.error:
            return
        idx = {"status": 2, "perm_flow": 4, "feed_pressure": 5, "dp": 6, "perm_cond_1": 8, "power_kw": 12}

        async def push():
            for r in rows:
                for tag, col in TAGS.items():
                    node = self.nodes.get(f"Train{r[1]}.{tag}")
                    if node is not None:
                        val = r[idx[col]]
                        await node.write_value(str(val) if tag == "Status" else float(val))
                await self.nodes["Sea.Temperature_C"].write_value(float(r[10]))

        asyncio.run_coroutine_threadsafe(push(), self.loop)


async def _read_async(endpoint: str = ENDPOINT, timeout: float = 4.0) -> dict:
    from asyncua import Client

    async with Client(url=endpoint, timeout=timeout) as client:
        idx = await client.get_namespace_index(NS_URI)
        objects = client.nodes.objects
        plant = await objects.get_child([f"{idx}:Plant"])
        out = {"endpoint": endpoint, "mode": "read-only client", "trains": {}}
        for t in ("A", "B"):
            tr = await plant.get_child([f"{idx}:Train{t}"])
            vals = {}
            for tag in TAGS:
                node = await tr.get_child([f"{idx}:{tag}"])
                vals[tag] = await node.read_value()
                vals.setdefault("_node_ids", {})[tag] = node.nodeid.to_string()
            out["trains"][t] = vals
        sea = await plant.get_child([f"{idx}:Sea", f"{idx}:Temperature_C"])
        out["sea_temperature_c"] = await sea.read_value()
        return out


def read_snapshot(endpoint: str = ENDPOINT) -> dict:
    """Connect as an OPC UA client and read the live tags. Read only.

    Runs in its own thread and event loop, so it works both from plain code and from
    inside an async server (the MCP server already runs an event loop)."""
    box: dict = {}

    def run():
        try:
            box["r"] = asyncio.run(_read_async(endpoint))
        except Exception as e:
            box["r"] = {"endpoint": endpoint, "error": f"OPC UA not reachable: {type(e).__name__}. "
                                                       "The gateway runs with the dashboard (python -m plant_copilot web)."}

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(10)
    return box.get("r", {"endpoint": endpoint, "error": "OPC UA timeout"})
