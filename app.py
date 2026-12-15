import asyncio
from contextlib import asynccontextmanager, suppress
import json
import secrets
import shutil
import time
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

import cleanup
import diagnostics as diag
import devices
import manage
from engine import QBittorrent
from metadata import parse

try:
    config = json.loads(manage.CONFIG.read_text(encoding="utf8")) if manage.CONFIG.exists() else {}
    engine = QBittorrent(config) if config else None
except (ValueError, OSError, KeyError, TypeError):
    diag.start(manage.HOME)
    diag.emit("service.config_invalid", level="error")
    diag.close()
    raise
destinations = config.get("destinations", {})
pending = {}
submit_lock = Lock()
launch_lock = Lock()
launches = {}
bearer = HTTPBearer(auto_error=False)


def authorize(request: Request, token: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    mode = request.headers.get("x-downlink-device")
    if not token and "authorization" not in request.headers and mode in ("1", "lan"):
        identity = devices.identify(request)
        if (mode == "1" or identity == "lan") and devices.approved(identity):
            if request.method == "POST" or diag.verbose():
                diag.emit("auth.lan" if identity == "lan" else "auth.device")
            request.state.scope = "write"
            request.state.device = identity
            return None
    keys = manage.query("SELECT scope FROM keys WHERE digest=?", (manage.digest(token.credentials),)) if token else []
    if not keys:
        diag.emit("auth.denied", level="warn")
        raise HTTPException(401, "Enter a valid Downlink access key.")
    scope = keys[0]["scope"]
    if request.method == "POST" or diag.verbose():
        diag.emit("auth.key")
    if scope == "launch":
        if request.method != "POST" or request.url.path != "/api/v1/launch":
            raise HTTPException(403, "Launcher credentials are restricted to Windows handoff.")
        return token.credentials
    if request.method != "GET" and scope != "write":
        raise HTTPException(403, "This key is read-only.")
    request.state.scope = scope
    return token.credentials


cleanup_minutes = cleanup.load_minutes(manage.HOME / "cleanup.json")


@asynccontextmanager
async def lifespan(_app):
    diag.start(manage.HOME)
    diag.emit("service.ready", count=len(destinations), minutes=cleanup_minutes, active=int(engine is not None))
    task = None
    if cleanup_minutes:
        watcher = cleanup.Watcher(cleanup_minutes, destinations.values())
        task = asyncio.create_task(watcher.run(engine, submit_lock))
    try:
        yield
    finally:
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        diag.close()


app = FastAPI(lifespan=lifespan, title="Downlink", version=diag.VERSION, dependencies=[Depends(authorize)],
              docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "downlink", "downlink.home.arpa", "testserver"])


@app.middleware("http")
async def limits(request, call_next):
    if diag.active is None:
        return await dispatch(request, call_next)
    start = time.monotonic()
    token = diag.trace.set(secrets.token_hex(8))
    try:
        if request.method == "POST" or diag.verbose():
            diag.emit("http.start")
        response = await dispatch(request, call_next)
        status = response.status_code
        op = getattr(request.scope.get("route"), "name", "static")
        if status < 400:
            fault = request.headers.get("x-downlink-ui")
            if fault in ("script", "promise", "stream", "recovered"):
                diag.emit("ui." + fault, level="info" if fault == "recovered" else "warn")
        diag.emit("http.end", op=op, status=status, ms=diag.elapsed(start),
                  level="error" if status >= 500 else "warn" if status >= 400 else "info")
        response.headers["X-Request-ID"] = diag.trace.get()
        return response
    except Exception as exc:
        diag.emit("http.failed", level="error", ms=diag.elapsed(start), **diag.location(exc))
        raise
    finally:
        diag.trace.reset(token)


async def dispatch(request, call_next):
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not length.isdigit() or len(length) > 8 or int(length) > 5 * 1024 * 1024:
            return JSONResponse({"detail": "Send a Content-Length up to 5 MiB."}, 413)
    response = await call_next(request)
    response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                             "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
                             "X-Content-Type-Options": "nosniff"})
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "Check request fields."}, 422)


def connected():
    if engine is None:
        raise HTTPException(503, "Run manage.py configure on the server, then restart Downlink.")
    return engine


def storage(label):
    start = time.monotonic()
    if label not in destinations:
        raise HTTPException(422, "Choose a configured destination.")
    path = Path(destinations[label])
    try:
        if path.is_absolute() and path.is_dir() and path.resolve(strict=True) == path:
            usage = shutil.disk_usage(path)
            diag.emit("storage.check", ms=diag.elapsed(start))
            return dict(label=label, free=usage.free, total=usage.total)
    except OSError:
        pass
    diag.emit("storage.offline", level="warn", ms=diag.elapsed(start))
    return dict(label=label, free=None, total=None)


def audit(name, action):
    manage.query("INSERT INTO history VALUES(?,?,?)", (int(time.time()), name, action))


@app.get("/api/v1/health")
def health(request: Request):
    identity = getattr(request.state, "device", None)
    return dict(configured=bool(engine), scope=request.state.scope, device=bool(identity),
                server=identity == "server", lan=identity == "lan", approval=bool(devices.network))


@app.post("/api/v1/devices/approve")
def approve(request: Request, label: str = Form(), key=Depends(authorize)):
    devices.enroll(devices.identify(request), key, label)
    return {"approved": True}


def can_manage(request):
    if request.state.scope != "write" or getattr(request.state, "device", "server") != "server":
        raise HTTPException(403, "Manage devices on the server or sign in with a write key.")


@app.get("/api/v1/devices")
def approved_devices(request: Request):
    can_manage(request)
    return devices.query("""SELECT id,label,approved FROM devices JOIN keys ON owner=digest
                            WHERE scope='write' ORDER BY approved DESC""")


@app.post("/api/v1/devices/{device_id}/revoke")
def revoke_device(request: Request, device_id: int):
    can_manage(request)
    devices.query("DELETE FROM devices WHERE id=?", (device_id,))
    return {"revoked": True}


@app.post("/api/v1/devices/forget")
def forget_device(request: Request):
    identity = getattr(request.state, "device", None)
    if not identity or identity in ("server", "lan"):
        raise HTTPException(403, "Only an approved LAN device can forget itself.")
    devices.query("DELETE FROM devices WHERE adapter=?", (identity,))
    return {"revoked": True}


@app.get("/api/v1/storage")
def drives(request: Request):
    volumes = [storage(label) for label in destinations]
    if request.state.scope == "write":
        for volume in volumes:
            volume["path"] = destinations[volume["label"]]
    return volumes


@app.get("/api/v1/history")
def history():
    return manage.query("SELECT * FROM history ORDER BY rowid DESC LIMIT 500")


@app.get("/api/v1/transfers")
def transfers():
    adapter = connected()
    items = adapter.transfers()
    diag.observe(items)
    for row in items:
        row.update(adapter.sources(row))
    notices = manage.query("SELECT * FROM removals ORDER BY id DESC LIMIT 5")
    return dict(items=items, removals=notices, cleanup_minutes=cleanup_minutes, **adapter.speeds())


@app.post("/api/v1/removals/{notice_id}/dismiss")
def dismiss(notice_id: int):
    manage.query("DELETE FROM removals WHERE id=?", (notice_id,))
    return {"dismissed": True}


def lookup(key):
    for row in connected().transfers():
        if row["id"] == key:
            return row
    raise HTTPException(404, "Transfer not found.")


@app.get("/api/v1/transfers/{key}")
def details(key: str):
    row = lookup(key)
    return {**row, **engine.sources(row), "files": engine.files(key)}


def parse_upload(magnet, file):
    diag.emit("transfer.preview", op="file" if file else "magnet")
    content = file.file.read() if file else None
    return parse(magnet.strip(), content), magnet.strip(), content


def prune_launches():
    now = time.monotonic()
    for key in [key for key, (deadline, _) in launches.items() if deadline <= now]:
        del launches[key]


@app.post("/api/v1/launch")
def launch(magnet: str = Form(""), file: UploadFile | None = None, quick: bool = Form(False)):
    """Stage a Windows selection in memory. Only local files support opt-in quick add."""
    source = parse_upload(magnet, file)
    if quick and file and not magnet:
        if not destinations:
            raise HTTPException(409, "No default destination configured.")
        return add(next(iter(destinations)), False, source, "")
    ticket = secrets.token_hex(32)
    with launch_lock:
        prune_launches()
        if len(launches) >= 16:
            raise HTTPException(429, "Too many pending reviews. Finish a review or wait ten minutes.")
        launches[ticket] = (time.monotonic() + 600, source)
        diag.emit("transfer.staged", job=source[0]["id"], count=len(launches))
    return {"ticket": ticket}


def preview(magnet: str = Form(""), file: UploadFile | None = None, ticket: str = Form("")):
    if not ticket:
        return parse_upload(magnet, file)
    if file or magnet:
        raise HTTPException(422, "Choose only one source.")
    with launch_lock:
        prune_launches()
        if ticket not in launches:
            raise HTTPException(410, "This review expired or was used. Open the file or link again.")
        return launches[ticket][1]


@app.post("/api/v1/launch/cancel")
def cancel_launch(ticket: str = Form()):
    with launch_lock:
        launches.pop(ticket, None)
    return {"cancelled": True}


@app.post("/api/v1/preview")
def inspect(source=Depends(preview)):
    return source[0]


@app.post("/api/v1/transfers", status_code=202)
def add(destination: str = Form(), paused: bool = Form(False), source=Depends(preview), ticket: str = Form("")):
    info, magnet, content = source
    with submit_lock:
        space = storage(destination)
        if space["free"] is None:
            raise HTTPException(409, "Destination unavailable. Check folder access.")
        if not space["free"] or space["free"] < (info["size"] or 0):
            diag.emit("storage.full", level="warn")
            raise HTTPException(409, "Insufficient space at the selected destination.")
        key = info["id"]
        now = time.monotonic()
        for old in [k for k, expiry in pending.items() if expiry <= now]:
            del pending[old]
        if key in pending or any(t["id"] == key for t in connected().transfers()):
            diag.emit("transfer.duplicate", job=key, level="warn")
            raise HTTPException(409, "Transfer already submitted.")
        if ticket:
            with launch_lock:
                prune_launches()
                if ticket not in launches:
                    raise HTTPException(410, "Review expired. Open the file or link again.")
                del launches[ticket]
        folder = destinations[destination]
        watch = cleanup_minutes and cleanup.new_target(folder, info, magnet)
        submitted = int(time.time())
        diag.emit("transfer.submit", job=key, paused=int(paused), op="magnet" if magnet else "file")
        engine.submit(folder, magnet, content, paused)
        diag.emit("transfer.accepted", job=key, active=int(bool(watch)))
        if watch:
            cleanup.enroll(info, folder, magnet, submitted)
        pending[key] = now + 30
        audit(info["name"], "Submitted paused" if paused else "Submitted")
        return {"id": key}


@app.post("/api/v1/transfers/{key}/actions/{action}")
def act(key: str, action: Literal["pause", "resume", "recheck", "remove", "delete"], confirm: bool = False):
    if action == "delete" and not confirm:
        raise HTTPException(409, "Confirm deletion of the torrent and downloaded files.")
    if action == "remove" and not confirm:
        raise HTTPException(409, "Confirm removal. Files will be kept.")
    with submit_lock:
        row = lookup(key)
        diag.emit("transfer.action", job=key, op=action)
        engine.action(key, action)
        if action in ("remove", "delete"):
            pending.pop(key, None)
            cleanup.forget(key)
        elif action in ("pause", "recheck"):
            cleanup.forget(key)
    audit(row["name"], "Requested torrent and file deletion" if action == "delete" else action)
    return {"id": key}


@app.post("/api/v1/transfers/{key}/files/{index}")
def priority(key: str, index: int, value: Literal["0", "1", "6", "7"]):
    row = lookup(key)
    if index not in [item["index"] for item in engine.files(key)]:
        raise HTTPException(404, "File not found.")
    diag.emit("transfer.priority", job=key)
    engine.priority(key, index, int(value))
    audit(row["name"], "File priority changed")
    return {"id": key}


@app.get("/api/v1/events")
async def events(request: Request, token=Depends(authorize)):
    def valid():
        if token:
            return manage.query("SELECT scope FROM keys WHERE digest=?", (manage.digest(token),))
        identity = devices.identify(request)
        return identity == request.state.device and devices.approved(identity)

    async def stream():
        start = time.monotonic()
        diag.emit("stream.open")
        try:
            async for frame in frames():
                yield frame
        finally:
            diag.emit("stream.closed", ms=diag.elapsed(start))

    async def frames():
        previous = None
        failed = False
        while await asyncio.to_thread(valid):
            try:
                snapshot = await asyncio.to_thread(transfers)
                if failed:
                    diag.emit("stream.recovered")
                    failed = False
            except HTTPException as exc:
                if not failed:
                    diag.emit("stream.failed", level="warn", status=exc.status_code, retry=12)
                failed = True
                snapshot = {"detail": exc.detail}
            data = json.dumps(snapshot)
            yield f"data: {data}\n\n" if previous != data else ": heartbeat\n\n"
            previous = data
            await asyncio.sleep(2 if "detail" not in snapshot else 12)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


app.mount("/", StaticFiles(directory=Path(__file__).parent / "web", html=True))
