"""Cancel zero-byte downloads after a continuous idle interval."""
import asyncio
import json
import logging
import secrets
import os
import time
from pathlib import Path

import manage
import diagnostics as diag

POLL = 3


def load_minutes(path):
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        value = config["minutes_without_sources"]
        if config["enabled"] is True and type(value) is int and 1 <= value <= 10080:
            return value
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return 0


def new_target(folder, info, magnet):
    if magnet:
        return True  # Only metadata-less magnets are eligible.
    root = Path(folder) / info["name"]
    return not any(os.path.lexists(str(root) + suffix) for suffix in ("", ".!qB", ".parts"))


def enroll(info, folder, magnet, submitted):
    manage.query("""INSERT OR REPLACE INTO unstarted(hash,name,folder,submitted,magnet)
                    VALUES(?,?,?,?,?)""", (info["id"], info["name"], folder, submitted, int(bool(magnet))))
    diag.emit("cleanup.enroll", job=info["id"])


def forget(key):
    manage.query("DELETE FROM unstarted WHERE hash=?", (key,))


def original(watch, row):
    added = row["added_on"]
    if not isinstance(added, int) or not watch["submitted"] - 2 <= added <= watch["submitted"] + 120:
        return False
    if watch["added"] is not None and watch["added"] != added:
        return False
    if not row["save_path"] or Path(row["save_path"]) != Path(watch["folder"]):
        return False
    if watch["magnet"]:
        return row["state"] in ("metaDL", "forcedMetaDL")
    return row["name"] == watch["name"]


def stalled(watch, row):
    return (row and original(watch, row)
            and row["state"] in ("stalledDL", "downloading", "forcedDL", "metaDL", "forcedMetaDL")
            and all(row[k] == 0 for k in ("progress", "downloaded", "completed", "dlspeed")))


def safe_target(watch, rows):
    folder = Path(watch["folder"])
    root = folder / watch["name"]
    if not folder.is_dir() or folder.resolve() != folder:
        return False
    if watch["magnet"]:
        return rows[watch["hash"]]["content_path"] == ""
    if root.parent != folder or root.resolve() != root:
        return False
    for key, row in rows.items():
        path = row["content_path"]
        if key == watch["hash"]:
            if not path or Path(path) != root:
                return False
        elif path and (Path(path).is_relative_to(root) or root.is_relative_to(Path(path))):
            return False
    return True


class Watcher:
    def __init__(self, minutes, folders=()):
        self.minutes = minutes
        self.folders = {Path(folder) for folder in folders}
        self.samples = {}

    def check(self, engine, now):
        if not self.minutes or not engine:
            return
        watches = manage.query("SELECT * FROM unstarted")
        if not watches and not self.folders:
            self.samples.clear()
            return
        rows = engine.cleanup_snapshot()
        # Recover missed submissions and resumed jobs. Without evidence that the
        # destination was empty at submission, only cancel the engine entry.
        enrolled = {w["hash"] for w in watches}
        for key, row in rows.items():
            if (key in enrolled or row["progress"] != 0 or not row["save_path"]
                    or Path(row["save_path"]) not in self.folders
                    or not isinstance(row["added_on"], int) or row["added_on"] <= 0):
                continue
            watches.append(dict(hash=key, name=row["name"], folder=row["save_path"],
                                submitted=row["added_on"], added=row["added_on"],
                                magnet=False, deleting=0, recovered=True))
        next_samples = {}
        for watch in watches:
            key = watch["hash"]
            row = rows.get(key)
            if watch["deleting"]:
                if not row:
                    self.record(watch)
                elif time.time() - watch["deleting"] > 120:
                    diag.emit("cleanup.unconfirmed", job=key, level="warn")
                    forget(key)
                    manage.query("INSERT INTO history VALUES(?,?,?)",
                                 (int(time.time()), watch["name"], "Automatic removal unconfirmed. Review transfer."))
                continue
            if not row:
                if watch["added"] or time.time() - watch["submitted"] > 120:
                    diag.emit("cleanup.changed", job=key)
                    forget(key)
                continue
            if (not original(watch, row) or row["downloaded"] or row["completed"] or row["progress"]
                    or row["state"] in ("error", "missingFiles")):
                if key in enrolled:
                    diag.emit("cleanup.progress" if row["downloaded"] or row["completed"] or row["progress"]
                              else "cleanup.changed", job=key)
                forget(key)
                continue
            if watch["added"] is None:
                watch["added"] = row["added_on"]
                manage.query("UPDATE unstarted SET added=? WHERE hash=?", (watch["added"], key))
            if not stalled(watch, row):
                if (key, watch["added"]) in self.samples:
                    diag.emit("cleanup.reset", job=key, active=int(bool(row["dlspeed"])))
                elif diag.verbose():
                    diag.emit("cleanup.skipped", job=key)
                continue
            if (key, watch["added"]) not in self.samples:
                diag.emit("cleanup.start", job=key, recovered=int(bool(watch.get("recovered"))),
                          minutes=self.minutes)
            start, last = self.samples.get((key, watch["added"]), (now, now))
            if now - last > POLL * 2:
                diag.emit("cleanup.gap", job=key, level="warn", elapsed=int(now-last))
                start = now
            if now - start < self.minutes * 60:
                next_samples[key, watch["added"]] = (start, now)
                continue
            # Recheck the exact engine instance immediately before a single-hash request.
            fresh = engine.cleanup_snapshot()
            if not stalled(watch, fresh.get(key)):
                diag.emit("cleanup.changed", job=key)
                continue
            if watch.get("recovered"):
                action = "remove"
                manage.query("""INSERT INTO unstarted(hash,name,folder,submitted,added,magnet,deleting)
                                VALUES(?,?,?,?,?,0,?)""",
                             (key, watch["name"], watch["folder"], watch["submitted"],
                              watch["added"], int(time.time())))
            else:
                action = "delete" if safe_target(watch, fresh) else "remove"
                manage.query("UPDATE unstarted SET deleting=? WHERE hash=?", (int(time.time()), key))
            diag.emit("cleanup." + action, job=key, elapsed=int(now-start))
            engine.action(key, action)
            if key not in engine.cleanup_snapshot():
                self.record(watch)
        self.samples = next_samples

    def record(self, watch):
        diag.emit("cleanup.confirmed", job=watch["hash"])
        when = int(time.time())
        manage.query("INSERT INTO removals(name,time,minutes) VALUES(?,?,?)",
                     (watch["name"], when, self.minutes))
        manage.query("INSERT INTO history VALUES(?,?,?)",
                     (when, watch["name"], f"Auto-removed after {self.minutes} min at zero bytes"))
        forget(watch["hash"])

    async def run(self, engine, lock):
        def tick():
            start = time.monotonic()
            with lock:
                self.check(engine, time.monotonic())
            diag.emit("cleanup.scan", ms=diag.elapsed(start), waiting=len(self.samples))
        failed = False
        while True:
            await asyncio.sleep(POLL)
            token = diag.trace.set(secrets.token_hex(8))
            try:
                await asyncio.to_thread(tick)
                if failed:
                    diag.emit("cleanup.recovered")
                    failed = False
            except Exception as exc:
                diag.emit("cleanup.failed", level="error", waiting=len(self.samples), retry=POLL,
                          **diag.location(exc))
                failed = True
                self.samples.clear()
                logging.warning("Downlink cleanup check interrupted. Restarting observation.")
            finally:
                diag.trace.reset(token)
