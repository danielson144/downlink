# Lucent handoff

Follow [INTEGRATIONS.md](INTEGRATIONS.md) for origin, authentication, examples and SSE. See [API.md](API.md) for fields and errors. Keep a separate write key in OS-protected storage in the privileged browser process. Never inject it into a page.

For a .torrent download, offer Send to Downlink, Save locally or Cancel. Preserve normal local saving on failure. Send the downloaded bytes as multipart file to POST /api/v1/preview. Example response shape for a small file is {"id":"<id>","name":"sample","size":32,"files":[{"name":"sample","size":32}]}. Show GET /api/v1/storage labels and require an available selection. Submit the same bytes with destination and paused to POST /api/v1/transfers. For magnets use the form example in INTEGRATIONS.md. Never forward a private download URL or browser cookies.

Check for 202, verify the transfer appears and open /#<id>. Display conflict details on 409. If disconnected preserve the local file and avoid automatic retries. Use GET /api/v1/events for popup progress while open. Automatic forwarding should remain off by default.

## Codex prompt for isolated development

Use DevKit for this project. Read Downlink's INTEGRATIONS.md, API.md and LUCENT_HANDOFF.md. Implement an opt-in toolbar popup and native forwarding of downloaded torrent bytes and BTIH magnets. Use protected credentials and configurable destinations. Test duplicate, offline, cancellation, local fallback and deep-link behavior with fixtures before any live forwarding.
