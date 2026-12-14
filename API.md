# Downlink REST v1

All examples use the base /api/v1. Send Authorization: Bearer <key> on each request. GET routes accept either scope. POST routes require write access. The generated schema is available at /api/v1/openapi.json.

| Method | Path | Contract |
| --- | --- | --- |
| GET | /health | configured and scope. Use /transfers to check engine reachability. |
| GET | /storage | Ordered array of label, free and total in bytes. Write keys also receive the configured folder path in `path`. The first entry is the default. Null space means unavailable. |
| GET | /transfers | items, download, upload, downloaded and uploaded. Rates are bytes per second. cleanup_minutes is zero when disabled. removals contains up to five notices with id, name, time and minutes. |
| GET | /transfers/{id} | Transfer fields plus files with index, name, size, progress and priority. |
| POST | /removals/{id}/dismiss | Dismiss an automatic removal notice. History is unchanged. |
| GET | /history | Latest 500 Downlink actions with name, action and Unix time. |
| GET | /events | Authenticated SSE. Each data event replaces the transfer snapshot or reports detail. |
| POST | /preview | Multipart file or form magnet. Returns id, name, size and files. Magnet size is null. |
| POST | /transfers | Same input plus destination label and optional paused boolean. Returns 202 and id. |
| POST | /transfers/{id}/actions/{action} | pause, resume, recheck, remove or delete. Both remove and delete require ?confirm=true. Remove keeps files. Delete asks qBittorrent to delete the downloaded data, including partial files. |
| POST | /transfers/{id}/files/{index}?value=6 | Set priority. 0 skips, 1 normal, 6 high, 7 maximum. |

Transfers carry id, name, status, progress (0–1), size, download, upload, eta (seconds or null), ratio, seeds, peers, seconds (seeding), category, tags, downloaded, uploaded, added, completed and destination. Timestamps are Unix seconds. Ratio and time are local engine measurements.

Transfer snapshots include connected seeders in `seeds` and the reported swarm count in `total_seeds` (null if unknown). Downloading items include `active_peers` for all peers sending payload data and `active_seeds` for the complete sources among them. Both are null when peer statistics are unavailable.

POST requests require a Content-Length up to 5 MiB including multipart overhead. Use an empty body for actions. Errors contain detail. Handle 401 invalid key, 403 insufficient scope, 404 unknown transfer or file, 409 duplicate, storage or confirmation conflict, 413 request size, 422 invalid input and 503 unavailable engine. Check the transfer list after ambiguous failures.

See [Integrations](INTEGRATIONS.md) for examples.

## Windows handoff

POST `/api/v1/launch` accepts a file or magnet with a launcher or write key. A launcher key can only call this route. With a file and `quick=true`, the route submits to the first configured destination and returns the transfer ID. Otherwise it returns a random review ticket valid for ten minutes in the current server process. Up to 16 unexpired reviews may be pending.

Use a write key and the form field `ticket` instead of a file or magnet for preview and submission. Submission consumes the ticket before contacting the engine. POST `/api/v1/launch/cancel` with the same field to discard a review. The browser receives only a ticket or transfer ID in the URL fragment.

## Browser device access

When explicitly enabled, a same-origin browser may send X-Downlink-Device: 1 without Authorization. This header requests a server-side adapter lookup and grants no access by itself. Explicit bearer credentials take precedence. See [Setup](SETUP.md) for proxy requirements and limitations.

POST /devices/approve with form field label requires a write key on the target LAN adapter. GET /devices and POST /devices/{id}/revoke require the approved server or a write key. POST /devices/forget removes the current LAN device approval. Routes use the usual /api/v1 prefix.
