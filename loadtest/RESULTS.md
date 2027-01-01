# Load test results

## Small run, development sandbox (not the target setup)
One CPU core, **one** API process, no Nginx, k6 on the same core.
200 visitors, 50 agents, 40 messages/s, 40 seconds, visitors ramped over 30 s.

| Metric | Result | Target |
|---|---|---|
| Message delivery p95 | 11 ms | under 500 ms |
| REST p95 | 274 ms | under 300 ms |
| HTTP errors | 0% | under 0.5% |
| Messages sent / acked / delivered | 1400 / 1400 / 1400 | no loss |

## Full run (1,000 visitors, 200 messages/s, 10 minutes)
Not recorded yet. Add the output of `docker compose run --rm k6` here, with the machine's CPU and RAM.

## What broke first, and what changed
- At 200 messages/s on one core, delivery p95 rose to about 5.6 s and REST p95 to 3 s. Each instance now runs 3 Uvicorn workers with smaller database pools. This has not been re-measured at that rate on the target hardware.
- Client disconnects raised server errors (111 in one run). The socket handlers now treat a closed socket as a normal disconnect; the rerun logged none.
- Found by review: Nginx's default connection limit was too low for 1,000 sockets, so it was raised.
