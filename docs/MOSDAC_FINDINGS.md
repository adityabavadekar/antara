# MOSDAC: measured findings

From the official client [`mdapi.zip`](https://www.mosdac.gov.in/software/mdapi.zip) and live probes,
2026-09-14. Every figure here was tested, not inferred.

## Rate limiting is not ours to fix

`GET /download_api/check-internet?datasetId=<id>` — unauthenticated, cheap — returns the live limit:

```json
{"error":"rate_limit_exceeded",
 "message":"[WARNING]: Download Limit Exceeded (300 Downloads Allowed Per Minute)",
 "type":"minute_limit"}
```

**300 downloads/minute, and we read `rate_limit_exceeded` while doing ~0.6/min.** The ceiling is
therefore shared (account-wide or per-IP) or the counter latches — either way client-side pacing
cannot clear it. `type` implies other windows exist (hourly, daily); an undiscovered daily cap is the
likely reason batch c stopped at 319.

Consequences: **429 is not evidence of our own request rate**, adding accounts does not buy headroom,
and the body's own advice is a **20 s** backoff. Poll this endpoint as a pre-flight gate before
spending a kernel slot.

Call it with `params=`, not `json=` — `mdapi.py:329` uses `json=` and 404s.

## Expired tokens: refresh, never re-authenticate

`mdapi.py:376` on an expired token calls `POST /download_api/refresh-token` and retries the same
download. It never re-issues via `gettoken`.

- `gettoken` is the rate-limited endpoint. Calling it per re-issue is what produced the 429 storm.
- **A refresh returns a new refresh token too** (`mdapi.py:379` reassigns both); a chain that reuses
  the original breaks after one renewal.
- `insat.py:refresh()` already exists and the pull path never calls it.

## The catalog does honour dates

`startTime` / `endTime` on `apios/datasets.json`, verified:

| Query | `totalResults` |
|---|---|
| no filter | 42,099 |
| `2025-10-05 .. 10-09` | 221 |
| Ditwah `2025-11-26 .. 12-04` | 432 (= 48/day × 9) |
| premonsoon `2026-04-18 .. 04-23` | 258 |

This supersedes the claim that a date param is ignored — that was tested with `startDate` and `from`,
the wrong names. Removes the ~3.8 min newest-first paging penalty per historical window and the
`max_pages` ceiling that silently capped reach at ~416 days.

## Kaggle-specific

- **Byte ranges are refused from Kaggle IPs**: `segmented fetch failed (range not honoured: HTTP 401)`.
  A 401 is auth, not a missing capability — reading it as capability disabled the 2.13× speedup
  permanently mid-run.
- **~95 s/granule on Kaggle** vs 51 s locally. A local single-granule measurement is not a Kaggle
  projection.
- **Kernel output is unreadable while RUNNING.** The live log is the SSE stream at
  `kkb-production.jupyter-proxy.kaggle.net/k/<id>/<jwt>/logs`, one `data:` JSON per line.
- **Superseding a kernel does not cancel Version #1.** The API reports the new version COMPLETE while
  the original keeps burning; only the browser shows truth.

## Bugs this exposed in our fetch path

- `fast_fetch.py:73` retries a 401 six times with the same dead token, ~6 min of dead cycles per
  occurrence — **~40% of d2's wall-clock**. `_plain` needs a token *callable*, and must not spend
  resume attempts when `pos == 0` (nothing to resume from).
- `pull_batch.py` resume logic is dead as wired: `done_frames()` reads `index.csv`, but no launcher
  ever attaches a prior batch's output (`kernel_sources` is empty), so it always starts from zero.
  Batch c's 319 frames + `index.csv` are recoverable only once this is fixed.

## Rules

- Read the reference implementation before writing a client. `mdapi.zip` was linked at
  `DATASET_SOURCES.md:57` the whole time.
- `pkill -f <pattern>` matches its own shell's command line and kills the compound command it is part
  of. It silently skipped a `cp`, and the stale file shipped to Kaggle.
- Verify a patch applied (`grep -c`) before pushing what depends on it.
