# Architecture

## Components
```mermaid
flowchart LR
  V[Visitor widget] -->|REST, WebSocket| LB[Nginx]
  S[Staff dashboard] -->|REST, WebSocket| LB
  LB --> A1[API instance 1]
  LB --> A2[API instance 2]
  A1 & A2 --> PG[(PostgreSQL)]
  A1 & A2 <-->|pub/sub, rate limits| R[(Redis)]
  R -->|job queue| W[Arq worker]
  W --> PG
  W --> M[SMTP / Mailpit]
```

## How a message reaches an agent on another instance
```mermaid
sequenceDiagram
  participant V as Visitor
  participant A as API 1
  participant DB as PostgreSQL
  participant R as Redis
  participant B as API 2
  participant S as Agent
  V->>A: {client_msg_id, body}
  A->>DB: lock conversation, assign seq, insert, commit
  A->>V: ack
  A->>R: publish conv:{id} and agent:{assignee}
  R->>B: subscribed channel
  B->>S: message
```
Each socket subscribes to its own Redis channels, so an instance needs no knowledge of the others.

## Delivery guarantees
- A message is committed before it is acknowledged.
- `client_msg_id` is unique per conversation, so a client can safely resend until acknowledged.
- `seq` orders messages. Subscribing happens before history replay, and clients drop duplicates by `seq`.
- Redis pub/sub is not durable; PostgreSQL is the source of truth. If a subscription breaks, the socket closes and the client reconnects and resyncs.

## Round robin
Inside one transaction: take an advisory lock, lock the conversation, pick the online agent with inbox access, spare capacity and the oldest `last_assigned_at`, then commit. The lock serialises both instances, which prevents double assignment. The cost is that assignments do not run in parallel. Queued chats are assigned oldest first when an agent comes online or capacity is freed.

## Security
- Role and inbox access are checked on the server for every REST call and staff WebSocket frame.
- Visitor tokens are signed and bound to one conversation; a client-supplied ID is not used for visitors.
- The origin is checked on config, session creation and the visitor socket.
- Passwords use bcrypt; login, session, message and typing rates are limited in Redis.
- Timeline events go to a staff-only channel. Text is rendered with `textContent` and React escaping.

## Schema
```mermaid
erDiagram
  users ||--o{ inbox_access : has
  inboxes ||--o{ inbox_access : grants
  inboxes ||--o{ conversations : receives
  users |o--o{ conversations : assigned
  conversations ||--o{ messages : contains
  conversations ||--o{ conversation_events : records
  conversations ||--o| transcripts : sends
  users { uuid id PK
    string email UK
    string role
    string status
    timestamp last_assigned_at }
  inboxes { uuid id PK
    string widget_key UK
    string_array allowed_origins
    jsonb form_fields }
  conversations { uuid id PK
    uuid inbox_id FK
    uuid assignee_id FK
    string status
    int last_seq
    jsonb answers }
  messages { uuid id PK
    uuid conversation_id FK
    int seq
    string client_msg_id
    string body }
```
`messages` is unique on (conversation_id, seq) and (conversation_id, client_msg_id). Migrations are in `backend/migrations`.
