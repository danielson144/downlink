import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import time
import diagnostics as diag
from contextlib import closing
from getpass import getpass
from pathlib import Path

HOME = Path(os.environ.get("DOWNLINK_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Downlink")
CONFIG = HOME / "config.json"


def query(sql, values=()):
    if diag.active is None:
        return _query(sql, values)
    start = time.monotonic()
    try:
        rows = _query(sql, values)
    except Exception:
        diag.emit("db.failed", level="error", ms=diag.elapsed(start))
        raise
    diag.emit("db.query", ms=diag.elapsed(start), rows=len(rows))
    return rows


def _query(sql, values):
    HOME.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(HOME / "state.sqlite")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS keys(name TEXT PRIMARY KEY, digest TEXT UNIQUE, scope TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS history(time INTEGER, name TEXT, action TEXT)")
        db.execute("""CREATE TABLE IF NOT EXISTS unstarted(
            hash TEXT PRIMARY KEY, name TEXT, folder TEXT, submitted INTEGER,
            added INTEGER, magnet INTEGER, deleting INTEGER DEFAULT 0)""")
        db.execute("""CREATE TABLE IF NOT EXISTS removals(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, time INTEGER, minutes INTEGER)""")
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(sql, values)]


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def issue(name, scope):
    token = secrets.token_urlsafe(32)
    query("INSERT INTO keys VALUES(?,?,?)", (name, digest(token), scope))
    return token


def configure():
    HOME.mkdir(parents=True, exist_ok=True)
    port = int(input("Local qBittorrent WebUI port: "))
    if not 1 <= port <= 65535 or port == 8798:
        raise SystemExit("Choose a separate engine port.")
    username = input("WebUI username: ").strip()
    password = getpass("WebUI password: ")
    if not username or not password:
        raise SystemExit("Credentials required.")
    destinations = {}
    while True:
        label = input("Destination label (first is default, blank to finish): ").strip()
        if not label and destinations:
            break
        path = Path(input("Existing absolute download folder: ").strip().strip('"'))
        if not label or not path.is_absolute() or not path.is_dir():
            print("Enter a label and an accessible absolute directory.")
            continue
        destinations[label] = str(path.resolve(strict=True))
    temp = CONFIG.with_suffix(".tmp")
    temp.write_text(json.dumps(dict(port=port, username=username, password=password,
                                    destinations=destinations), indent=2), encoding="utf8")
    temp.replace(CONFIG)
    print("Restart Downlink to load", CONFIG)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["configure", "issue", "revoke", "list"])
    parser.add_argument("name", nargs="?")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.command == "configure":
        configure()
    elif args.command == "list":
        for row in query("SELECT name, scope FROM keys"):
            print(row["name"], row["scope"])
    elif not args.name:
        parser.error("Provide a key name")
    elif args.command == "issue":
        try:
            print(issue(args.name, "write" if args.write else "read"))
        except sqlite3.IntegrityError:
            parser.error("Name already used. Revoke the old key first or use a different name.")
    else:
        query("DELETE FROM keys WHERE name=?", (args.name,))
