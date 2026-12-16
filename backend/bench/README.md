# ESP32 round-trip benchmark

Measures how much network work the Flask coordinator does against the ESP32 before and after
the "Reduce latency" commit (`ba140f8`), which added a single-flight status cache (150 ms TTL),
a persistent `requests.Session` (HTTP keep-alive) and a cached resolved address for `esp32.local`.

## What it does

- `run.py` takes `backend/esp32.py` from `ba140f8^` (before) and `ba140f8` (after) with `git show`,
  unmodified, and runs `harness.py` on each.
- `harness.py` starts a fake ESP32 on localhost that answers `GET /status` in 25 ms and counts:
  - **requests**: HTTP requests the device answered,
  - **connections**: new TCP connections it accepted (each one costs a handshake round trip),
  - **lookups**: resolutions of `esp32.local` the coordinator asked the OS for.
- Simulated browser tabs call `fetch_status()` (what `/api/status` does once per poll), then wait
  the poll interval before the next call, like the UI's chained `setTimeout`. Each run is 20 s.

```bash
cd backend
uv run python bench/run.py            # about 5 minutes; writes bench/results.jsonl
```

## Results

With five or more tabs polling, round trips to the device (HTTP requests plus TCP handshakes)
fall about 80%, and device requests level off under 4 per second however many tabs are open.

**Same 500 ms poll for both versions**, per second (seeded tab phases; reproduced on two runs):

| Tabs | Before req / conn / lookups | After req / conn / lookups | Fewer requests | Fewer requests + handshakes | Fewer incl. lookups |
|---|---|---|---|---|---|
| 1 | 1.90 / 1.90 / 1.90 | 1.90 / 0.05 / 0.05 | 0.0% | 48.7% | 64.9% |
| 2 | 3.80 / 3.80 / 3.80 | 3.80 / 0.05 / 0.05 | 0.0% | 49.3% | 65.8% |
| 3 | 5.70 / 5.70 / 5.70 | 3.80 / 0.05 / 0.05 | 33.3% | 66.2% | 77.2% |
| 5 | 9.50 / 9.50 / 9.50 | 3.80 / 0.05 / 0.05 | 60.0% | 79.7% | 86.3% |
| 10 | 18.90 / 18.90 / 18.90 | 3.85 / 0.05 / 0.05 | 79.6% | 89.7% | 93.0% |

**As shipped**: the UI polled every 2 s before the change and every 500 ms after, device requests per second:

| Tabs | Before (2 s poll) | After (500 ms poll) |
|---|---|---|
| 1 | 0.50 | 1.90 |
| 2 | 1.00 | 3.80 |
| 3 | 1.50 | 3.80 |
| 5 | 2.50 | 3.80 |
| 10 | 4.95 | 3.85 |

## Caveats

- **Counts, not latency.** The device is simulated on localhost, so this measures how many
  requests, handshakes and lookups reach it, not response times on the real ESP32 over Wi-Fi.
  The multi-second `.local` lookups the change was aimed at would need the real device and a
  packet capture to time.
- **Lookups are the ones the code requested.** The OS may answer some `.local` lookups from its
  cache, so the requests-plus-handshakes column is the conservative one.
- **The gain depends on how many clients poll.** With one or two tabs the device sees the same
  number of requests; the savings there come only from keep-alive and the cached address.
- **The same commit also changed the UI poll from 2 s to 500 ms.** Against the poll rate that
  actually shipped before, the device now gets more requests with a few tabs and fewer from
  about five tabs up, in exchange for a status display four times fresher.
- After the change, tabs served by the same cache refresh finish together and poll together,
  so device requests level off below the 1 / 150 ms = 6.7 per second the cache allows.
