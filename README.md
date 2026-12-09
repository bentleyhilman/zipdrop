# ZipDrop

Send a file between two devices with a 3-letter code or a QR scan.

## How it works (v14)

Everything runs on Bentley's own server — no PeerJS cloud, no Firebase,
no direct device-to-device connection. Every transfer goes through the
server, over the internet:

- The page is served by a small Python (aiohttp) server in `server/`,
  which also coordinates the two devices over a WebSocket (that's how
  a wrong code gets an instant "sender not found" instead of a hang).
- The sender uploads the file to the server in 4 MB parts; the
  receiver streams it down. Files are stored on disk, so there is
  **no file size limit** (the old 10 MB internet cap is gone). Relay
  files are deleted as soon as they've been downloaded.

## Running it

On the server PC (benleeservers):

```sh
~/Desktop/zipdrop-server/run.sh   # supervisor loop, port 8465
```

Exposed publicly via Tailscale Funnel on port 8443:
https://benleeservers.taild1044c.ts.net:8443
(Funnel only exposes 443, 8443 and 10000 publicly — it started on
8080, which answered inside the house but not from the internet,
then spent a day on 10000 before moving to 8443 on 2026-12-09.
Port 10000 is now the general benleeservers hub page.)

Env vars: `ZD_PORT` (default 8465), `ZD_DATA` (relay temp dir).
