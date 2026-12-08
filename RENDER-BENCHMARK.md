# AnyVid Render Benchmark

Isolated benchmark deployment; it does not run or modify the Telegram bot.

## What it does
- Uploads a local video directly from your browser to Render (maximum 25 MiB).
- Uses the actual profile-1 function from encoder.py.
- Lets you run the same uploaded file once in one-pass mode and once in two-pass mode.
- Reports elapsed time, real-time factor, average CPU percentage of one logical CPU, cgroup CPU time, sampled peak container RAM, and output size.
- Deletes each encoded output and pass-log files after the run. The source remains until you press Delete.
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
7. Enter the token in the page, choose your video, and upload.

## Test
1. Upload the sample video once.
2. Run single-pass and record the results.
3. Run two-pass on the same uploaded source and record the results.
4. Keep the browser tab open while encoding; it polls every three seconds, keeping inbound traffic active.
5. Press Delete after the tests.

The actual encoder settings remain unchanged: bitrate planning, motion analysis, scale filter, libx264 medium preset, and Opus settings. Only use_two_pass differs.

## Limitations
- Free Render: 0.1 CPU, 512 MiB RAM, ephemeral filesystem, and possible restarts at any time.
- RAM peak is sampled four times per second and can miss brief spikes.
- CPU percentage is relative to one logical CPU; a 0.1-core quota should cap around 10%.
- This is a private diagnostic tool, not a production upload service. Keep the URL and token private.
- No Telegram bot token is used.
