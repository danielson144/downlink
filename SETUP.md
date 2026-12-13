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

First test with a small, legal, non-private torrent added paused. Verify the selected path and stopped state in the engine, then resume. Check progress, pause, restart Downlink and confirm the same transfer remains visible. Verify removal retains the files. If a submission times out, inspect the engine before retrying.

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
