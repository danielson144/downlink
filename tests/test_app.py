import hashlib
import time
import json
import os
import socket
import tempfile
from unittest.mock import patch
import threading
from urllib.parse import parse_qs

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright, expect
from torrentool.bencode import Bencode

with tempfile.TemporaryDirectory() as isolated_home, patch.dict(os.environ, DOWNLINK_HOME=isolated_home):
    import app
    import cleanup
    import devices
    import manage
from engine import QBittorrent

KEY = "a" * 40
MAGNET = "magnet:?xt=urn:btih:" + KEY


def torrent(name="Sample.iso"):
    return Bencode.encode({"info": {"length": 32, "piece length": 16384, "name": name, "pieces": b"a"*20}})


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(manage, "HOME", tmp_path)
    monkeypatch.setattr(app, "destinations", {"Local": str(tmp_path), "Offline": str(tmp_path / "missing")})
    monkeypatch.setattr(app, "pending", {})
    rows = []
    calls = []

    def handle(request):
        path = request.url.path.split("/")[-1]
        calls.append((path, request.content))
        if path == "login":
            return httpx.Response(200, text="Ok.", headers={"Set-Cookie": "SID=test; Path=/"})
        assert "SID=test" in request.headers["cookie"]
        if path == "version":
            return httpx.Response(200, text="v5.1.0")
        if path == "info":
            return httpx.Response(200, json=rows if "/torrents/" in request.url.path else
                                  dict(dl_info_speed=1024, up_info_speed=32, dl_info_data=1024, up_info_data=20))
        if path == "torrentPeers":
            assert request.url.params["rid"] == "0"
            return httpx.Response(200, json={"peers": {
                "seed": {"dl_speed": 800, "progress": 1},
                "idle": {"dl_speed": 0, "progress": 1},
                "partial": {"dl_speed": 224, "progress": .5},
            }})
        if path == "add":
            key, name = KEY, "Sample <video>"
            if "multipart/form-data" in request.headers["content-type"]:
                from email.parser import BytesParser
                data = BytesParser().parsebytes(b"Content-Type: " + request.headers["content-type"].encode()
                                                + b"\r\n\r\n" + request.content)
                payload = next(part.get_payload(decode=True) for part in data.walk() if part.get_filename())
                info = Bencode.decode(payload)["info"]
                key, name = hashlib.sha1(Bencode.encode(info)).hexdigest(), info["name"]
            rows.append(dict(hash=key, name=name, state="downloading", progress=.5,
                             size=10240, dlspeed=1024, upspeed=20, eta=5, ratio=.25, num_seeds=2, num_complete=31,
                             num_leechs=3, seeding_time=12, category="", tags="", downloaded=5120,
                             uploaded=1280, added_on=1, completion_on=0, save_path=str(tmp_path),
                             tracker="https://private.invalid/passkey"))
        elif path in ("stop", "start"):
            rows[0]["state"] = "stoppedDL" if path == "stop" else "downloading"
        elif path == "files":
            return httpx.Response(200, json=[dict(name="Sample.iso", index=0, size=32, priority=1, progress=.5)])
        elif path == "delete":
            rows.clear()
        else:
            assert path in ("filePrio", "recheck")
        return httpx.Response(200, text="Ok.")

    adapter = QBittorrent(dict(port=8081, username="user", password="secret"), httpx.MockTransport(handle))
    monkeypatch.setattr(app, "engine", adapter)
    token = manage.issue("tests", "write")
    with TestClient(app.app, headers={"Authorization": "Bearer " + token}) as client:
        yield client, calls, token
    adapter.client.close()


@pytest.mark.parametrize("status,body,expected", [(204, "", 200), (200, "Ok.", 200), (200, "Fails.", 503), (403, "", 503)])
def test_engine_login(server, monkeypatch, status, body, expected):
    def handle(request):
        if request.url.path.endswith("/login"):
            return httpx.Response(status, text=body, headers={"Set-Cookie": "SID=test; Path=/"})
        assert "SID=test" in request.headers["cookie"]
        if request.url.path.endswith("/version"):
            return httpx.Response(200, text="v5.3.1")
        if "/torrents/" in request.url.path:
            return httpx.Response(200, json=[])
        return httpx.Response(200, json=dict(dl_info_speed=0, up_info_speed=0, dl_info_data=0, up_info_data=0))

    adapter = QBittorrent(dict(port=8081, username="user", password="secret"), httpx.MockTransport(handle))
    monkeypatch.setattr(app, "engine", adapter)
    try:
        assert server[0].get("/api/v1/transfers").status_code == expected
    finally:
        adapter.client.close()


def test_keys(server):
    client, _, _ = server
    assert client.get("/api/v1/openapi.json").status_code == 200
    client.headers["Authorization"] = "Bearer " + manage.issue("reader", "read")
    assert client.get("/api/v1/health").json()["scope"] == "read"
    assert "path" not in client.get("/api/v1/storage").json()[0]
    assert client.post("/api/v1/transfers", data={"destination": "Local", "magnet": MAGNET}).status_code == 403
    manage.query("DELETE FROM keys WHERE name='reader'")
    assert client.get("/api/v1/health").status_code == 401


def test_storage_and_submission(server, tmp_path):
    client, calls, _ = server
    for label in ("Offline", "../outside"):
        assert client.post("/api/v1/transfers", data={"destination": label, "magnet": MAGNET}).status_code in (409, 422)
    assert not calls
    data = {"destination": "Local", "magnet": MAGNET}
    assert client.post("/api/v1/transfers", data=data).status_code == 202
    assert parse_qs(calls[-1][1].decode())["savepath"] == [str(tmp_path)]
    assert client.post("/api/v1/transfers", data=data).status_code == 409
    path = "/api/v1/transfers/" + KEY
    assert "passkey" not in client.get(path).text
    assert client.post(path + "/files/0?value=6").status_code == 200
    assert client.post(path + "/actions/delete").status_code == 409
    assert client.post("/api/v1/transfers/all/actions/delete?confirm=true").status_code == 404
    assert not any(method == "delete" for method, _ in calls)
    assert client.post(path + "/actions/remove").status_code == 409
    assert client.post(path + "/actions/remove?confirm=true").status_code == 200
    assert b"deleteFiles=false" in calls[-1][1]
    assert len(client.get("/api/v1/history").json()) == 3


def test_metadata(server):
    client, calls, _ = server
    for bad in [torrent(".."), torrent("C:bad"), b"invalid"]:
        assert client.post("/api/v1/preview", files={"file": ("bad.torrent", bad)}).status_code == 422
    files = {"file": ("sample.torrent", torrent())}
    assert client.post("/api/v1/preview", files=files).json()["size"] == 32
    result = client.post("/api/v1/transfers", files=files, data={"destination": "Local", "paused": True})
    assert result.status_code == 202
    assert b'name="stopped"\r\n\r\ntrue' in calls[-1][1]


def test_missing_engine(server, monkeypatch):
    monkeypatch.setattr(app, "engine", None)
    assert server[0].get("/api/v1/transfers").status_code == 503


def test_browser(server, monkeypatch):
    _, calls, key = server
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    url = "http://127.0.0.1:" + str(sock.getsockname()[1])
    host = uvicorn.Server(uvicorn.Config(app.app, log_level="error", timeout_graceful_shutdown=2))
    thread = threading.Thread(target=host.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            exe = os.getenv("DOWNLINK_TEST_BROWSER")
            browser = pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(7000)
            page.goto(url + "/#add")
            page.fill("#secret", key)
            page.click("#unlock button")
            expect(page.locator("#rows")).to_contain_text("No transfers yet")
            expect(page.locator("#modal")).to_be_visible()
            assert page.url == url + "/"
            expect(page.locator("#savePath")).to_have_text(app.destinations["Local"])
            expect(page.locator("#capacity")).to_contain_text("Default")
            expect(page.locator("#destination")).to_be_hidden()
            page.click("#changeFolder")
            expect(page.locator("#destination option").last).to_be_disabled()
            page.click("#changeFolder")
            page.fill("#magnet", MAGNET)
            page.click("#start")
            expect(page.locator("#inspect")).to_be_visible()
            page.click(".row")
            expect(page.locator("#inspect")).to_be_hidden()
            assert page.url == url + "/"
            page.reload()
            expect(page.locator(".row")).to_have_attribute("aria-expanded", "false")
            page.click(".row")
            expect(page.locator(".sources")).to_contain_text("2 connected / 31 total")
            expect(page.locator(".sources")).to_contain_text("Downloading from: 2 peers")
            expect(page.locator("#inspect")).to_contain_text("2 peers (1 seeder)")
            page.click("[data-action=delete]")
            expect(page.locator("#deleteName")).to_contain_text("Sample <video>")
            page.click("#cancelDelete")
            assert not any(path == "delete" for path, _ in calls)
            page.click("[data-action=pause]")
            expect(page.locator(".row")).to_contain_text("Paused")
            expect(page.locator(".sources")).to_have_count(0)
            page.click("[data-action=resume]")
            expect(page.locator(".row")).to_contain_text("Downloading")
            page.click("[data-tab=Files]")
            expect(page.locator("#inspect")).to_contain_text("Sample.iso")
            page.evaluate("renderStorage({label:'Local', total:0, free:null})")
            expect(page.locator("#disk")).to_contain_text("Unavailable")
            expect(page.get_by_role("meter")).to_have_count(0)
            page.evaluate("renderStorage({label:'NVMe', total:1024**4, free:768*1024**3})")
            expect(page.get_by_role("meter")).to_have_attribute("aria-valuenow", "25.0")
            expect(page.locator(".capacityValues b")).to_have_text(["256 GB", "768 GB", "1 TB"])
            assert page.locator(".capacityBar").evaluate(
                "el => Math.abs(el.firstChild.offsetWidth - el.offsetWidth / 4) < 1")
            page.screenshot(path=".local/desktop.png")
            # Include a seeding transfer for both the primary and secondary views.
            page.evaluate("items.push({...items[0],id:'other',status:'Seeding',progress:1});render()")
            expect(page.locator('.row progress[value="1"]')).to_have_css("accent-color", "rgb(190, 162, 255)")
            expect(page.locator('.row progress[value="0.5"]')).to_have_css("accent-color", "rgb(72, 243, 209)")
            for width in [1024, 768, 620, 430, 390, 360, 320]:
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
                assert page.locator("#disk").evaluate("el=>el.scrollWidth <= el.clientWidth"), width
                assert page.locator(".capacityBar").evaluate("""bar => {
                    const [used, free] = bar.children
                    const left = used.getBoundingClientRect(), right = free.getBoundingClientRect()
                    return left.right === right.left && right.right === bar.getBoundingClientRect().right
                        && right.height > 0 && Math.abs(right.width / bar.getBoundingClientRect().width - .75) < .001
                        && getComputedStyle(free).backgroundColor === 'rgb(190, 162, 255)'
                }"""), width
                assert page.locator("#filters button").count() == 3
                assert page.locator(".tools").bounding_box()["height"] <= 46
                expect(page.locator("#search")).to_be_hidden()
                expect(page.locator("#viewOptions")).to_be_hidden()
                assert page.locator("nav button,.tools button,.actions button,.tabs button,#add").evaluate_all(
                    "buttons => buttons.every(b => b.scrollWidth <= b.clientWidth && b.scrollHeight <= b.clientHeight)"
                ), width
                if width <= 620:
                    stats = page.locator(".mobileStats")
                    expect(stats.first).to_be_visible()
                    expect(stats.first).to_contain_text("2 / 31")
                    expect(stats.last).to_contain_text("Upload")
                    expect(stats.first).to_contain_text("2 peers")
                    expect(page.locator(".remaining")).to_be_visible()
                    assert stats.locator("small,strong").evaluate_all(
                        "nodes => nodes.every(n=>n.scrollWidth <= n.clientWidth)"
                    )
                if width == 390:
                    page.screenshot(path=".local/mobile.png", full_page=True)
                    assert page.locator("#add").bounding_box()["y"] < page.locator("#inspect").bounding_box()["y"]
                    page.click("#add")
                    page.set_input_files("#file", {"name":"test.torrent", "mimeType":"application/x-bittorrent", "buffer":torrent()})
                    expect(page.locator("#preview")).to_contain_text("Sample.iso")
                    expect(page.locator("#sourceFields")).to_be_hidden()
                    page.set_viewport_size({"width": 320, "height": 480})
                    page.click("#preview summary")
                    expect(page.locator("#start")).to_be_in_viewport(ratio=1)
                    page.locator("#modal").screenshot(path=".local/add-mobile.png")
                    page.click("#replaceSource")
                    expect(page.locator("#sourceFields")).to_be_visible()
                    expect(page.locator("#start")).to_be_disabled()
                    page.click("#close")
            page.evaluate("""showRemovals({cleanup_minutes:1,removals:[{id:1,name:"Sample.Movie & Test",time:1,minutes:1}]})""")
            expect(page.locator("#cleanupRule")).to_contain_text("60 seconds")
            notice = page.locator("#removals article")
            expect(notice).to_contain_text("60 seconds at zero bytes")
            expect(notice.locator("a")).to_have_attribute("href", "https://iptorrents.com/t?q=Sample%20Movie%20%26%20Test")
            notice.locator("button").click()
            expect(notice).to_have_count(0)
            page.click("[data-filter=Downloading] svg")
            expect(page.locator(".row")).to_have_count(1)
            page.click("#findTransfers")
            page.fill("#search", "no matches")
            expect(page.locator(".row")).to_have_count(0)
            page.keyboard.press("Escape")
            expect(page.locator(".row")).to_have_count(1)
            page.click("#options")
            page.select_option("#sort", "name")
            page.click("[data-filter=Completed]")
            expect(page.locator("#clearView")).to_contain_text("Completed (1)")
            expect(page.locator("#viewOptions")).to_be_hidden()
            expect(page.locator(".row")).to_have_count(1)
            expect(page.locator(".row")).to_contain_text("Seeding")
            page.click("[data-filter=All]")
            page.click("[data-page=Settings]")
            page.select_option("#accent", "purple")
            page.reload()
            expect(page.locator("html")).to_have_class("violet")
            expect(page.locator(".row")).to_be_visible()
            ticket = server[0].post("/api/v1/launch", files={"file": ("test.torrent", torrent())}).json()["ticket"]
            page.goto(url + "/#review=" + ticket)
            expect(page.locator("#preview")).to_contain_text("Sample.iso")
            assert page.url == url + "/"
            expect(page.locator("#start")).to_be_enabled()
            expect(page.locator(".contents")).to_be_hidden()
            page.click("#preview summary")
            expect(page.locator(".contents")).to_contain_text("Sample.iso")
            assert page.locator("#modal").evaluate("el => el.scrollWidth <= el.clientWidth")
            page.click("#close")
            page.goto(url + "/panel.html")
            expect(page.locator("#drop")).to_be_enabled()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.check("#paused")
            def drop(name):
                page.evaluate("""([name, bytes]) => {
                  const dataTransfer = new DataTransfer()
                  dataTransfer.items.add(new File([new Uint8Array(bytes)], name))
                  for (const type of ['dragover','drop']) {
                    const event = new DragEvent(type, {dataTransfer, bubbles:true, cancelable:true})
                    document.querySelector('#drop').dispatchEvent(event)
                    if (!event.defaultPrevented) throw Error('Unexpected browser navigation')
                  }
                }""", [name, list(torrent())])

            before = sum(method == "add" for method, _ in calls)
            drop("wrong.txt")
            expect(page.locator("#message")).to_contain_text("one nonempty")
            drop("sample.torrent")
            expect(page.locator("#message")).to_contain_text("Added Sample.iso")
            expect(page.locator("#drop")).to_be_enabled()
            submitted = [body for method, body in calls if method == "add"]
            assert len(submitted) == before + 1
            assert torrent() in submitted[-1]
            assert b'name="stopped"\r\n\r\ntrue' in submitted[-1]
            drop("sample.torrent")
            expect(page.locator("#message")).to_contain_text("already submitted")
            page.uncheck("#paused")
            expect(page.locator("#drop")).to_contain_text("to start")
            page.set_input_files("#file", {"name":"second.torrent", "mimeType":"application/x-bittorrent", "buffer":torrent("second.iso")})
            expect(page.locator("#message")).to_contain_text("Added second.iso")
            submitted = [body for method, body in calls if method == "add"]
            assert len(submitted) == before + 2
            assert b'name="stopped"\r\n\r\nfalse' in submitted[-1]
            page.screenshot(path=".local/panel.png")
            page.evaluate("sessionStorage.clear()")
            page.reload()
            expect(page.locator("#login")).to_be_visible()
            page.fill("#key", manage.issue("panel-reader", "read"))
            page.click("#login button")
            expect(page.locator("#message")).to_contain_text("Read-only")
            expect(page.locator("#controls")).to_be_hidden()
            # Exercise the cross-origin Launchpad handoff with a synthetic sender.
            sender = browser.new_context().new_page()
            sender.route("http://launchpad/**", lambda route: route.fulfill(
                content_type="text/html", body="""<button>Drop</button><script>
                let target
                document.querySelector('button').onclick = () => target = open('""" + url + """/#drop')
                onmessage = event => {
                  if (event.source !== target || event.data !== 'downlink:ready') return
                  const file = new File([new Uint8Array(""" + json.dumps(list(torrent())) + """)], 'sample.torrent')
                  target.postMessage({type:'launchpad:torrent', file}, event.origin)
                }
                </script>"""))
            sender.goto("http://launchpad/")
            with sender.expect_popup() as popup:
                sender.click("button")
            review = popup.value
            review.fill("#secret", key)
            review.click("#unlock button")
            expect(review.locator("#preview")).to_contain_text("Sample.iso")
            review.click("#close")
            assert sum(method == "add" for method, _ in calls) == before + 2
            review.click(".row[data-key='" + KEY + "']")
            review.set_viewport_size({"width": 320, "height": 568})
            review.click("[data-action=delete]")
            expect(review.locator("#confirmDelete")).to_be_in_viewport(ratio=1)
            review.click("#confirmDelete")
            expect(review.locator("#deleteDialog")).to_be_hidden()
            expect(review.locator("#inspect")).to_be_hidden()
            deletes = [parse_qs(body.decode()) for path, body in calls if path == "delete"]
            assert deletes == [{"hashes": [KEY], "deleteFiles": ["true"]}]
            monkeypatch.setattr(devices, "network", True)
            monkeypatch.setattr(devices, "identify", lambda request: "adapter-a")
            page.evaluate("sessionStorage.clear()")
            page.goto(url)
            page.fill("#secret", key)
            page.click("#unlock button")
            page.click("[data-page=Settings]")
            page.fill("#deviceName", "Office")
            page.click("#approveDevice button")
            expect(page.locator("#deviceName")).to_be_hidden()
            expect(page.locator("#deviceList")).to_be_empty()
            stored = browser.new_context().new_page()
            stored.goto(url)
            stored.evaluate("value=>localStorage.keyToken=value", key)
            stored.reload()
            expect(stored.locator("#add")).to_be_visible()
            expect(stored.locator("#add")).to_be_enabled()
            assert stored.evaluate("!localStorage.keyToken && !sessionStorage.keyToken")
            clean = browser.new_context().new_page()
            clean.goto(url + "/#add")
            expect(clean.locator("#modal")).to_be_visible()
            assert clean.evaluate("!localStorage.keyToken && !sessionStorage.keyToken")
            clean.goto(url + "/panel.html")
            expect(clean.locator("#drop")).to_be_enabled()
            assert clean.evaluate("!localStorage.keyToken && !sessionStorage.keyToken")
            assert not errors
            browser.close()
    finally:
        host.should_exit = True
        thread.join(5)


def test_launcher(server):
    client, calls, _ = server
    headers = {"Authorization": "Bearer " + manage.issue("launcher", "launch")}
    assert client.get("/api/v1/transfers", headers=headers).status_code == 403
    files = {"file": ("test.torrent", torrent())}
    data = client.post("/api/v1/launch", headers=headers, files=files).json()
    assert list(data) == ["ticket"] and not calls
    assert client.post("/api/v1/preview", data=data).json()["name"] == "Sample.iso"
    assert client.post("/api/v1/transfers", data=dict(data, destination="Local")).status_code == 202
    assert client.post("/api/v1/preview", data=data).status_code == 410
    link = client.post("/api/v1/launch", data={"magnet": MAGNET, "quick": True}).json()
    assert "ticket" in link
    assert client.post("/api/v1/launch/cancel", data=link).is_success
    assert client.post("/api/v1/preview", data=link).status_code == 410
    assert client.post("/api/v1/launch", files=files, data={"quick": True}).status_code == 409


def test_quick_file(server, tmp_path):
    client, calls, _ = server
    result = client.post("/api/v1/launch", files={"file": ("sample.torrent", torrent())}, data={"quick": True})
    assert "id" in result.json()
    assert str(tmp_path).encode() in calls[-1][1]


def test_peer_snapshot_failure(server):
    client, calls, _ = server
    assert client.post("/api/v1/transfers", data={"destination": "Local", "magnet": MAGNET}).is_success
    request = app.engine.request
    with patch.object(app.engine, "request", side_effect=lambda path: {} if "torrentPeers" in path else request(path)):
        item = client.get("/api/v1/transfers").json()["items"][0]
    assert item["active_peers"] is None and item["total_seeds"] == 31
    assert app.engine.sources(dict(status="Downloading", seeds=0, peers=0, download=0)) == {
        "active_peers": 0, "active_seeds": 0}

def test_approved_network(server, monkeypatch, tmp_path):
    from starlette.requests import Request
    client, _, token = server
    settings = tmp_path / "device-access.json"
    assert devices.load(settings) is None
    settings.write_text('{"enabled":true,"server_interface":"0.0.0.0/0","gateway":"10.1.2.1"}')
    assert devices.load(settings) is None
    settings.write_text('{"enabled":true,"server_interface":"10.1.2.3/24","gateway":"10.1.2.1","approve_server":true}')
    monkeypatch.setattr(devices, "network", devices.load(settings))
    monkeypatch.setattr(devices, "adapter", lambda ip, source: b"adapter" if str(ip) == "10.1.2.8" else None)
    def identify(ip, host="127.0.0.1", origin="http://downlink"):
        fields = {"host": "downlink", "x-forwarded-for": ip, "x-forwarded-host": "downlink",
                  "x-forwarded-proto": "http", "origin": origin}
        return devices.identify(Request({"type": "http", "client": (host, 9000),
                                         "headers": [(k.encode(), v.encode()) for k, v in fields.items()]}))
    assert identify("127.0.0.1") == identify("10.1.2.3") == "server"
    assert identify("10.1.2.8") and not identify("10.1.2.9")
    with monkeypatch.context() as lan:
        config = json.loads(settings.read_text())
        config["allow_subnet"] = True
        settings.write_text(json.dumps(config))
        lan.setattr(devices, "network", devices.load(settings))
        assert devices.approved(identify("10.1.2.9"))
        assert identify("10.1.2.9") == "lan"
        for ip in ("10.1.3.9", "10.1.2.1", "10.1.2.0", "10.1.2.255", "8.8.8.8", "10.1.2.9, 127.0.0.1"):
            assert identify(ip) is None
        assert identify("10.1.2.9", origin="http://other.invalid") is None
        assert identify("10.1.2.9", host="10.1.2.9") is None
        lan.setattr(devices, "identify", lambda request: "lan")
        with TestClient(app.app, headers={"X-Downlink-Device": "lan"}) as browser:
            assert browser.get("/api/v1/health").json()["lan"]
            assert browser.get("/api/v1/devices").status_code == 403
            assert browser.post("/api/v1/preview", data={"magnet": MAGNET}).is_success
    assert not identify("127.0.0.1", host="10.1.2.8")
    assert not identify("127.0.0.1", origin="http://untrusted.invalid")
    for ip in ("", "10.1.2.1", "10.1.2.8, 127.0.0.1", "8.8.8.8"):
        assert identify(ip) is None

    device = identify("10.1.2.8")
    monkeypatch.setattr(devices, "identify", lambda request: device)
    auth = {"Authorization": "Bearer " + token}
    client.headers.pop("authorization")
    client.headers["X-Downlink-Device"] = "1"
    health = "/api/v1/health"
    root = "/api/v1/devices"
    assert client.get(health).status_code == 401
    assert client.post(root + "/approve", data={"label": "Phone"}, headers=auth).is_success
    assert client.get(health).json()["device"]
    assert client.get(root).status_code == 403
    assert client.get(health, headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.get(health, headers={"Authorization": "Bearer " + manage.issue("limited", "read")}).json()["scope"] == "read"
    assert client.post(root + "/approve", data={"label": "Self"}).status_code == 403
    item = client.get(root, headers=auth).json()[0]
    assert client.post(root + "/" + str(item["id"]) + "/revoke", headers=auth).is_success
    assert client.get(health).status_code == 401
    devices.enroll(device, token, "Phone")
    assert client.post(root + "/forget").is_success
    assert client.get(health).status_code == 401
    devices.enroll(device, token, "Phone")
    manage.query("DELETE FROM keys WHERE name='tests'")
    assert client.get(health).status_code == 401


def test_cleanup(server, tmp_path):
    from unittest.mock import Mock
    client, _, _ = server
    engine = Mock()
    now = int(time.time())
    info = dict(id=KEY, name="New.iso")
    row = dict(state="stalledDL", downloaded=0, completed=0, progress=0, dlspeed=0, num_seeds=0,
               num_leechs=0, name=info["name"], added_on=now, save_path=str(tmp_path),
               content_path=str(tmp_path / info["name"]))
    engine.cleanup_snapshot.return_value = {KEY: row}
    watcher = cleanup.Watcher(1)
    watcher.check(engine, 0)
    engine.cleanup_snapshot.assert_not_called()
    cleanup.enroll(info, str(tmp_path), "", now)
    for t in range(0, 60, cleanup.POLL):
        watcher.check(engine, t)
    watcher.check(engine, 59)
    engine.action.assert_not_called()
    engine.cleanup_snapshot.side_effect = [{KEY: row}, {KEY: row}, {}]
    watcher.check(engine, 60)
    engine.action.assert_called_once_with(KEY, "delete")
    alert = client.get("/api/v1/transfers").json()["removals"][0]
    assert alert["name"] == info["name"]
    assert client.post(f"/api/v1/removals/{alert['id']}/dismiss").is_success
    assert not client.get("/api/v1/transfers").json()["removals"]
    assert "Auto-removed" in client.get("/api/v1/history").json()[0]["action"]


@pytest.mark.parametrize("override", [
    {"state": "stoppedDL"}, {"state": "queuedDL"}, {"state": "checkingDL"},
    {"state": "uploading"}, {"state": "pausedDL"}, {"state": "moving"}, {"downloaded": 1},
    {"progress": .1}, {"completed": 100}, {"dlspeed": 1}, {"added_on": 1},
    {"save_path": "other"}, {"state": "error"},
])
def test_cleanup_protections(server, tmp_path, override):
    from unittest.mock import Mock
    now = int(time.time())
    info = dict(id=KEY, name="New.iso")
    cleanup.enroll(info, str(tmp_path), "", now)
    row = dict(state="stalledDL", downloaded=0, completed=0, progress=0, dlspeed=0, num_seeds=0,
               num_leechs=0, name=info["name"], added_on=now, save_path=str(tmp_path),
               content_path=str(tmp_path / info["name"]))
    engine = Mock()
    engine.cleanup_snapshot.return_value = {KEY: row}
    watcher = cleanup.Watcher(1)
    for t in (0, 30, 60):
        watcher.check(engine, t)
    for t in range(90, 150, cleanup.POLL):
        watcher.check(engine, t)
    engine.cleanup_snapshot.side_effect = [{KEY: row}, {KEY: dict(row, **override)}]
    watcher.check(engine, 150)
    engine.action.assert_not_called()


@pytest.mark.parametrize("state", ["stalledDL", "downloading", "forcedDL", "metaDL", "forcedMetaDL"])
def test_cleanup_recovers_zero_byte_jobs(server, tmp_path, state):
    from unittest.mock import Mock
    engine = Mock()
    row = dict(state=state, name="Existing", added_on=123, save_path=str(tmp_path),
               content_path=str(tmp_path / "Existing"), num_seeds=3, num_leechs=1,
               downloaded=0, completed=0, progress=0, dlspeed=0)
    rows = {KEY: row, "outside": dict(row, save_path=str(tmp_path.parent)),
            "partial": dict(row, downloaded=1), "paused": dict(row, state="stoppedDL")}
    engine.cleanup_snapshot.return_value = rows
    watcher = cleanup.Watcher(1, [tmp_path])
    for t in range(0, 30, cleanup.POLL):
        watcher.check(engine, t)
    row["dlspeed"] = 100
    watcher.check(engine, 30)
    row["dlspeed"] = 0
    for t in range(33, 93, cleanup.POLL):
        watcher.check(engine, t)
    engine.action.assert_not_called()
    engine.cleanup_snapshot.side_effect = [rows, rows, {}]
    watcher.check(engine, 93)
    engine.action.assert_called_once_with(KEY, "remove")
    assert not manage.query("SELECT hash FROM unstarted")
    assert manage.query("SELECT name FROM removals") == [{"name": "Existing"}]


def test_cleanup_settings(tmp_path):
    path = tmp_path / "cleanup.json"
    assert cleanup.load_minutes(path) == 0
    for value in (0, -1, True, "5", 10081):
        path.write_text(json.dumps(dict(enabled=True, minutes_without_sources=value)))
        assert cleanup.load_minutes(path) == 0
    path.write_text(json.dumps(dict(enabled=True, minutes_without_sources=60)))
    assert cleanup.load_minutes(path) == 60
    (tmp_path / "existing").touch()
    assert not cleanup.new_target(tmp_path, {"name": "existing"}, "")


def test_cleanup_enrollment(server, monkeypatch):
    client, _, _ = server
    monkeypatch.setattr(app, "cleanup_minutes", 60)
    files = {"file": ("sample.torrent", torrent())}
    response = client.post("/api/v1/transfers", data={"destination": "Local"}, files=files)
    key = response.json()["id"]
    assert manage.query("SELECT hash FROM unstarted") == [{"hash": key}]
    assert client.post("/api/v1/transfers/" + key + "/actions/pause").is_success
    assert not manage.query("SELECT hash FROM unstarted")


def test_private_trace(server, tmp_path):
    import diagnostics as diag
    client, _, token = server
    response = client.post("/api/v1/transfers", data={"destination": "Local"},
                           files={"file": ("private.torrent", torrent("sensitive.iso"))},
                           headers={"X-Downlink-UI": "script"})
    assert response.status_code == 202
    job = response.json()["id"]
    client.get("/api/v1/transfers")
    client.get("/api/v1/transfers/private?secret=private")
    client.get("/api/v1/health", headers={"Authorization": "Bearer private"})
    diag.close()
    root = tmp_path / "diagnostics"
    rows = list(diag.records(root))
    events = [r["event"] for r in rows if r.get("trace") == response.headers["x-request-id"]]
    assert {"http.start", "auth.key", "storage.check", "transfer.preview", "engine.start",
            "transfer.accepted", "http.end", "ui.script"} <= set(events)
    assert len({r["job"] for r in rows if "job" in r}) == 1
    raw = (root / "events-0.jsonl").read_text()
    for secret in (token, job, "private", "sensitive.iso", "passkey", str(tmp_path)):
        assert secret not in raw
