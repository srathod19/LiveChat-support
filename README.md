# Live chat support platform

A self-hosted live chat: an embeddable website widget, an admin and agent dashboard, and a FastAPI backend running as two instances behind Nginx.

## 1. Requirements
- Docker Desktop (or Docker Engine) with Compose **v2.24 or newer** (`docker compose version`)
- Free ports 3000, 8000, 8025 and 8080

Nothing else needs to be installed.

## 2. Start

    git clone <your-repo-url>
    cd <repo-folder>
    docker compose up --build

The first start can take several minutes. It is ready when `migrate` exits with code 0 and `api1` and `api2` are running.

| What | URL |
|---|---|
| Dashboard | http://localhost:3000 |
| Demo website with the widget | http://localhost:8080 |
| API docs (OpenAPI) | http://localhost:8000/docs |
| Mail catcher (Mailpit) | http://localhost:8025 |

**Seeded admin:** `admin@example.com` / `change-me-now`. A "Demo shop" inbox with a name and email pre-chat form is also created.

For your own secrets, copy `.env.example` to `.env` and edit it **before the first start**. PostgreSQL stores its password when its volume is created.

## 3. Walkthrough
1. Log in as admin, open **Setup**, and under **Agents** add two agents. Tick their inboxes and press **Save**.
2. Log in as each agent in a **new tab** (do not duplicate a tab) and set the status to **Online**.
3. Open the demo site, press **Chat**, fill in the form and send a message.
4. Reply from the agent who received it. Try **Assign or transfer** with a note.
5. Set the status to **Resolved**, then open Mailpit to see the transcript.
6. **Setup > Edit an inbox**: change the greeting, colour or form fields, then reload the demo page.

To embed the widget on another site, copy the inbox's snippet into its `<head>` and add that site's origin (for example `https://shop.com`) to **Allowed origins**.

To start a fresh visitor session on the demo page, run `localStorage.clear()` in the browser console and reload.

## 4. Environment variables
| Name | Purpose | Default |
|---|---|---|
| POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB | Database account | chat / change-me / chat |
| DATABASE_URL | Must match the three values above | postgresql+asyncpg://... |
| REDIS_URL | Pub/sub, rate limits, job queue | redis://redis:6379/0 |
| JWT_SECRET | Signs staff and visitor tokens (32+ characters) | change-me... |
| ADMIN_EMAIL, ADMIN_PASSWORD | Admin created on first start | see above |
| MAX_OPEN_CHATS | Open chats per agent for auto-assignment | 200 |
| SESSION_LIMIT_PER_MIN | New widget sessions per IP | 1500 |
| LOGIN_LIMIT_PER_MIN | Logins per IP (5 failures lock an email for 15 minutes) | 100 |
| SMTP_HOST, SMTP_PORT | Transcript mail server | mailpit / 1025 |

Messages are limited to 20 per 10 seconds per sender and 4,000 characters.

## 5. Tests

    docker compose run --rm --build tests

The tests use a separate `chat_test` database and Redis database 1. They cover login lockout, admin permissions, inbox access, origin checks, visitor isolation, idempotent sends, round robin under concurrency, the queue, transfer, form validation and single transcript delivery.

## 6. Load test
Start the stack, then:

    docker compose run --rm -e VISITORS=50 -e DURATION=60 -e RATE=10 k6   # quick check
    docker compose run --rm k6                                             # 1,000 visitors, 10 minutes

Each run creates a new inbox and 50 agents. Fairness per agent:

    docker compose exec db psql -U chat -d chat -c "select assignee_id, count(*) from conversations group by 1"

Earlier load-test agents stay online and also receive chats. For a clean measurement run `docker compose down -v` first (this deletes all data). Results are in `loadtest/RESULTS.md`.

## 7. Everyday commands
| Command | Effect |
|---|---|
| `docker compose up -d --build` | Rebuild after code changes, run in the background |
| `docker compose logs -f api1 api2 worker` | Follow logs |
| `docker compose ps` | Show running services |
| `docker compose stop` | Stop, keeping data |
| `docker compose down -v` | Stop and **delete all data** |

## 8. Troubleshooting
- **Password authentication failed:** `.env` changed after the volume was created. Run `docker compose down -v`.
- **Widget shows "unavailable":** check the widget key, that the inbox is enabled, and that the page's origin is in Allowed origins (`127.0.0.1` and `localhost` differ).
- **Old dashboard still shows:** rebuild with `--build`, then hard refresh.

## 9. WebSocket protocol
Endpoints are `/ws/visitor` and `/ws/staff`. The first frame authenticates, so tokens are not put in URLs.

| Direction | Frame |
|---|---|
| visitor to server | `{"token", "after_seq"}` then `{"client_msg_id", "body"}` or `{"type":"typing"}` |
| staff to server | `{"token"}` then `{"type":"join", "conversation_id", "after_seq"}` |
| staff to server | `{"type":"send", "conversation_id", "client_msg_id", "body"}` |
| staff to server | `{"type":"typing", "conversation_id"}`, `{"type":"read", "conversation_id", "seq"}` |
| server to client | `{"type":"message", "conversation_id", "seq", "client_msg_id", "sender", "body", "at"}` |
| server to client | `{"type":"ack", "client_msg_id", "seq"}` |
| server to client | `{"type":"typing", "conversation_id", "sender"}` |
| server to staff | `{"type":"changed", "conversation_id"}` |
| server to client | `{"type":"error", "detail"}` |

Close code 1008 means the credentials were rejected, 1012 means reconnect, and 4001 means access changed.

## 10. Stack notes and deviations
- The widget is a single hand-written `widget.js` with no build step and no dependencies.
- Round-robin state is kept in PostgreSQL rather than Redis, so the choice and the assignment happen in one transaction.
- Jobs use Arq.

## 11. Known gaps
- The full 1,000-visitor load test has not been recorded yet (see RESULTS.md).
- Killing an instance, restarting Redis and cross-instance delivery have no automated test.
- No OWASP ZAP scan has been run.
- Agent status is manual. There is no presence heartbeat, so a closed browser stays "online".
- Manual transfer ignores MAX_OPEN_CHATS.
- Unread counts are shared by all staff, not tracked per person.
- The conversation list shows the latest 100 with no paging or search; history is replayed in full.
- A worker crash between sending mail and saving could send a transcript twice. A conversation gets one transcript, even if reopened.
- The dashboard does not resync on a sequence gap until it reconnects.
- The Origin header stops other websites' browsers, but a script can forge it.
- HTTP only. `.env.example` holds default secrets so a fresh clone starts; change them for real use.
- The first migration builds tables from the current models instead of listing them explicitly.
- The dashboard and widget assume the API is on `localhost:8000` in the demo setup.
