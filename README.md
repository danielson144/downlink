# Downlink

For local troubleshooting, see [Diagnostics](DIAGNOSTICS.md). Run ` .\.venv\Scripts\python.exe diagnostics.py issues` from the server checkout to review recent failures.

A self-hosted Windows transfer manager with a responsive web UI and an independent REST API. qBittorrent handles downloads and seeding. Downlink runs on loopback by default.

## First working release

Follow [Setup](SETUP.md) to configure a dedicated engine and authorized folders, issue a key and launch the app. Open [Downlink locally](http://127.0.0.1:8798/). Choose **Add torrent**, preview a v1 file or paste a BTIH magnet, choose a destination and submit. Add paused to set file priorities before resuming.

The dashboard streams transfer progress and speeds, filters and sorts the queue, and shows local seeding metrics, storage and recent Downlink actions. You can pause, resume, recheck and delete a transfer and its downloaded files after confirmation. The separate API remove action keeps the files.

This is an early build. Local integration tests with qBittorrent 5.3.1 verified authenticated access, paused submission, duplicate rejection, file rechecking, resume, pause and removal with data retained. These checks used private trackerless test files. External transfers and tracker compatibility remain unverified. Check your tracker's current client rules independently. Local statistics cannot establish tracker credit.

## Project guides

- [Setup, maintenance and tests](SETUP.md)
- [Architecture and limitations](ARCHITECTURE.md)
- [API](API.md) and [integration contract](INTEGRATIONS.md)
- [Launchpad](LAUNCHPAD_HANDOFF.md) and [Lucent](LUCENT_HANDOFF.md)
- [Changes](CHANGELOG.md)

## Roadmap

Next priorities are live engine verification, more granular permissions, multi-file intake, folder browsing under approved roots, preflight file selection, verified relocation and reassociation, and low-space protection. Later work includes private HTTPS deployment, background recovery, notifications, tracker goals, bulk management, scheduled limits, backups and optional automation.
