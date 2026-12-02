"""Copy every audit record to a SIEM over syslog. Off unless PLANT_AUDIT_SYSLOG is set.

  PLANT_AUDIT_SYSLOG=host:port          UDP (the default)
  PLANT_AUDIT_SYSLOG=udp://host:port    UDP
  PLANT_AUDIT_SYSLOG=tcp://host:port    TCP, one message per line (RFC 6587 non-transparent framing)

Each record goes out as one RFC 5424 syslog message whose body is the record as one JSON
line, exactly as written to the local log (same hash and signature), so the SIEM can check it
against the local chain.

The local log stays the source of truth: forwarding happens after the record is written,
from a bounded queue drained by a background thread. A collector that is down, slow or
unresolvable never blocks or fails the request and never changes the local chain; records
that cannot be sent are counted (sent / failed / dropped), and the counts are shown on the
data security screen. There is no retry store: a record lost on the way can be re-sent from
the local file, which keeps every record.
"""

from __future__ import annotations

import json
import os
import queue
import socket
import threading
import time

FACILITY_LOCAL0, SEVERITY_INFO = 16, 6
PRI = FACILITY_LOCAL0 * 8 + SEVERITY_INFO
MAX_UDP = 60000          # stay under the 64 KB UDP datagram limit
QUEUE_MAX = 10000
APP = "plant-copilot"

_lock = threading.Lock()
_forwarders: dict[str, "Forwarder"] = {}


def parse_target(raw: str) -> tuple[str, str, int]:
    """'host:port', 'udp://host:port', 'tcp://host:port', '[::1]:514' -> (proto, host, port)."""
    raw = raw.strip()
    proto = "udp"
    if "://" in raw:
        proto, raw = raw.split("://", 1)
        proto = proto.lower()
    if proto not in ("udp", "tcp"):
        raise ValueError(f"unsupported syslog protocol: {proto}")
    if raw.startswith("["):
        host, _, port = raw[1:].partition("]:")
    else:
        host, _, port = raw.rpartition(":")
    if not host or not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError("PLANT_AUDIT_SYSLOG must look like host:port, udp://host:port or tcp://host:port")
    return proto, host, int(port)


def format_message(rec: dict, hostname: str | None = None) -> bytes:
    """RFC 5424: <PRI>1 TIMESTAMP HOST APP PROCID MSGID - MSG. The body is the record as one JSON line."""
    body = json.dumps(rec, ensure_ascii=False, default=str, separators=(",", ":"))
    head = (f"<{PRI}>1 {time.strftime('%Y-%m-%dT%H:%M:%S%z')} {hostname or socket.gethostname() or '-'} "
            f"{APP} {os.getpid()} audit - ")
    msg = (head + body).encode("utf-8")
    if len(msg) > MAX_UDP:  # keep the link to the local chain, drop the bulky arguments
        slim = {k: v for k, v in rec.items() if k != "args"} | {"args": {"_truncated": True}}
        msg = (head + json.dumps(slim, ensure_ascii=False, default=str, separators=(",", ":"))).encode("utf-8")
    return msg


class Forwarder:
    def __init__(self, target: str):
        self.target = target
        self.proto, self.host, self.port = parse_target(target)
        self.q: queue.Queue = queue.Queue(maxsize=QUEUE_MAX)
        self.stats = {"sent": 0, "failed": 0, "dropped": 0, "last_error": None}
        self._sock = None
        self._addr = None
        self._next_try = 0.0
        self._t = threading.Thread(target=self._run, name="audit-syslog", daemon=True)
        self._t.start()

    def submit(self, rec: dict) -> None:
        try:
            self.q.put_nowait(rec)
        except queue.Full:
            self.stats["dropped"] += 1

    def _connect(self):
        info = socket.getaddrinfo(self.host, self.port, 0,
                                  socket.SOCK_DGRAM if self.proto == "udp" else socket.SOCK_STREAM)[0]
        s = socket.socket(info[0], info[1])
        s.settimeout(2.0)
        if self.proto == "tcp":
            s.connect(info[4])
        self._sock, self._addr = s, info[4]

    def _close(self):
        try:
            if self._sock:
                self._sock.close()
        except OSError:
            pass
        self._sock = None

    def _send(self, rec: dict) -> None:
        if self._sock is None:
            if time.time() < self._next_try:  # collector was down a moment ago: count, do not hammer it
                raise ConnectionError("collector unavailable (backing off)")
            try:
                self._connect()
            except OSError:
                self._next_try = time.time() + 5
                self._close()
                raise
        msg = format_message(rec)
        try:
            if self.proto == "udp":
                self._sock.sendto(msg, self._addr)
            else:
                self._sock.sendall(msg + b"\n")
        except OSError:
            self._close()
            self._next_try = time.time() + 5
            raise

    def _run(self):
        while True:
            rec = self.q.get()
            try:
                self._send(rec)
                self.stats["sent"] += 1
            except Exception as e:  # never let the worker die
                self.stats["failed"] += 1
                self.stats["last_error"] = type(e).__name__
            finally:
                self.q.task_done()

    def flush(self, timeout: float = 5.0) -> bool:
        end = time.time() + timeout
        while self.q.unfinished_tasks and time.time() < end:
            time.sleep(0.01)
        return not self.q.unfinished_tasks


def target() -> str:
    return os.environ.get("PLANT_AUDIT_SYSLOG", "").strip()


def _forwarder() -> Forwarder | None:
    t = target()
    if not t:
        return None
    with _lock:
        f = _forwarders.get(t)
        if f is None:
            try:
                f = _forwarders[t] = Forwarder(t)
            except ValueError:
                return None
        return f


def forward(rec: dict) -> None:
    """Queue one audit record for the SIEM. Never raises, never blocks."""
    try:
        f = _forwarder()
        if f:
            f.submit(rec)
    except Exception:
        pass


def status() -> dict:
    """For the data security screen: configured or not, and what happened since start. No host names."""
    t = target()
    if not t:
        return {"enabled": False}
    try:
        proto = parse_target(t)[0]
    except ValueError:
        return {"enabled": True, "valid": False}
    f = _forwarders.get(t)
    st = dict(f.stats) if f else {"sent": 0, "failed": 0, "dropped": 0, "last_error": None}
    return {"enabled": True, "valid": True, "proto": proto, **st}


def flush(timeout: float = 5.0) -> bool:
    f = _forwarders.get(target())
    return f.flush(timeout) if f else True
