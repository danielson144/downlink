"""Local diagnostics. Only fixed vocabulary, counters and ephemeral IDs reach disk."""
import argparse
from collections import deque
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import queue
import re
import secrets
import threading
import time

VERSION = "1.1"
DEFAULTS = {"enabled": True, "file_mib": 4, "files": 5}
EVENTS = set("""
service.start service.stop service.config_invalid service.ready service.heartbeat
log.dropped log.recovered log.verbose log.cleared
http.start http.end http.failed auth.denied auth.lan auth.device auth.key
storage.check storage.offline storage.full db.query db.failed
engine.start engine.end engine.retry engine.login engine.ready engine.rejected engine.write
engine.timeout engine.network engine.invalid engine.failed engine.slow engine.peers_unavailable
transfer.preview transfer.staged transfer.duplicate transfer.submit transfer.accepted transfer.action
transfer.priority transfer.state transfer.snapshot
cleanup.scan cleanup.failed cleanup.recovered cleanup.enroll cleanup.start cleanup.reset
cleanup.gap cleanup.progress cleanup.changed cleanup.skipped cleanup.remove cleanup.delete
cleanup.confirmed cleanup.unconfirmed
stream.open stream.closed stream.failed stream.recovered
ui.script ui.promise ui.stream ui.recovered
""".split())
OPS = set("""
health drives history transfers details events launch cancel_launch inspect add act priority
dismiss approved_devices approve revoke_device forget_device client_fault static unknown
login version info torrentPeers files filePrio stop start recheck delete remove pause resume
app engine metadata cleanup devices manage diagnostics framework
magnet file quick review panel dashboard Downloading Paused Queued Checking Error Seeding Moving
""".split())
NUMBERS = set("status ms count dropped rows minutes files paused recovered elapsed line waiting active seeds peers retry slow max_ms".split())
trace = ContextVar("trace", default=None)
active = None


def settings(home):
    path = home / "diagnostics.json"
    try:
        if not path.exists():
            home.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf8") as f:
                json.dump(DEFAULTS, f, indent=2)
        values = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(values, dict):
            raise ValueError
        cfg = {k: values.get(k, v) for k, v in DEFAULTS.items()}
        if (type(cfg["enabled"]) is not bool or type(cfg["file_mib"]) is not int
                or type(cfg["files"]) is not int or not 1 <= cfg["file_mib"] <= 16
                or not 1 <= cfg["files"] <= 10):
            raise ValueError
        return cfg, False
    except (OSError, ValueError, RecursionError):
        return DEFAULTS, True


def clean(row):
    # Reapply the schema on export, even for manually edited or damaged files.
    if not isinstance(row, dict) or not isinstance(row.get("event"), str) or row["event"] not in EVENTS:
        return {}
    out = {"event": row["event"], "build": VERSION}
    for k, v in row.items():
        if k in NUMBERS and type(v) is int and 0 <= v < 10**12:
            out[k] = v
        elif k in ("op", "module") and isinstance(v, str) and v in OPS:
            out[k] = v
        elif k == "level" and v in ("info", "warn", "error"):
            out[k] = v
        elif k in ("run", "trace", "job") and isinstance(v, str) and re.fullmatch("[0-9a-f]{16}", v):
            out[k] = v
        elif k == "utc" and isinstance(v, str) and re.fullmatch(r"[0-9T:.Z-]{24}", v):
            out[k] = v
    return out


def emit(event, *, job=None, level="info", **fields):
    recorder = active
    if recorder is None:
        return
    try:
        if event not in EVENTS:
            return
        if job:
            fields["job"] = hashlib.blake2s(job.encode(), key=recorder.salt, digest_size=8).hexdigest()
        fields.update(event=event, level=level, trace=trace.get())
        recorder.put(time.time(), clean(fields))
    except Exception:
        # Diagnostics must never alter a transfer or mask its actual exception.
        pass


def elapsed(start):
    return int((time.monotonic() - start) * 1000)


def location(exc):
    tb = exc.__traceback__
    result = {"module": "framework"}
    while tb:
        module = tb.tb_frame.f_globals.get("__name__")
        if module in ("app", "engine", "metadata", "cleanup", "devices", "manage", "diagnostics"):
            result = {"module": module, "line": tb.tb_lineno}
        tb = tb.tb_next
    return result


def verbose():
    return active is not None and active.verbose_until > time.monotonic()


def observe(items):
    recorder = active
    if recorder is None:
        return
    now = time.monotonic()
    if now < recorder.next_snapshot:
        return
    recorder.next_snapshot = now + 1.5
    states = {}
    for row in items[:2048]:
        job = row.get("id")
        if not isinstance(job, str):
            continue
        state = row["status"]
        key = hash(job)
        states[key] = state
        if recorder.states.get(key) != state:
            emit("transfer.state", job=job, op=state, seeds=row["seeds"], peers=row["peers"])
    recorder.states = states
    emit("transfer.snapshot", rows=len(items), active=sum(s == "Downloading" for s in states.values()))


class Recorder:
    def __init__(self, home, config):
        self.root = home / "diagnostics"
        self.limit = config["file_mib"] * 1024**2
        self.files = config["files"]
        self.run = secrets.token_hex(8)
        self.salt = secrets.token_bytes(32)
        self.normal = queue.Queue(2048)
        self.urgent = queue.Queue(256)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.worker, daemon=True, name="diagnostics")
        self.dropped = 0
        self.verbose_until = 0
        self.last = 0
        self.stats = {}
        self.states = {}
        self.next_snapshot = 0
        self.failed = False
        self.last_control = 0

    def put(self, stamp, row):
        target = self.normal if row["level"] == "info" else self.urgent
        try:
            target.put_nowait((stamp, row))
        except queue.Full:
            self.dropped += 1

    def path(self, n):
        return self.root / f"events-{n}.jsonl"

    def write(self, data):
        path = self.path(0)
        if path.exists() and path.stat().st_size + len(data) > self.limit:
            self.path(self.files - 1).unlink(missing_ok=True)
            for i in reversed(range(self.files - 1)):
                if self.path(i).exists():
                    self.path(i).replace(self.path(i + 1))
        with path.open("ab") as f:
            f.write(data)

    def flush(self, final=False):
        now = time.monotonic()
        stamp = time.time()
        batch = []
        for source in (self.urgent, self.normal):
            for _ in range(source.qsize() if final else min(512, source.qsize())):
                batch.append(source.get_nowait())
        try:
            if now - self.last_control >= 2 or not self.last_control:
                self.root.mkdir(parents=True, exist_ok=True)
                if not self.last_control:
                    for i in range(self.files, 10):
                        self.path(i).unlink(missing_ok=True)
                for name in ("clear", "verbose"):
                    marker = self.root / name
                    if not marker.exists():
                        continue
                    if name == "clear":
                        for i in range(self.files):
                            self.path(i).unlink(missing_ok=True)
                        batch.clear()
                        self.stats.clear()
                        self.verbose_until = 0
                    else:
                        self.verbose_until = now + 300
                    marker.unlink()
                    batch.append((stamp, dict(event="log." + ("cleared" if name == "clear" else name), level="info")))
                self.last_control = now
            lost = self.dropped
            if lost:
                batch.append((stamp, dict(event="log.dropped", level="warn", dropped=lost)))
            if self.failed:
                batch.append((stamp, dict(event="log.recovered", level="info")))
            lines = []
            for ts, row in sorted(batch, key=lambda x: x[0]):
                if (row["event"] in ("engine.end", "db.query", "cleanup.scan", "transfer.snapshot")
                        and row["level"] == "info" and now >= self.verbose_until and row.get("ms", 0) < 500):
                    key = (row["event"], row.get("op"))
                    stats = self.stats.setdefault(key, dict(event=key[0], op=key[1], level="info", count=0, max_ms=0))
                    stats.update(count=stats["count"] + 1, max_ms=max(stats["max_ms"], row.get("ms", 0)))
                    for k in ("rows", "waiting", "active"):
                        if k in row:
                            stats[k] = row[k]
                    continue
                lines.append((ts, row))
            if final or now - self.last >= 60:
                lines.extend((stamp, row) for row in self.stats.values())
                lines.append((stamp, dict(event="service.heartbeat", level="info")))
                self.stats.clear()
                self.last = now
            data = bytearray()
            for ts, row in lines:
                utc = datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")[:-6] + "Z"
                data.extend((json.dumps(clean(dict(row, utc=utc, run=self.run)), separators=(",", ":")) + "\n").encode())
            if data:
                self.write(data)
                self.dropped -= lost
                self.failed = False
        except Exception:
            self.failed = True
            self.dropped += len(batch)

    def worker(self):
        while not self.stop.wait(0.5):
            self.flush()
        self.flush(final=True)


def start(home):
    global active
    cfg, invalid = settings(home)
    if not cfg["enabled"] or active:
        return
    try:
        recorder = Recorder(home, cfg)
        recorder.thread.start()
        active = recorder
        emit("service.start")
        if invalid:
            emit("service.config_invalid", level="warn")
    except Exception:
        active = None


def close():
    global active
    recorder = active
    if recorder:
        emit("service.stop")
        active = None
        recorder.stop.set()
        recorder.thread.join(timeout=1.5)


def records(root):
    for i in reversed(range(10)):
        path = root / f"events-{i}.jsonl"
        if path.exists():
            with path.open("rb") as f:
                for line in f:
                    try:
                        row = clean(json.loads(line))
                        if row:
                            yield row
                    except (ValueError, TypeError, RecursionError):
                        continue


def main():
    import manage
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["recent", "issues", "export", "clear", "verbose"])
    parser.add_argument("--id")
    parser.add_argument("--last", type=int, default=50)
    args = parser.parse_args()
    root = manage.HOME / "diagnostics"
    if args.command in ("clear", "verbose"):
        root.mkdir(parents=True, exist_ok=True)
        (root / args.command).touch()
        print("Requested. The running dashboard processes requests within a few seconds.")
        return
    rows = (r for r in records(root) if not args.id or args.id in (r.get("trace"), r.get("job"), r.get("run")))
    if args.command == "issues":
        rows = (r for r in rows if r.get("level") in ("warn", "error"))
    if args.command != "export":
        rows = deque(rows, maxlen=max(1, min(args.last, 5000)))
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main()
