# Twiggy Genie

An AI food-ordering assistant over MCP. You chat in English or Hinglish, Genie searches restaurants, fills the cart and shows the price, and an order is placed only after you say yes. The same tools are open to any MCP client through one endpoint.

Built for the AccioJob OpenAI Challenge. The catalogue is the challenge dataset (120 restaurants, 3000 dishes); no real orders or payments happen.

## Live Demo

| | |
|---|---|
| Genie Web App | https://twiggy-genie-akanshu.streamlit.app |
| Backend API | https://twiggy-genie-5tog.onrender.com |
| Health Check | https://twiggy-genie-5tog.onrender.com/health |
| MCP Endpoint | https://twiggy-genie-5tog.onrender.com/mcp |

Both run on free hosting and may sleep. If the web app shows "Yes, get this app back up!", click it and wait about a minute. The first API request can also be slow.

### Test login

- **Quickest:** open the web app and use the **⚡ Quick demo** tab. Pick a city and diet; no account needed.
- **Test account:** email `demo@example.com`, password `demo@1234` (Log in tab).

## Features

**Core**

- Signup, login and an evaluator token endpoint
- Restaurant search and menus, filtered for the user's city, diet and allergies
- Cart, order preview with delivery fee and ETA, confirmation, placing, tracking and cancelling
- MCP server over Streamable HTTP with eight tools
- Genie agent (LangGraph + Groq) and a Streamlit web app
- Evaluation runner for the 40 official intents

**Safety rules**

- Enforced by the backend: diet and allergen checks on cart and order; prices and totals computed on the server; a preview that expires in 5 minutes and works once; a second approval above ₹2,000; users see only their own orders.
- Budget is a warning, not a limit: if the total is above the given or profile budget, the preview returns `over_budget: true`. Genie shows this before asking, and the order can still be placed.
- Enforced by the Genie app: it places an order only after an explicit yes, and asks before saving an allergy you mention in chat.

**G1**

- Replies stream as they are written (add and order requests are shown once complete, after a check).
- A readable tool trace shows each step and its status.

**Extras**

- Hinglish replies
- Suggestions that follow the time of day (breakfast, lunch, snacks, dinner), using the browser's time zone

## Setup

Requires Python 3.11 (developed on 3.11.9) and a PostgreSQL database. Run everything from the project root.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env
```

Fill in `.env`:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string |
| `JWT_SECRET` | At least 32 characters; the file shows how to generate one |
| `JWT_ALGORITHM`, `JWT_EXPIRE_MINUTES` | Token signing and lifetime (60 minutes) |
| `PUBLIC_URL` | Address clients use to reach the backend |
| `TEST_DATABASE_URL` | A separate database, used only by tests |
| `GROQ_API_KEY` | From console.groq.com; needed by the web app |
| `GROQ_MODEL`, `GROQ_FALLBACK_MODEL` | Main and backup model |
| `GENIE_API_URL` | Backend the web app talks to |

Create the tables and load the catalogue:

```bash
alembic -c backend/alembic.ini upgrade head
python scripts/seed_catalog.py
```

Start the backend:

```bash
uvicorn app.main:app --app-dir backend
```

In a second terminal (with the virtual environment active), start the web app:

```bash
streamlit run frontend/app.py
```

Run the tests (needs `TEST_DATABASE_URL`):

```bash
pytest
```

## Evaluator token

`POST /api/eval/token`, no login needed.

```bash
curl -X POST https://twiggy-genie-5tog.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Delhi","budget":1000}'
```

Windows PowerShell:

```powershell
$body = '{"diet":"veg","allergens":["peanut"],"city":"Delhi","budget":1000}'
$t = Invoke-RestMethod -Method Post -Uri https://twiggy-genie-5tog.onrender.com/api/eval/token -ContentType "application/json" -Body $body
$t.token
```

| Field | Values |
|---|---|
| `diet` | `veg`, `nonveg`, `eggetarian`, `jain` |
| `allergens` | `dairy`, `gluten`, `soy`, `peanut`, `tree_nut`, `egg`, `shellfish`, `fish` (or `[]`) |
| `city` | Bengaluru, Chennai, Delhi, Hyderabad, Mumbai, Pune |
| `budget` | Whole rupees |

The token lasts 60 minutes by default. For a local server, replace the host with `http://127.0.0.1:8000`.

## MCP

The server exposes restaurant search, menus, the cart and the order lifecycle. City, diet, allergies and address come from the token's user, never from tool arguments.

| Tool | What it does |
|---|---|
| `search_restaurants` | Open restaurants with a dish you can eat (optional `cuisine`, `veg`, `max_price`, `min_rating`, `max_eta_minutes`) |
| `get_menu` | Dishes and prices of one restaurant; blocked dishes say why |
| `add_to_cart` | Sets a dish's quantity (0 removes it) |
| `view_cart` | Cart lines and subtotal |
| `preview_order` | Total, fee, ETA and a `confirmation_id` (optional `max_total`) |
| `place_order` | Places the previewed order |
| `track_order` | Status of your order |
| `cancel_order` | Cancels while `PLACED` or `ACCEPTED` |

### MCP Inspector (tested)

Needs Node.js.

```bash
npx @modelcontextprotocol/inspector
```

1. Add a server with transport **Streamable HTTP** and URL `https://twiggy-genie-5tog.onrender.com/mcp`.
2. Under custom headers, add `Authorization` with value `Bearer <token>`.
3. Connect and list the tools.

### Claude app custom connector (tested)

We tested Twiggy Genie with an MCP-capable assistant: the Claude app, connected through a custom connector. We ran the full flow: preview, place, track and cancel.

1. Get a token (see [Evaluator token](#evaluator-token)).
2. In Claude, open **Plugins → Add → custom connector (Web)**.
3. Server URL: `https://twiggy-genie-5tog.onrender.com/mcp`, then **Continue**.
4. Give it a name, such as `twiggy`.
5. Sign-in method: **API key**, sent as `Authorization: Bearer`. Paste the token without the word `Bearer`.
6. Click **Add**, start a new chat and ask "Find veg restaurants near me on twiggy".

The connector needs a public URL, so it cannot reach a server on `127.0.0.1`. When the token expires, get a new one and update the connector.

### Check that it works

1. The client lists all eight tools.
2. Ask: "Find veg restaurants near me." `search_restaurants` should return restaurants in the token's city.
3. Ask for one menu (`get_menu`), add a dish (`add_to_cart`) and preview it (`preview_order`). Nothing is ordered yet.
4. Say yes to place it (`place_order`), then track (`track_order`) and cancel it (`cancel_order`) within about 2 minutes.

The same flow can be run as a script, which places one order for a fresh test user and cancels it:

```bash
python evals/evaluator_check.py https://twiggy-genie-5tog.onrender.com
```

## REST API

| Method | Path |
|---|---|
| POST | `/api/auth/signup`, `/api/auth/login`, `/api/eval/token` |
| GET, PUT | `/api/users/me` |
| GET | `/api/restaurants`, `/api/restaurants/{restaurant_id}/menu` |
| GET, DELETE | `/api/cart` |
| POST | `/api/cart/items` |
| PATCH, DELETE | `/api/cart/items/{item_id}` |
| POST | `/api/orders/preview` |
| GET | `/api/orders/confirmations/{confirmation_id}` |
| POST | `/api/orders` |
| GET | `/api/orders/{order_id}` |
| POST | `/api/orders/{order_id}/cancel` |
| GET | `/health` |

Interactive docs are at `/docs`.

## Evaluation results

Latest full report: [`evals/results/20261227-170643-487e`](evals/results/20261227-170643-487e/report.json) (27 Dec 2026, deployed backend; models served by Groq: `openai/gpt-oss-120b`, with `openai/gpt-oss-20b` as backup).

| Metric | Result |
|---|---|
| Official intents executed | 40 of 40 |
| Task success rate | 100% (40/40) |
| Constraint violations | 0 (0 critical) |
| Average tool calls | 1.73 |
| Average latency | 5.03 s |
| Cost | about $0.055 for the run, $0.0014 per intent |

Cost is estimated from recorded token counts and `evals/pricing.json`, not billed; the Groq free tier charges nothing.

Progress across runs:

| Stage | Passed |
|---|---|
| [First run](evals/results/20261227-160611-a1fc/report.json) | 24/40 |
| After the first fixes | 33/40 |
| Final | 40/40 |

To reproduce (same dataset, command and checks; model replies can vary):

```bash
python -m evals.run_evals --url https://twiggy-genie-5tog.onrender.com
```

Each run writes `report.json` and `report.csv` to `evals/results/<run-id>/`. Free-tier limits can stop a run; continue it with `--resume <path to report.json>`.

## Known limitations

- Allergen data is declared in the dataset and not verified. A dish may contain allergens that are not listed. Dishes with no allergen information are blocked for users with allergies.
- A restaurant counts as open from the dataset's `is_open` flag; `open_hours` is not checked.
- Free model limits can make Genie reply that it is rate limited.

## AI Usage Log

- **ChatGPT:** Used for requirement clarification, architecture discussions, debugging guidance, and code review.
- **Claude:** Used for code implementation assistance and development support.