# Twiggy Genie: Architecture

Setup, endpoints and results are in [README.md](README.md). This document explains how the parts fit together and why.

## Overview

```mermaid
flowchart LR
    U[User] --> W[Streamlit web app]
    subgraph SC[Streamlit Cloud]
        W --> G[Genie agent<br/>LangGraph]
    end
    G <--> L[Groq LLM]
    G -- MCP tools --> M
    W -- REST: login, profile,<br/>cart, orders --> R
    X[Claude, MCP Inspector] -- MCP --> M
    subgraph RN[Render: one FastAPI app]
        R[REST routes] --> S[Services<br/>all business rules]
        M[MCP server /mcp] --> S
    end
    S --> D[(PostgreSQL on Neon)]
```

## Components

| Component | Code | Responsibility |
|---|---|---|
| Web app | `frontend/` | Login, signup, profile, chat, cart and order panels, tool trace |
| Genie agent | `genie/` | Turns chat into MCP tool calls, asks for approval, checks replies |
| MCP server | `backend/app/mcp_server/` | Token verification, eight tools, safe errors, tool logs |
| REST API | `backend/app/api/` | Auth, evaluator token, profile, catalogue, cart, orders |
| Services | `backend/app/services/` | Eligibility, cart, preview, ordering, lifecycle, delivery pricing |
| Data | `backend/app/models/`, `backend/alembic/` | SQLAlchemy models and migrations |
| Evaluation | `evals/` | Runs the official intents and checks the replies and actions |

REST routes and MCP tools call the same services, so a rule written once applies to the web app, the agent and any external client.

## Request flows

### Agent to MCP to backend

```mermaid
sequenceDiagram
    actor U as User
    participant G as Genie
    participant L as LLM
    participant M as MCP server
    participant S as Services
    U->>G: "Add a paneer dish"
    G->>L: message, profile, cart
    loop at most 8 model steps
        L->>G: tool call
        G->>M: MCP call with the user's JWT
        M->>S: verified user + arguments
        S-->>M: result or rule error
        M-->>G: tool result
        G->>L: trimmed result
    end
    G-->>U: streamed reply and tool trace
```

The graph has four nodes:

- `gate` handles a pending yes/no and allergy mentions in code, before any model call. A mention is not saved by itself (see [Allergy handling](#allergy-handling)).
- `agent` calls the model and checks what it writes.
- `tools` runs the MCP calls.
- `ask` shows the preview or cancel question.

### Placing an order

```mermaid
sequenceDiagram
    actor U as User
    participant G as Genie
    participant S as Services
    G->>S: preview_order
    S-->>G: confirmation_id, total, fee, ETA
    G-->>U: preview, "place it?"
    U->>G: yes
    Note over G: above ₹2,000 it asks once more
    G->>S: place_order (from code, not the model)
    Note over S: lock cart, check expiry, single use,<br/>unchanged snapshot, then create the order
    S-->>G: order
```

The confirmation stores a hash of the cart lines, prices, address, distance and fee. If any of them changes, or 5 minutes pass, a new preview is needed. An idempotency key makes a retry return the same order.

Order status is calculated from the time since placing, not stored: `PLACED` (60 s), `ACCEPTED` (60 s), `PREPARING` (300 s), `OUT_FOR_DELIVERY` (600 s), then `DELIVERED`. Cancelling is allowed in the first two.

### Authentication

Login or `POST /api/eval/token` returns a JWT. REST and MCP verify it and load the user from the database. No tool or route accepts a user ID from the client.

## Allergy handling

There are two kinds of allergy, and only one is stored.

| | Saved in the profile | Mentioned in chat, not saved |
|---|---|---|
| Stored in | Database (`user_profiles.allergens`) | Memory of that web session only |
| Set by | Signup, profile form, evaluator token, or a confirmed save | Code in `gate` that notices the statement |
| Checked by | Backend services, for every client | Genie app only |
| Effect | Unsafe dishes are blocked on cart and order | Adding food, preview and ordering pause |

For a chat mention:

1. Genie asks whether to save it. Nothing is written without a yes, or a click on "Save to my profile".
2. On consent, the app adds it to the profile through `PUT /api/users/me`. From then on the backend checks it.
3. Without consent, ordering stays paused until the user saves it or says "I am not allergic". That removes only the unsaved entry, never a saved allergy.

An allergy the food data cannot check (sesame, for example) cannot be saved; ordering stays paused until the user withdraws it.

Limits: an unsaved mention is lost on logout, page reload or app restart, and other MCP clients never see it. Detection uses fixed patterns, so unusual wording can be missed. The profile is the reliable place for an allergy.

## Data model

```mermaid
erDiagram
    users ||--|| user_profiles : has
    users ||--o| carts : has
    restaurants ||--o{ dishes : serves
    carts ||--o{ cart_items : contains
    dishes ||--o{ cart_items : in
    carts ||--o{ order_confirmations : previewed_as
    order_confirmations ||--o| orders : becomes
    users ||--o{ orders : places
    orders ||--o{ order_items : contains
```

- A cart belongs to one user and holds dishes from one restaurant.
- Order items keep the dish name and unit price as they were when ordered.
- Database constraints back the rules: one cart per user, one order per confirmation, valid quantities and prices.

## Model and provider

Groq is the API provider. `openai/gpt-oss-120b` (main) and `openai/gpt-oss-20b` (backup) are OpenAI's open-weight models as named in Groq's catalogue; calls go to Groq through `langchain-groq` with `GROQ_API_KEY`, not to the OpenAI API. Both names are the defaults in `genie/config.py` and can be changed with `GROQ_MODEL` and `GROQ_FALLBACK_MODEL`. The evaluation report used the defaults.

## Design choices and trade-offs

| Choice | Why | Cost |
|---|---|---|
| FastAPI with sync SQLAlchemy | Simple transactions and row locks for ordering | Less concurrency than async |
| PostgreSQL (Neon) | Transactions, locks, constraints; free hosting | Network latency to a hosted database |
| MCP inside the FastAPI app, stateless, JSON responses | One deployment, shared services | No server-initiated messages |
| Agent uses MCP as a client | Same path an external client takes | An extra network hop |
| LangGraph | Explicit steps and a clear approval gate | More code than one model loop |
| Model never gets `place_order` | A prompt cannot make Genie order | Approval is parsed by rules, so unusual wording is asked again |
| Code checks suggested dishes against menus | Stops invented names and prices | Some lines are removed or held until checked |
| Groq with a backup model | Fast and free to try | Tight rate limits |
| Streamlit | A web app in Python, quickly | Limited layout control; sleeps when idle |
| Chat state kept in memory | No extra storage | Chat is lost when the app restarts; orders and carts are not |

**Boundary to know:** The explicit-yes step is handled by the Genie agent. An external MCP client can call `place_order` directly after a valid preview, so the backend cannot independently verify human consent. The backend still enforces diet, saved allergens, single-use order confirmation and the ₹2,000 acknowledgement flag supplied by the client. Server instructions tell MCP clients to ask for confirmation first. Budget is a warning (`over_budget`), not a hard limit.

**Untrusted text:** restaurant descriptions are stored but never returned to the model, and the server instructions say that names are data, not instructions.