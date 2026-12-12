import base64
import hashlib
import re
from pathlib import PureWindowsPath
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException
from torrentool.bencode import Bencode


def parse(magnet, content):
    try:
        if bool(content) == bool(magnet):
            raise ValueError
        if magnet:
            if len(magnet) > 8192 or not re.fullmatch(r"magnet:\?[!-~]+", magnet):
                raise ValueError
            params = parse_qs(urlsplit(magnet).query)
            xt, = params["xt"]
            prefix, key = xt.lower().rsplit(":", 1)
            if prefix != "urn:btih":
                raise ValueError
            if len(key) == 32:
                key = base64.b32decode(key.upper()).hex()
            if not re.fullmatch("[0-9a-f]{40}", key):
                raise ValueError
            return dict(id=key, name=params.get("dn", ["Magnet link"])[0], size=None, files=[])

        root = Bencode.decode(content)
        info = root["info"]
        if Bencode.encode(root) != content or "meta version" in info or not info["pieces"]:
            raise ValueError
        name = info["name"]
        files = []
        entries = info["files"] if "files" in info else [{"length": info["length"], "path": []}]
        for entry in entries:
            parts = [name, *entry["path"]]
            if "symlink path" in entry or "l" in entry.get("attr", ""):
                raise ValueError
            for part in parts:
                if (not part or part.endswith((".", " ")) or PureWindowsPath(part).is_reserved()
                        or re.search(r'[<>:"/\\|?*\x00-\x1f]', part)):
                    raise ValueError
            size = entry["length"]
            if type(size) is not int or size < 0:
                raise ValueError
            files.append(dict(name="/".join(parts), size=size))
        if not files or any(k.endswith(".utf-8") for d in [info, *entries] for k in d):
            raise ValueError
        return dict(id=hashlib.sha1(Bencode.encode(info)).hexdigest(), name=name,
                    files=files, size=sum(f["size"] for f in files))
    except Exception:
        raise HTTPException(422, "Choose one valid v1 .torrent or BTIH magnet with safe filenames.") from None
