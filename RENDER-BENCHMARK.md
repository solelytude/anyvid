# AnyVid Render Benchmark

Isolated benchmark deployment; it does not run or modify the Telegram bot.

## What it does
- Accepts either a browser upload or a direct public HTTPS video URL (maximum 25 MiB).
- Downloads remote URLs from the Render service itself; the user's computer does not need to download the video first.
- Rejects non-HTTPS URLs, non-public/private IP destinations, credentials embedded in URLs, and excessive redirects as basic SSRF protections.
- Uses the actual profile-1 function from encoder.py.
- Lets you run the same source once in one-pass mode and once in two-pass mode.
- For remote downloads, reports total time, DNS validation time per redirect hop, time from request start to response headers (connect/TLS/server response combined), time to first response, body-transfer time, bytes, and average speed.
- Allows up to 20 minutes for the complete remote download; an individual stalled read times out after 30 seconds.
- Reports encoding elapsed time, real-time factor, average CPU percentage of one logical CPU, cgroup CPU time, sampled peak container RAM, and output size.
- Keeps the encoded MP4 available through a random, unguessable preview URL for 30 minutes. Open it in a new tab to inspect playback/quality; it is served as video/mp4.
- Removes the output file automatically after 30 minutes. Pass-log files are removed after the run. The source remains until you press Delete.
- Stores files only in /tmp; no persistent storage is used.

## Deploy
1. Render Dashboard → New → Web Service; connect private repository solelytude/anyvid.
2. Select branch render-benchmark.
3. Choose Docker runtime and Free instance type.
4. Leave Root Directory empty; use the repository-root Dockerfile.
5. Add environment variable BENCHMARK_TOKEN. Generate a random value locally:
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   Do not commit this token or share it in chat.
6. Deploy and open the service onrender.com URL.
7. Enter the token in the page. Either choose a local video or paste a direct HTTPS URL and click remote download.

## Remote URL notes
- The URL must return the actual video file without an interactive login page.
- Redirects are followed only after validating each destination.
- A signed URL is acceptable if it is HTTPS and accessible to the Render service.
- Do not use a Telegram Bot API file URL containing the bot token. The token would be sent to Render in the URL path.
- The URL's host must resolve to public IP addresses. Some file-hosting services may be rejected if their CDN uses private/non-public address ranges.
- Maximum download size is 25 MiB.

## Test
1. Upload or remotely fetch the sample video once.
2. Run single-pass and record the results.
3. Run two-pass on the same source and record the results.
4. Keep the browser tab open while encoding; it polls every three seconds, keeping inbound traffic active.
5. Open the output preview link shown after encoding. It expires after 30 minutes.
6. Press Delete after the tests.

The actual encoder settings remain unchanged: bitrate planning, motion analysis, scale filter, libx264 medium preset, and Opus settings. Only use_two_pass differs.

## Limitations
- Free Render: 0.1 CPU, 512 MiB RAM, ephemeral filesystem, and possible restarts at any time.
- RAM peak is sampled four times per second and can miss brief peaks.
- CPU percentage is relative to one logical CPU; a 0.1-core quota should cap around 10%.
- This is a private diagnostic tool, not a production upload service. Keep the URL and token private.
- No Telegram bot token is used.
