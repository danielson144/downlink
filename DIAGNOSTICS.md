# Troubleshooting Downlink

On the Windows server, start in the Downlink project directory. The recorder writes to
`%LOCALAPPDATA%\Downlink\diagnostics` under the dashboard account. DOWNLINK_HOME overrides
the state directory. There is no HTTP log viewer or upload service.

## Find an incident

Run these PowerShell commands locally. Output uses UTC. Start with the time of the problem and
inspect warnings and errors. Use the trace from the response X-Request-ID header or an event.
Follow its job ID across requests and cleanup scans within the same run.

~~~powershell
.\.venv\Scripts\python.exe diagnostics.py issues --last 20
.\.venv\Scripts\python.exe diagnostics.py recent --last 100
.\.venv\Scripts\python.exe diagnostics.py recent --id 0123456789abcdef
.\.venv\Scripts\python.exe diagnostics.py export --id 0123456789abcdef
~~~

For example, follow transfer.submit → engine.write → transfer.accepted. For a stalled job,
cleanup.start begins its timer. A gap, progress, changed identity or a reset explains why
the timer stopped or restarted. cleanup.remove preserves files. cleanup.delete requests
file deletion. cleanup.confirmed confirms the queue entry disappeared, without checking disk.
Look for cleanup.unconfirmed before assuming a failed request had no effect.

A run ID changes at startup. Job IDs are keyed per run. Check service.heartbeat each minute
and log.dropped or log.recovered for gaps. An abrupt stop can lose queued events and leave
no service.stop. If storage remains unavailable there may be no log at all. Check the
dashboard task and folder permissions. Durations use milliseconds, elapsed and retry delays
use seconds except engine.retry which counts attempts. Routine engine reads, DB calls,
snapshots and scans summarize each minute with count and maximum duration. UI errors send
only a category with the next API request and may be absent when the browser is offline.

## Controls

~~~powershell
.\.venv\Scripts\python.exe diagnostics.py verbose
.\.venv\Scripts\python.exe diagnostics.py export | Set-Content -Encoding utf8 "$env:TEMP\downlink-report.jsonl"
.\.venv\Scripts\python.exe diagnostics.py clear
~~~

Verbose mode expands routine events for five minutes. Clear removes the recorder files
and resumes recording. Both commands request action from the running dashboard within a
few seconds. Export filters the schema again. Review any report before sharing it.
Exports, the separate transfer history and qBittorrent logs are outside recorder retention.
Never include the database, configuration, launch URLs or original filenames in a report.

Edit diagnostics.json in the state directory and restart the dashboard. The default is
enabled with five files of 4 MiB each, newest first starting at events-0.jsonl. Set enabled
to false to stop recording. files accepts 1–10 and file_mib accepts 1–16. Missing values
use defaults. Invalid configuration falls back to defaults and records a warning.
The worker flushes every half second with room for 2,048 normal events and 256 warnings
or errors. A full queue discards events instead of waiting for disk. Logs stay local.
