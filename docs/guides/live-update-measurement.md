# Inbox live-update measurements

On 4 December 2026 the controlled local two-process deployment met the Inbox delivery target of p95 below one second. The badge reflected a committed answer in 106 ms at p95 on `cf607cc`. The same workload on the last pre-WebSocket revision, `cb14790`, took 5,029 ms at p95.

| Metric for one visible Inbox tab | Polling | WebSocket |
| --- | ---: | ---: |
| Commit to badge update, p95 | 5,029 ms | 106 ms |
| Start of HTTP submission to observed badge, p95 | 5,064 ms | 155 ms |
| Idle API requests in 10 seconds | 4 | 0 |
| Active API requests in 26 seconds | 10 | 40 |
| Active API requests per answer | 0.5 | 2 |

Both checkouts ran the same workload against their own frontend and backend. Each run used a fresh test schema, two Python server processes sharing PostgreSQL, and a Chromium Inbox tab connected to the peer process. The writer submitted 20 answers at one-second intervals. The runs above were serial and excluded build and seed time. HTTP counts cover the observing tab's `/api/` requests. Polling can serve several changes in a snapshot, which helps explain the lower active request count and longer visibility delay.

## Timing method

The workload was based on [the Inbox measurement test](../../web/tests/e2e/team_live_measurement.spec.ts). Both builds ran on the same arm64 macOS host with Playwright 1.64.1 and a dedicated loopback PostgreSQL 18 instance. The instrumented run enabled `track_commit_timestamp` on this isolated database. After the run it queried `pg_xact_commit_timestamp(xmin)` on each answered `talk_questions` row and matched it to the browser observation by its unique sample question text.

A DOM mutation observer recorded browser epoch time when the badge count dropped. When several answers became visible in the same snapshot they shared that observation time. The database clock was aligned with the host using the midpoint of the shortest of 20 round trips to read `clock_timestamp()`. Calibration round trips were under 0.34 ms on both runs. The reported p95 is the 19th observation in the sorted 20-answer sample. The checked-in test's submission timer starts before the HTTP request. Reproducing commit latency requires the database and DOM instrumentation described here.

## Recovery after missed changes

The [recovery scenarios](../../web/tests/e2e/team_live.spec.ts) posted a question during a disconnect and asserted it became visible. Each scenario ran five times on the WebSocket revision.

| Interval | Median | Observed range |
| --- | ---: | ---: |
| Browser reconnect allowed to missed question visible | 203 ms | 202 to 204 ms |
| Database listener unavailable frame to missed question visible | 713 ms | 686 to 773 ms |
| Database listener ready frame to missed question visible | 193 ms | 189 to 306 ms |

These recovery timings use the test runner's observation of the visible question and include assertion overhead. The latency target applies to ordinary committed answers. Network distance, concurrent users and database contention can change both delivery and recovery times on a hosted team deployment.
