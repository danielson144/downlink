"""Watch only new, untouched transfers submitted through Downlink."""
import asyncio
import json
import logging
import os
import time
from pathlib import Path

import manage

POLL = 30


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
            and row["state"] in ("stalledDL", "metaDL", "forcedMetaDL")
            and all(row[k] == 0 for k in ("progress", "downloaded", "completed", "dlspeed",
                                           "num_seeds", "num_leechs")))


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
    def __init__(self, minutes):
        self.minutes = minutes
        self.samples = {}

    def check(self, engine, now):
        if not self.minutes or not engine:
            return
        watches = manage.query("SELECT * FROM unstarted")
        if not watches:
            self.samples.clear()
            return
        rows = engine.cleanup_snapshot()
        next_samples = {}
        for watch in watches:
            key = watch["hash"]
            row = rows.get(key)
            if watch["deleting"]:
                if not row:
                    self.record(watch)
                elif time.time() - watch["deleting"] > 120:
                    forget(key)
                    manage.query("INSERT INTO history VALUES(?,?,?)",
                                 (int(time.time()), watch["name"], "Automatic removal unconfirmed. Review transfer."))
                continue
            if not row:
                if watch["added"] or time.time() - watch["submitted"] > 120:
                    forget(key)
                continue
            if (not original(watch, row) or row["downloaded"] or row["completed"] or row["progress"]
                    or row["state"] in ("error", "missingFiles")):
                forget(key)
                continue
            if watch["added"] is None:
                watch["added"] = row["added_on"]
                manage.query("UPDATE unstarted SET added=? WHERE hash=?", (watch["added"], key))
            if not stalled(watch, row) or not engine.tracker_working(key):
                continue
            start, last = self.samples.get((key, watch["added"]), (now, now))
            if now - last > POLL * 2:
                start = now
            if now - start < self.minutes * 60:
                next_samples[key, watch["added"]] = (start, now)
                continue
            # Recheck the exact engine instance immediately before a single-hash request.
            fresh = engine.cleanup_snapshot()
            if (not stalled(watch, fresh.get(key)) or not safe_target(watch, fresh)
                    or not engine.tracker_working(key)):
                continue
            manage.query("UPDATE unstarted SET deleting=? WHERE hash=?", (int(time.time()), key))
            engine.action(key, "delete")
            if key not in engine.cleanup_snapshot():
                self.record(watch)
        self.samples = next_samples

    def record(self, watch):
        when = int(time.time())
        manage.query("INSERT INTO removals(name,time,minutes) VALUES(?,?,?)",
                     (watch["name"], when, self.minutes))
        manage.query("INSERT INTO history VALUES(?,?,?)",
                     (when, watch["name"], f"Auto-removed after {self.minutes} min without sources"))
        forget(watch["hash"])

    async def run(self, engine, lock):
        def tick():
            with lock:
                self.check(engine, time.monotonic())
        while True:
            await asyncio.sleep(POLL)
            try:
                await asyncio.to_thread(tick)
            except Exception:
                self.samples.clear()
                logging.warning("Downlink cleanup check interrupted. Restarting observation.")
