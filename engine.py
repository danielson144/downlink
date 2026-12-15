"""The only module that speaks qBittorrent WebUI."""
from threading import Lock
from time import monotonic

import httpx
import diagnostics as diag
from fastapi import HTTPException


class QBittorrent:
    def __init__(self, config, transport=None):
        url = f"http://127.0.0.1:{config['port']}"
        self.client = httpx.Client(base_url=url + "/api/v2/", timeout=6, trust_env=False,
                                   headers={"Referer": url + "/"}, transport=transport)
        self.auth = {"username": config["username"], "password": config["password"]}
        self.lock = Lock()
        self.ready = False
        self.source_lock = Lock()
        self.source_cache = {}

    def request(self, path, **kwargs):
        if diag.active is None:
            return self._request(path, **kwargs)
        start = monotonic()
        op = path.partition("?")[0].rsplit("/", 1)[-1]
        if kwargs or diag.verbose():
            diag.emit("engine.start", op=op)
        try:
            data = self._request(path, **kwargs)
        except Exception as exc:
            diag.emit("engine.failed", op=op, level="error", status=getattr(exc, "status_code", 0),
                      ms=diag.elapsed(start), **diag.location(exc))
            raise
        ms = diag.elapsed(start)
        event = "engine.write" if kwargs else "engine.end"
        diag.emit("engine.slow" if ms >= 500 else event, op=op, ms=ms,
                  level="warn" if ms >= 500 else "info")
        return data

    def _request(self, path, **kwargs):
        with self.lock:
            try:
                for _ in range(2):
                    if not self.ready:
                        diag.emit("engine.login")
                        login = self.client.post("auth/login", data=self.auth)
                        if login.status_code != 204 and not (login.status_code == 200 and login.text.strip() == "Ok."):
                            diag.emit("engine.rejected", level="error", op="login", status=login.status_code)
                            raise HTTPException(503, "Check WebUI credentials and access settings.")
                        version = self.client.get("app/version").raise_for_status().text
                        if not version.strip().lstrip("v").startswith("5."):
                            raise HTTPException(503, "This adapter requires qBittorrent 5.x.")
                        self.ready = True
                        diag.emit("engine.ready")
                    result = self.client.request("POST" if kwargs else "GET", path, **kwargs)
                    if result.status_code != 403:
                        result.raise_for_status()
                        if result.text.strip() == "Fails.":
                            raise HTTPException(422, "The engine rejected this transfer.")
                        return None if kwargs else result.json()
                    self.ready = False
                    diag.emit("engine.retry", level="warn", status=403, retry=_ + 1)
            except (httpx.HTTPError, ValueError) as exc:
                event = ("engine.timeout" if isinstance(exc, httpx.TimeoutException) else
                         "engine.invalid" if isinstance(exc, ValueError) else "engine.network")
                diag.emit(event, level="error", status=getattr(getattr(exc, "response", None), "status_code", 0))
                raise HTTPException(503, "Engine unavailable. Check the local WebUI port and status.") from None
            raise HTTPException(503, "WebUI access denied.")

    def cleanup_snapshot(self):
        # Retain only the fields needed for a deletion decision, never tracker URLs.
        fields = ("name", "state", "downloaded", "completed", "progress", "dlspeed",
                  "added_on", "save_path", "content_path")
        return {t["hash"]: {field: t.get(field) for field in fields}
                for t in self.request("torrents/info")}

    def transfers(self):
        return [normalize(row) for row in self.request("torrents/info")]

    def sources(self, row):
        if row["status"] != "Downloading":
            return {}
        if not row["seeds"] and not row["peers"] and not row["download"]:
            return dict(active_peers=0, active_seeds=0)
        key = row["id"]
        # Share aggregate samples across dashboard tabs. Never retain peer identities.
        with self.source_lock:
            now = monotonic()
            if key in self.source_cache and self.source_cache[key][0] > now:
                return self.source_cache[key][1]
            self.source_cache = {k: v for k, v in self.source_cache.items() if v[0] > now}
            try:
                result = self.request("sync/torrentPeers?rid=0&hash=" + key)
                sending = [p for p in result["peers"].values() if p["dl_speed"] > 0]
                counts = dict(active_peers=len(sending), active_seeds=sum(p["progress"] == 1 for p in sending))
            except (HTTPException, KeyError, TypeError, AttributeError):
                diag.emit("engine.peers_unavailable", job=key, level="warn")
                # Missing peer telemetry must not take the transfer list offline.
                counts = dict(active_peers=None, active_seeds=None)
            self.source_cache[key] = (monotonic() + 1.5, counts)
            return counts

    def speeds(self):
        data = self.request("transfer/info")
        return dict(download=data["dl_info_speed"], upload=data["up_info_speed"],
                    downloaded=data["dl_info_data"], uploaded=data["up_info_data"])

    def files(self, key):
        return [{k: row[k] for k in ("index", "name", "size", "progress", "priority")}
                for row in self.request("torrents/files?hash=" + key)]

    def submit(self, path, magnet, content, paused):
        data = dict(savepath=path, autoTMM="false", useDownloadPath="false", stopped=str(paused).lower())
        if content:
            self.request("torrents/add", data=data, files={"torrents": ("input.torrent", content)})
        else:
            self.request("torrents/add", data={**data, "urls": magnet})

    def action(self, key, action):
        method = {"pause": "stop", "resume": "start", "recheck": "recheck", "remove": "delete", "delete": "delete"}[action]
        data = {"hashes": key}
        if method == "delete":
            data["deleteFiles"] = "true" if action == "delete" else "false"
        self.request("torrents/" + method, data=data)

    def priority(self, key, index, priority):
        self.request("torrents/filePrio", data=dict(hash=key, id=index, priority=priority))


def normalize(row):
    state = row["state"]
    if state in ("error", "missingFiles", "unknown"):
        status = "Error"
    elif state.startswith(("stopped", "paused")):
        status = "Paused"
    elif state.startswith("checking"):
        status = "Checking"
    elif state.startswith("queued"):
        status = "Queued"
    elif state.endswith("UP") or state == "uploading":
        status = "Seeding"
    elif state == "moving":
        status = "Moving"
    else:
        status = "Downloading"
    total = row.get("num_complete", -1)
    return dict(total_seeds=total if total >= 0 else None, id=row["hash"], name=row["name"], status=status, progress=row["progress"],
                size=row["size"], download=row["dlspeed"], upload=row["upspeed"],
                eta=row["eta"] if 0 <= row["eta"] < 8640000 else None,
                ratio=row["ratio"], seeds=row["num_seeds"], peers=row["num_leechs"],
                seconds=row["seeding_time"], category=row["category"], tags=row["tags"],
                downloaded=row["downloaded"], uploaded=row["uploaded"], added=row["added_on"],
                completed=row["completion_on"], destination=row["save_path"])
