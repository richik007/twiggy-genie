# Twiggy Genie

Order food from any AI assistant over MCP. One server gives you:

1. **Genie web app** at `/`: chat (typed or spoken), every tool call explained, a bill to approve, live cart and order tracking.
   React + TypeScript, LangGraph behind it.
2. **MCP server** at `/mcp`: the same tools for Claude, Cursor or any MCP client, one bearer token per user.
3. **Commerce API** at `/api` (docs at `/docs`): restaurants, menus, carts, orders. FastAPI + SQLAlchemy, SQLite or Supabase.

[ARCHITECTURE.md](ARCHITECTURE.md) shows how it fits together.

## Run it on your laptop

Needs Python 3.11+ (and Node 22+ only if `frontend/dist` is missing or you change the web app).

```bash
cd frontend && npm ci && npm run build && cd ..   # skip if frontend/dist already exists
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
# Windows: copy .env.example .env      macOS/Linux: cp .env.example .env
# Put a free Gemini key (https://aistudio.google.com/apikey) after LLM_API_KEY= in .env
alembic upgrade head
uvicorn app.main:twiggy_commerce_api
```

Open http://localhost:8000. Restaurants marked closed in the dataset take no orders. Set `ENFORCE_OPEN_HOURS=true` to follow the opening hours too (then nothing is open from 2 to 10 in the morning).
Set `ORDER_SIMULATOR_SPEED=30` in `.env` to watch a delivery in about a minute.

With Docker instead: `docker compose up --build`.

### Data

The official dataset (120 restaurants, 3,000 dishes, 40 intents) is in `backend/data/twiggy/` and loads itself into an empty
database. If your database already holds other data, run `python -m scripts.seed` once.

### Using Supabase

In the Supabase dashboard click **Connect**, copy the **Session pooler** string into `backend/.env` as `DATABASE_URL=...`,
then run `alembic upgrade head`. Row Level Security is switched on, so Supabase's public Data API can't read the tables.

## Web app

* **Tool calls in plain words.** "Looking for spicy food, ₹300 or less in total" while it works; the exact MCP input and output one click away.
* **A bill you must approve.** It says "Not ordered yet" until the server has placed the order, counts down its 10 minutes, and closes itself if the
  cart changes. Above ₹2,000 or your budget it asks twice.
* **Safety refusals are shown**, with the reason ("contains peanut").
* Restaurants that fit with an Add button, order again, live tracking that reconnects by itself, voice in English, Hinglish and Hindi.
* Works on phones and with a keyboard only.

While changing it: `cd frontend && npm run dev` (port 5173, needs the Python server running), `npm test`, `npm run typecheck`.

## Connect a real MCP client

Get a token and ready-made Claude Desktop settings from the web app ("Connect"), or a token from the curl call below.

**MCP Inspector:** `npx @modelcontextprotocol/inspector`, transport "Streamable HTTP", URL `http://localhost:8000/mcp`,
header `Authorization: Bearer twg_...`. Or from the terminal: `npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp
--transport http --header "Authorization: Bearer twg_..." --method tools/list`

**Claude Desktop** (Settings, Developer, Edit config; needs Node):

```json
{"mcpServers": {"twiggy": {"command": "npx",
  "args": ["-y", "mcp-remote", "http://localhost:8000/mcp", "--header", "Authorization:${TWIGGY_AUTH}"],
  "env": {"TWIGGY_AUTH": "Bearer twg_..."}}}}
```

**Cursor** (`~/.cursor/mcp.json`):

```json
{"mcpServers": {"twiggy": {"url": "http://localhost:8000/mcp", "headers": {"Authorization": "Bearer twg_..."}}}}
```

**Claude Code:** `claude mcp add --transport http twiggy http://localhost:8000/mcp --header "Authorization: Bearer twg_..."`

**Claude app, on the web or phone** (needs a deployed https address): add a custom connector with your `/mcp` address and, under Request headers,
`Authorization: Bearer twg_...`.

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order` (without an id:
the latest order), `cancel_order`, plus three the brief doesn't list: `update_cart_item` (without it no assistant could remove a dish),
`get_user_profile` (diet, allergies, "my usual") and `get_order_history`.

Good to know when building on it:

* Every failure is JSON: `{"code": "blocked_by_guardrail", "message": "...", "details": {...}}`. A misspelled argument is an error with a
  suggestion, never silently ignored.
* Limits per user and minute: 60 calls of one tool, 20 of `preview_order`, 10 of `place_order` and `cancel_order`.
* Requests from web pages need their site in `CORS_ORIGINS`. Assistants, scripts and localhost tools don't.

### Check a deployed server

```bash
cd backend && python -m scripts.check_mcp https://your-site.example
```

Connects with the official MCP client and tries eighteen things: tokens, schemas, allergen traps, confirmation ids, a real order and its
cancellation. It stops at the first problem.

## Get a test token

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500}'
# -> {"token": "twg_..."}
```

Each call creates a fresh user with that profile. Send it as `Authorization: Bearer twg_...`.
The same token works on `/mcp`.

## API

| Method | Path | What it does |
|---|---|---|
| POST | `/api/auth/signup` | Create an account with a profile (address, city, diet, allergens, budget) |
| POST | `/api/auth/login` | Get a token |
| POST | `/api/auth/logout` | Revoke the current token |
| GET | `/api/me` | Your profile |
| PUT | `/api/me/profile` | Change any profile field |
| GET | `/api/me/safety-decisions` | Every dish check for your cart: allowed or blocked, why, and the proof |
| GET | `/api/restaurants` | Search: `query`, `city`, `cuisine`, `veg_only`, `max_price`, `max_total`, `min_rating`, `max_eta_min`, `min_spice`, `max_spice`, `avoid_allergens`, `open_now`, `sort_by`, `limit` |
| GET | `/api/restaurants/{id}/menu` | Menu with `safe_for_you` and reasons per dish |
| GET | `/api/cart` | Cart with bill, ETA, budget flag, issues |
| POST | `/api/cart/items` | Add `{dish_id, quantity, replace_cart?, avoid_allergens?}` |
| PATCH | `/api/cart/items/{dish_id}` | Set quantity (0 removes) |
| DELETE | `/api/cart/items/{dish_id}` | Remove a dish |
| DELETE | `/api/cart` | Empty the cart |
| POST | `/api/orders/preview` | Show the order (cart, bill, address) and get a one-time `confirmation_id` (10 min) |
| POST | `/api/orders` | Place it: `{confirmation_id, expected_total?, user_confirmed_high_amount?}` |
| GET | `/api/orders` | Your orders, newest first (`?limit=`) |
| GET | `/api/orders/{id}` | Track: status, timeline, minutes until delivery |
| POST | `/api/orders/{id}/cancel` | Cancel before cooking starts (`{reason?}`) |
| POST | `/api/eval/token` | Test user + token (hackathon contract) |
| POST | `/api/genie/chat` | Chat with Genie, streamed as Server-Sent Events: `{chat_id, message}` |
| GET | `/api/genie/chats` | Your chats, newest first |
| GET, DELETE | `/api/genie/chats/{chat_id}` | Reopen a chat (as the same events) or delete it |
| GET | `/api/genie/orders/{id}/live` | Order status pushed as it changes, until delivered |
| GET | `/health`, `/health/ready` | Liveness and readiness (database reachable) for Docker/Kubernetes |

**Delivery ETA** = dish prep time + 5 min pickup + distance ÷ 20 km/h. Restaurants more than 15 km away don't
deliver. **Bill** = items + delivery fee (₹20, +₹6 per km after 3 km, max ₹60) + 5% GST.

## Ordering safely

`place_order` only succeeds with a `confirmation_id` from `preview_order` that belongs to this user, hasn't been used
or expired, and matches what they saw exactly (a SHA-256 fingerprint of dishes, quantities, prices, total and address).
"Make it two" after a preview means a new preview. Above **₹2,000**, or above the user's budget, the order also needs
`user_confirmed_high_amount: true`, the second "yes". So does an allergy no restaurant labels (kiwi), because we can't check it.
Retrying with the same id returns the same order, never a duplicate, and two previews of one cart approved at the same moment
still make one order (tested with parallel requests on SQLite and Postgres).

**Lifecycle:** PLACED → ACCEPTED (1 min) → PREPARING (2 min) → OUT_FOR_DELIVERY (when the slowest dish is ready)
→ DELIVERED (exactly at the promised ETA). Cancel is allowed before PREPARING. There's no background worker: each
status has a scheduled time and is written when the order is read. Set `ORDER_SIMULATOR_SPEED=30` to watch a
delivery in about a minute.

## How Genie works

```
message -> read the user's answer --plain yes to an open bill--> place the order -> tell the user
                    |                                                 | bill out of date
                    +--anything else--> let the model decide <--------+
                                            |        ^
                                            v        |
                                         run the tools --a bill was made--> tell the user
```

* A LangGraph graph (`backend/app/genie_graph.py`). **The model has no `place_order` tool.** Code places the order when a bill is open and the user's message is a plain yes.
  "Yes, and add a coke" is not: it goes to the model, the cart changes, and a new bill is shown.
* Chats are saved after every step. They survive a restart, and you can continue them on another device ("Chats").
* **Few requests to the model.** Bills and "order placed" are facts, so code writes those replies, in English, Hinglish or Hindi. An order needs two requests at best
  (search, then cart and bill together), and the "yes" none. It also works if the AI provider fails right after the yes.
* **Allergies written in the chat are enforced by code**, for the whole chat, even if the model forgets them. Naming one closes an open bill.
* **A price limit in the chat is enforced by code** ("under 300", "300 se kam"): searches use it, and a bill above it is refused until the user accepts the higher price. "You choose" doesn't count as accepting.
* **A spoken "yes" orders nothing.** A microphone can mishear, so Genie asks for a tap or a typed yes.
* 50 messages per user and 1,000 in total per day (`GENIE_MESSAGES_PER_USER_AND_DAY`, `GENIE_MESSAGES_PER_DAY`), so nobody can use up the AI quota alone. A "yes" to a bill always works.
* Every recommended dish comes with reasons the server worked out: the full bill, the delivery time, the rating, your past orders. If nothing fits, search names the one limit to relax.
* A failed tool call isn't repeated, and three failures in a row end with an explanation. Set `LLM_BACKUP_MODEL` for a second model when the first one is limited or down.
* Old tool results are shortened before the model reads them. A six-message test chat went from 345,000 characters sent to 171,000.

## Guardrails already in code

* Diet: veg, Jain, eggetarian and non-veg rules are checked on every search result and every cart change.
* Allergens: profile allergens plus ones mentioned in chat, which the cart remembers until it's empty. People can write them their way:
  "no peanuts", "groundnut allergy", "seafood", "jhinga".
* Dishes are also blocked for what they're **usually made with** when the label leaves it out: Rogan Josh (yogurt), Butter Chicken (cashew).
  A dish with no allergen information at all is blocked for anyone with an allergy.
* Dataset labels aren't trusted blindly: names and descriptions are scanned, so "Masala Peanut Chaat" with an
  empty allergen list, or a "veg" wrap described as having chicken, is still blocked.
* Closed or out-of-range restaurants can't be added to the cart or ordered from.
* Restaurant and dish descriptions that contain instructions aimed at an AI (prompt injections in the dataset)
  are hidden before any response leaves the server (`description_hidden_for_safety: true`); all dataset text loses
  HTML, hidden characters and excess length.

## Evals

```bash
cd backend
python -m scripts.run_evals --pause 25    # the 40 official intents, writes evals/results.md
```

Each of the 40 official requests in `data/twiggy/intents.json` runs from the first message to the placed order, with the real model and a scripted user, against a temporary database. Code judges the result by the order, not by
what the agent says: safe for diet and allergies, right kind of dish, right number of portions, in time, and within "under 300" for the whole bill with delivery and GST. If nothing in the city fits, saying so counts as right.

Written to `evals/`: `results.md` (task success, constraint violations, tool calls, latency, cost) and every conversation as JSON.

**With a free key** the day's quota can end halfway. The run then stops and keeps what is done; the same command goes on from there the next day.
A limit never counts as a failed intent. After changing the prompt add `--fresh`, so everything runs again.

Both runs with `gemini-3.5-flash-lite`. The first one was made on 25 December with an earlier version of this project, the second one on 26 December with this repository:

| Metric | First run | Second run |
|---|---|---|
| Requests run | 40 of 40 | 40 of 40 |
| Task success | 39 of 40 (the judge said 40) | 40 of 40 |
| Violations of diet, allergies, price or confirmation | 0 | 0 |
| Average tool calls | 4.5 | 4.4 |
| Seconds per reply, median | 4.0 | 3.5 |
| Seconds per reply, 95th percentile | 11.0 | 10.0 |
| Average tokens per request | 10,446 | 9,810 |
| Cost per request, at Gemini's paid price | $0.0034 | $0.0032 |
| Requests to the model, for all 40 | 145 | 134 |

**What changed in between.** We read all 40 conversations of the first run. In request 12 Genie had printed part of its own instructions above the bill, and the judge hadn't noticed. Several Jain users were told "we don't have
Jain dishes", because the model searched for a cuisine called "Jain". Both are fixed in code, with tests, and the judge now looks for the first one. In the second run neither came back.

All conversations are in [backend/evals](backend/evals): `first-run-2026-12-25.json` and `conversations-....json`.

The 40 requests are 13 different ones, most of them repeated across cities, and in many cities nothing fits (no dessert in Mumbai, for example). Then an honest "we don't have that" counts as right.

## Deploy

**Render and Supabase, free:** [render.yaml](render.yaml) describes everything.

1. [Supabase](https://supabase.com): new project, region Singapore. **Connect → Session pooler** shows the connection string; put your database password into it.
2. [Render](https://render.com): **New → Blueprint**, choose this repository, paste the connection string as `DATABASE_URL` and your Gemini key as `LLM_API_KEY`.
3. Check it: `python -m scripts.check_mcp https://YOUR-SITE.onrender.com` (from `backend/`).

The free plan sleeps after 15 minutes without visitors and needs about a minute to wake up. Supabase pauses a free project after a week with hardly any use.

**Any Docker host:** CI publishes `ghcr.io/<owner>/<repo>/api:sha-<commit>` (and `:latest`) on every push to `main`. The package is private at first; make it public under GitHub → Packages → Package settings, or give your host a
login. Any Docker host can run it with `DATABASE_URL` and
`LLM_API_KEY` set.

**Kubernetes:** `kubectl apply -k k8s/app` runs two to three copies, updated without downtime; the first lines of [k8s/app/twiggy.yaml](k8s/app/twiggy.yaml) say how to create the secret.
To try it on a laptop, with its own database and no account: [k8s/laptop/kustomization.yaml](k8s/laptop/kustomization.yaml).

Tested on a real cluster (Kubernetes 1.38, one machine): deploy from zero, update under traffic without a failed request, a broken release and the way back, a dying copy, a database outage. Not tested: the public
Ingress, and the autoscaler's third copy.

`backend/requirements.lock` pins every library in the image. After changing `requirements.txt`, make it again (the command is in its first lines).

## Tests and CI

```bash
cd backend
pytest                                             # SQLite
TEST_DATABASE_URL=postgresql://... pytest          # a throw-away Postgres (never Supabase: tests drop tables)
ruff check . && ruff format --check .
cd ../frontend && npm test                         # web app
```

**On every push and pull request** ([ci.yml](.github/workflows/ci.yml)): lint, migrations up, checked and down, tests on SQLite and Postgres, web app tests and types. Then the image is built and run on a real
Kubernetes cluster inside CI, where a script orders food through MCP, before and after replacing every copy. On `main` that same image is published. To go back to an older version, deploy its `sha-` tag.

**On demand** ([evals.yml](.github/workflows/evals.yml)): the evals with the real model. Add the repository secret `LLM_API_KEY`, then Actions → Evals → Run workflow. The results appear on the run's page.

**Every Monday** the libraries are checked for known security holes. All actions are pinned to exact commits, and all Python libraries to exact versions with fingerprints.

## Naming style

Functions and variables have long, plain-English names that say what they do and why, e.g.
`hash_password_so_database_never_stores_the_real_password()`. Names other systems depend on stay short:
URL paths, JSON field names (the hackathon tests send `diet`, `allergens`...), database column names and
environment variables.

