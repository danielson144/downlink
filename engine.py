"""The only module that speaks qBittorrent WebUI."""
from threading import Lock

import httpx
from fastapi import HTTPException


class QBittorrent:
    def __init__(self, config, transport=None):
        url = f"http://127.0.0.1:{config['port']}"
        self.client = httpx.Client(base_url=url + "/api/v2/", timeout=6, trust_env=False,
                                   headers={"Referer": url + "/"}, transport=transport)
        self.auth = {"username": config["username"], "password": config["password"]}
        self.lock = Lock()
        self.ready = False

    def request(self, path, **kwargs):
        with self.lock:
            try:
                for _ in range(2):
                    if not self.ready:
                        login = self.client.post("auth/login", data=self.auth)
                        if login.status_code != 204 and not (login.status_code == 200 and login.text.strip() == "Ok."):
                            raise HTTPException(503, "Check WebUI credentials and access settings.")
                        version = self.client.get("app/version").raise_for_status().text
                        if not version.strip().lstrip("v").startswith("5."):
                            raise HTTPException(503, "This adapter requires qBittorrent 5.x.")
                        self.ready = True
                    result = self.client.request("POST" if kwargs else "GET", path, **kwargs)
                    if result.status_code != 403:
                        result.raise_for_status()
                        if result.text.strip() == "Fails.":
                            raise HTTPException(422, "The engine rejected this transfer.")
                        return None if kwargs else result.json()
                    self.ready = False
            except (httpx.HTTPError, ValueError):
                raise HTTPException(503, "Engine unavailable. Check the local WebUI port and status.") from None
            raise HTTPException(503, "WebUI access denied.")

    def transfers(self):
        return [normalize(row) for row in self.request("torrents/info")]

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
        method = {"pause": "stop", "resume": "start", "recheck": "recheck", "remove": "delete"}[action]
        data = {"hashes": key}
        if action == "remove":
            data["deleteFiles"] = "false"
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
    return dict(id=row["hash"], name=row["name"], status=status, progress=row["progress"],
                size=row["size"], download=row["dlspeed"], upload=row["upspeed"],
                eta=row["eta"] if 0 <= row["eta"] < 8640000 else None,
                ratio=row["ratio"], seeds=row["num_seeds"], peers=row["num_leechs"],
                seconds=row["seeding_time"], category=row["category"], tags=row["tags"],
                downloaded=row["downloaded"], uploaded=row["uploaded"], added=row["added_on"],
                completed=row["completion_on"], destination=row["save_path"])
