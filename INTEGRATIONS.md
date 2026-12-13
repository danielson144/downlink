# Integration contract

Launchpad uses a dedicated read-only key on the server. Open /#add in a new tab to show the authenticated Add torrent dialog. This link never submits a transfer. A write key and available storage are required. Open /#<id> for an individual transfer.

For drag-and-drop, Launchpad opens /#drop and waits for downlink:ready from that tab and the configured Downlink origin. It sends a single File in a launchpad:torrent message to that exact origin. Downlink accepts the message only from the opening Launchpad window, replies downlink:received and detaches the opener. The acknowledgement means the file reached the review tab. Submission requires an authenticated user to confirm in Downlink.

This file is authoritative for external clients. Use the [v1 API](API.md) and a configurable private Downlink origin. Never connect integrations to the engine. The development origin is http://127.0.0.1:8798 on the server only. Configure private HTTPS access before connecting other devices.

Issue a separate named key per client using manage.py issue NAME for read access or append --write for management. Revoke with manage.py revoke NAME. Store credentials in server-side or OS-protected storage. Never put a key in a URL or send tracker cookies. Cross-origin browser access is disabled. Use a trusted backend or privileged native client.

~~~http
GET /api/v1/transfers HTTP/1.1
Authorization: Bearer <key>
~~~

Example empty response

~~~json
{"items":[],"download":0,"upload":0,"downloaded":0,"uploaded":0}
~~~

Example submission with an illustrative destination and hash

~~~http
POST /api/v1/transfers HTTP/1.1
Authorization: Bearer <write-key>
Content-Type: application/x-www-form-urlencoded

destination=Local&paused=true&magnet=magnet%3A%3Fxt%3Durn%3Abtih%3Aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
~~~

Let your HTTP library set Content-Length. Expect 202 with {"id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}. Confirm visibility via GET /api/v1/transfers/{id}. Open the UI at /#<id> using a separate browser login. For files send multipart form data with file, destination and paused. Never send both sources. Fetch /storage to discover valid destination labels.

Read /events with authenticated streaming fetch or an HTTP client supporting bearer headers. Replace state on each data frame, ignore comments, show disconnection on a detail frame, and reconnect with backoff after interruption. Stop on 401. Fall back to GET /transfers for recovery. Treat 409 as a conflict and display detail. Never silently change destination or resubmit.

Integration guidance has been exercised against a simulated engine only. No live third-party connections have been made.
