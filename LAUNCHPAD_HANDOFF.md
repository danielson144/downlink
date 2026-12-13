# Launchpad handoff

The current widget replaces Deluge in the same grid position. It reads transfers and storage through Launchpad's server-side sample cache every 10 seconds by default. Open Downlink, Add torrent (/#add) and individual transfer links use the visitor's separate Downlink login. Launchpad has no write key. Inline control and SSE proxying remain optional future work.

Use [the integration contract](INTEGRATIONS.md) for authentication, request examples, reconnects, deep links and deployment, and [API.md](API.md) for response fields.

Keep the named key in the dashboard backend. Default to read access. Proxy GET /api/v1/events to authorized viewers, filter items by Downloading, and render count, name, progress, rates and ETA. Use GET /api/v1/storage for space and GET /api/v1/health for configuration. Show offline on an engine error. Link the title to the configured origin and rows to /#<id>.

With explicit write access, send an empty POST to /api/v1/transfers/{id}/actions/pause or /resume and expect {"id":"<id>"}. For quick add and drop, preview one file at a time and require a valid destination. Follow the submission example in INTEGRATIONS.md. Show errors inline. Preserve the existing widget until independently tested.

## Codex prompt for isolated development

Use DevKit for this project. Read Downlink's INTEGRATIONS.md, API.md and LAUNCHPAD_HANDOFF.md. Build an opt-in dashboard widget using a server-side Downlink credential and configurable origin. Test offline, read-only, live updates, deep links, pause, resume and duplicate submissions with fixtures. Leave existing integrations enabled until live validation and explicit cutover.
