# ZipDrop

Send a file between two devices with a 3-letter code or a QR scan.

## How it works (v13)

Everything runs on Bentley's own server — no PeerJS cloud, no Firebase.

- The page is served by a small Python (aiohttp) server in `server/`,
  which also coordinates connections over a WebSocket.
- The two devices first try a **direct WebRTC connection** (fast, stays
  on the local Wi-Fi when both devices are on it). The receiver gives
  the direct connection a real chance (10s, plus ICE failure detection)
  before giving up on it — that patience is what fixed the old
  "sometimes doesn't detect the other device" problem, which was the
  old 3-second PeerJS-cloud race.
- If a direct connection can't be made, the file goes through the
  **server relay**: the sender uploads it to the server in 4 MB parts,
  the receiver streams it down. Files are stored on disk, so there is
  **no file size limit** (the old 10 MB internet cap is gone). Relay
  files are deleted as soon as they've been downloaded.

## Running it

On the server PC (benleeservers):

```sh
~/Desktop/zipdrop-server/run.sh   # supervisor loop, port 8465
```

Exposed publicly via Tailscale Funnel on port 8080:
https://benleeservers.taild1044c.ts.net:8080

Env vars: `ZD_PORT` (default 8465), `ZD_DATA` (relay temp dir).
