# Windows setup

Use a dedicated, non-administrator Windows account with access to the intended download locations. Keep existing clients, profiles, ports and transfer directories separate. Downlink manages every transfer visible to its configured engine.

## Install

From this checkout in PowerShell with Python 3.12 available, run

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py issue desktop --write
~~~

Save the displayed key in a password manager. A named key is shown only once. The web application also starts without an engine and reports the missing configuration.

## Connect an engine

1. Set up a separate qBittorrent 5.x instance from the official distribution. Check the exact version against your tracker's approved list first. Keep its peer and WebUI ports distinct from existing services and port 8798. Enable WebUI authentication on 127.0.0.1 with a unique password. Leave local authentication bypass off. Avoid automatic moves, deletion, completion scripts and seeding limits in the engine.
2. Create the desired folders yourself. Verify both processes have access, including network share permissions. Use absolute local or UNC paths. Keep active files local where practical.
3. Run the following commands. Enter the local WebUI port, credentials and a label and path for each destination. Enter your preferred destination first. A blank label finishes the list. Reconfiguration replaces the entire list.

~~~powershell
.\.venv\Scripts\python.exe manage.py configure
.\Start-Downlink.ps1
~~~

Open http://127.0.0.1:8798/ and paste the Downlink key. Trust this browser saves the key in local storage. Otherwise it lives in session storage. Use only a trusted profile. Disconnect clears browser storage for this key but does not revoke it.

First test with a small, legal, non-private torrent added paused. Verify the selected path and stopped state in the engine, then resume. Check progress, pause, restart Downlink and confirm the same transfer remains visible. Test Delete only on disposable data. It requests deletion of the torrent and its downloaded files. If a submission times out, inspect the engine before retrying.

## Keys and recovery

If using a [portable qBittorrent profile](https://github.com/qbittorrent/wiki/blob/master/How-to-use-portable-mode.md), keep the executable and its adjacent profile directory together, outside the repository. Include the profile in protected backups. A Windows boot task can launch the executable with its containing directory as the working directory and a limited account. The dashboard and engine are independent processes. Start the engine first when troubleshooting. After a dashboard restart the browser reconnects automatically.

For private tracker use, confirm the exact client and version with the tracker before submission. Disabling DHT, local discovery and peer exchange limits peer discovery for public magnets without trackers. Check the engine's discovery settings if metadata never arrives.

~~~powershell
.\.venv\Scripts\python.exe manage.py list
.\.venv\Scripts\python.exe manage.py issue dashboard
.\.venv\Scripts\python.exe manage.py revoke dashboard
~~~

The default state directory is %LOCALAPPDATA%\Downlink. Override with DOWNLINK_HOME outside the checkout. Restrict access to the service account. config.json holds the WebUI password in plaintext. state.sqlite stores key hashes and action history. Stop Downlink before copying these files to a protected backup. To restore, stop the process, restore both files and restart under the same account. Restoring an older key database may restore revoked keys. Back up the engine profile and payloads separately.

The launcher runs in the foreground. Stop with Ctrl+C. No service, automatic startup, firewall, DNS or proxy changes are made. LAN and phone access require separate deployment. Keep the WebUI on loopback. Plan a private HTTPS reverse proxy with authentication, SSE buffering disabled and a matching allowed host. Avoid sending keys over plain LAN HTTP. A manifest is included. Installation and sharing on mobile have not been verified.

## Development

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
~~~

The browser test requires Microsoft Edge. It runs a temporary loopback server, uses a mock engine and writes screenshots under .local. No live downloads are necessary.

## Start at Windows boot

Stop the foreground launcher first. Run .\Install-Startup.ps1 once in elevated Windows PowerShell under the account used for setup. This registers and starts the limited Downlink Dashboard task with a boot trigger, no runtime limit and one-minute crash retries. S4U avoids storing a password and does not provide network credentials for UNC shares. Use local storage with this mode.

Check with Get-ScheduledTask -TaskName 'Downlink Dashboard'. Restart with Stop-ScheduledTask followed by Start-ScheduledTask using the same task name after configuration or code changes. Remove with Stop-ScheduledTask and Unregister-ScheduledTask. The installer leaves DNS and the reverse proxy separate. Both downlink and downlink.home.arpa are accepted hostnames.

## Optional Windows file and magnet handler

On the dashboard host, confirm that http://downlink/ opens your dashboard and the API listens on loopback port 8798. Use the default Downlink data directory. Run `.\windows\Install-Launcher.ps1` as your Windows account. Supply `-LucentPath` with the full path to Lucent's executable to prefer it over your default browser. The installer compiles with the Windows .NET Framework compiler and protects the launcher credential with current-user DPAPI.

In Windows Default apps, choose Downlink for .torrent and MAGNET. Double-click a local v1 torrent file or follow a BTIH magnet to review it. Sign in with write access if prompted. Open **Downlink Settings** from Start to enable instant starts for files in the first configured destination. Magnets always require review. If a review expires, open the source again.

To uninstall, select a different default for both types first, then run `.\windows\Install-Launcher.ps1 -Remove`. This revokes the launcher key and removes the launcher and its registrations. Browser and quick-start preferences remain. The installer leaves protected Windows user choices alone.

## Optional approved devices on a private Windows LAN

For automatic access across the configured home subnet, explicitly set `allow_subnet` to true alongside `enabled` and restart the dashboard. This includes guest devices with full transfer and file deletion rights. The local proxy must replace incoming forwarding headers and allow only the intended subnet. Both HTTP and HTTPS home routes are supported. The server itself still requires `approve_server`. Set `allow_subnet` to false to restore individual approvals. Existing read-only API credentials retain their scope.

This mode is off by default. Use it only on a trusted, directly connected private IPv4 LAN. Everyone sharing a recognized network adapter can control transfers, including in a private window. An adapter address can be spoofed. HTTP does not encrypt keys or traffic. Avoid shared gateways, proxy ARP, routed networks, port forwarding and tunnels. Use separate authenticated access on untrusted networks.

Copy [device-access.example.json](device-access.example.json) to %LOCALAPPDATA%\Downlink\device-access.json (or DOWNLINK_HOME). Set server_interface to the Windows LAN IPv4 address with its network prefix and gateway to the router IPv4 address. Set enabled to true. Set approve_server to true only to allow automatic write access on the dashboard computer. Restart the dashboard after edits. Missing or invalid configuration disables automatic access. Keep Uvicorn on 127.0.0.1 with --no-proxy-headers. Use one local Caddy hop on the two supported HTTP hostnames with default forwarding headers, no trusted upstream proxies and a LAN-only client restriction. Direct port access still requires a key.

On a new computer, open the dashboard via its home hostname. Sign in with a write key, go to Settings, name the device and choose Approve this device. Browser trust is optional. The dashboard clears the key from the enrolling browser and stores approval on the server in state.sqlite. Changing adapters or rotating a private Wi-Fi address requires another approval. Browser upgrades and DHCP renewals on the same adapter do not. The dashboard and panel use this access on new profiles. An explicit read-only key stays read-only.

Manage device names and revoke approvals under Settings on the approved Windows server or with a write key. Forget this device removes the current LAN approval. Disconnect browser only opts that profile out of automatic sign-in. Select Use approved device to reconnect. Revoking the original write key also invalidates its approvals. Removing an approval does not revoke other saved API keys. Back up device-access.json with state.sqlite and config.json. To disable all automatic access, set enabled to false and restart the dashboard.

## Automatic cleanup for zero-byte downloads

Copy cleanup.example.json to cleanup.json in the Downlink state directory. Set enabled to true and minutes_without_sources to an integer from 1 to 10080. Use 1 for 60 seconds. Restart the dashboard after edits. Missing or invalid settings disable cleanup. The watcher includes existing downloads in configured destinations. The dashboard checks every 3 seconds even when no browser is open. A restart starts a fresh observation interval.

The timer runs only while a download or metadata request has zero progress, zero completed and downloaded bytes, and zero download speed. Connected peers and tracker status do not delay cleanup. Paused, queued, checking, errored and seeding transfers are excluded. A resumed download gets a fresh interval. Downlink checks again immediately before cancellation. It requests file deletion through qBittorrent only for a new submission with a verified, previously absent and unshared target. Recovered entries are canceled with files preserved.

The Transfers view shows up to five outstanding notices. Dismissal applies across devices. History retains the action among the latest 500 entries. Search IPTorrents opens an external search with the title only when clicked. The original torrent file in the browser's Downloads folder is untouched.
