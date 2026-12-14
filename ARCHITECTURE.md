# Architecture

A single Uvicorn process serves the static client and FastAPI routes. SQLite holds local key hashes and action history. The browser stores appearance, sort preference and its access key. No third-party scripts or analytics are loaded.

- manage.py owns local configuration and key management.
- app.py handles authorization, destination availability, duplicate suppression, mutation history and event delivery. A process lock serializes additions. Run one worker.
- engine.py adapts the [qBittorrent 5 WebUI](https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-%28qBittorrent-5.0%29) and allowlists response fields. The adapter authenticates on loopback and retries expired sessions. Replace its methods to change engines.
- metadata.py validates a conservative subset of canonical v1 torrents and BTIH magnets. Hybrid, v2, alternate filename fields and unsupported encodings may be rejected. The engine ultimately interprets metadata. Run it under a restricted account.
- web/ uses native browser APIs. Each active SSE connection samples the engine every two seconds, suppresses identical snapshots and backs off on failure. Storage refreshes every 30 seconds. History records requested actions, not engine completion events.

## Boundaries

The engine owns all payloads and resume state. Downlink passes an explicit configured save path, disables automatic torrent management on submission and requests file deletion only for a confirmed single-transfer delete or the opt-in unstarted download rule. The dashboard lifespan worker tracks new submissions in SQLite and keeps consecutive observations in memory. It checks current free space for known sizes without reserving it. Magnet sizes are unknown before metadata arrives. Storage may change after checking. A failed or delayed engine response can leave the result uncertain. The in-memory duplicate guard lasts 30 seconds in addition to checking the engine list.

The initial implementation targets a small trusted installation. Keys are powerful, especially write keys. Restrict the engine account and WebUI. Local history and paths can reveal private data. The browser does not receive raw tracker records. Separate service startup, rate limiting, protected secret storage, shared event sampling, automated recovery and production deployment are future work.
