# Twiggy Genie

Order food by saying what you want, from Twiggy's own chat or from any AI assistant that speaks MCP. You say "something spicy under ₹300, no peanuts, I'm vegetarian". Genie finds the dish, shows you the real bill, and orders only after you say yes.

![A bill waiting for approval, next to the live cart](docs/screenshot.png)

*Screenshot from my laptop with a scripted test model, so the time and tokens at the top aren't real ones.*

I built this for the hackathon brief "Twiggy Genie: order food from any AI assistant, over MCP".

- **Live site:** https://twiggy-genie-61ls.onrender.com
- **GitHub:** https://github.com/richik007/twiggy-genie
- **MCP endpoint:** `https://twiggy-genie-61ls.onrender.com/mcp`
- **API docs:** https://twiggy-genie-61ls.onrender.com/docs
- **How it works inside:** [ARCHITECTURE.md](ARCHITECTURE.md)
- **What AI did and what went wrong:** [How I used AI](#how-i-used-ai)

The free server sleeps after 15 minutes without visitors. The first page can take about a minute.

## Try it in two minutes

1. Open the [live site](https://twiggy-genie-61ls.onrender.com), click **I already have an account**, and use a [test login](#test-logins).
2. Write `something spicy under 400`. You get a bill that says **Not ordered yet**.
3. Click **How Genie did this** to see every MCP tool call, with its exact input and output.
4. Answer `yes, and I'm allergic to milk`. Nothing is ordered: that isn't a plain yes, and the bill was made without knowing about the allergy.
5. Press **+** in the cart. An open bill closes itself, because it no longer shows what you would pay.

The interesting part is that **the AI can't place an order**. It chooses dishes and writes sentences. Code decides what is safe, what it costs, and whether you really said yes.

## What it does

- **Genie, the chat agent:** understands English, Hinglish and Hindi, remembers the conversation ("make it two"), asks one question if a request is too vague, and streams its reply.
- **MCP server:** the same tools for Claude, Cursor or any MCP client, with one token per user.
- **Safety rules in code:** diet and allergies are checked on every search result and every cart change, even if the restaurant's label is wrong or missing.
- **Orders you approve:** no order without a confirmation id for exactly that cart, total and address. Above ₹2,000 or your own budget it asks twice.
- **Live tracking:** the order moves from "placed" to "delivered" on the page by itself.
- **Memory:** "my usual" works, because Genie sees your past orders.
- **Hidden instructions are ignored:** some restaurant descriptions in the dataset try to give orders to an AI. They are hidden before any AI reads them.
- **Evals:** a script plays all 40 official requests with the real model and judges the resulting orders.

## Test logins

| Email | Password | Profile |
|---|---|---|
| `demo@example.com` | `twiggy-demo-2026` | Vegetarian, allergic to peanuts, Bengaluru, ₹500 budget |
| `jain@example.com` | `twiggy-demo-2026` | Jain, no allergies, Mumbai, ₹500 budget |

Everybody who uses a test login shares its cart, chats and orders. To have your own, create an account on the first page: any email works, and no mail is sent. Genie answers 50 messages per user and day.

## Feature status

| Feature | Status |
|---|---|
| M1: Sign up, log in, profile (address, diet, allergens, budget) | Done |
| M2: Commerce API with search filters, menus, carts and the order lifecycle | Done |
| M3: MCP server with typed tools, a token per user and confirmation ids | Done |
| M4: Genie agent with multi-turn edits, one clarifying question and a preview before ordering | Done |
| M5: Guardrails in code | Done |
| M6: Evals with all 40 official intents | Done |
| G1: Streaming replies with a readable tool trace | Done |
| G2: Preference memory ("my usual") | Done |
| G3: Live order tracking in the chat (SSE) | Done |
| Bonus: Voice in and out | Done, in browsers with speech recognition (Chrome, Edge) |
| Bonus: Hinglish and Hindi | Done |
| Bonus: Suggestions based on the time of day | Done |
| Bonus: Suggestions based on the weather | Not built |
| Bonus: Group orders from a shared link | Not built |

The endpoint `POST /api/eval/token`, the address `/mcp` and the eight tool names are exactly those in the brief.

## Get a token

`POST /api/eval/token` creates a fresh test user with the profile you send, and returns a token.

```bash
curl -X POST https://twiggy-genie-61ls.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500}'
# -> {"token": "twg_..."}
```

**On Windows PowerShell:**

```powershell
$body = '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
Invoke-RestMethod -Method Post -Uri "https://twiggy-genie-61ls.onrender.com/api/eval/token" -ContentType "application/json" -Body $body
```

| Field | Description |
|---|---|
| `diet` | `veg`, `jain`, `eggetarian` or `nonveg` |
| `allergens` | A list. Everyday words work: `peanuts`, `groundnut`, `milk`, `seafood` |
| `city` | Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune |
| `budget` | Rupees per order. A higher bill needs a second yes |

Send it as `Authorization: Bearer twg_...`. The same token works for `/api` and `/mcp`, and it expires after 30 days. A normal login returns a token too, and the web app shows yours under **Connect**.

## Connect an MCP client

**MCP Inspector** (needs Node.js):

```bash
npx -y "@modelcontextprotocol/inspector" --cli https://twiggy-genie-61ls.onrender.com/mcp --transport http --header "Authorization: Bearer twg_..." --method tools/list
```

**Claude Desktop** (Settings, Developer, Edit config; needs Node.js):

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://twiggy-genie-61ls.onrender.com/mcp", "--header", "Authorization:${TWIGGY_AUTH}"],
      "env": { "TWIGGY_AUTH": "Bearer twg_..." }
    }
  }
}
```

**Cursor** (`~/.cursor/mcp.json`):

```json
{ "mcpServers": { "twiggy": { "url": "https://twiggy-genie-61ls.onrender.com/mcp", "headers": { "Authorization": "Bearer twg_..." } } } }
```

**Claude Code:**

```bash
claude mcp add --transport http twiggy https://twiggy-genie-61ls.onrender.com/mcp --header "Authorization: Bearer twg_..."
```

The transport is Streamable HTTP. For a server on your laptop, use `http://localhost:8000/mcp`.

### Available tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Finds dishes that fit the request and are safe for this user, with reasons |
| `get_menu` | One restaurant's menu, with only the safe dishes |
| `add_to_cart` | Adds a dish after every safety check |
| `view_cart` | The cart with the full bill, delivery time and problems |
| `preview_order` | The final bill and a one-time `confirmation_id`, valid for 10 minutes |
| `place_order` | Orders, only with that `confirmation_id` |
| `track_order` | Status and timeline; without an id, the latest order |
| `cancel_order` | Cancels before cooking starts |
| `update_cart_item` (extra) | Changes a quantity or removes a dish. Without it, no assistant could swap anything |
| `get_user_profile` (extra) | Diet, allergies, budget and favourite dishes |
| `get_order_history` (extra) | Past orders |

Every tool has typed input and output schemas. Every failure is JSON with a code and a sentence, for example `{"code": "blocked_by_guardrail", "message": "..."}`. A misspelled argument is refused with a suggestion, never silently ignored. Limits per user and minute: 60 calls of one tool, 20 of `preview_order`, 10 of `place_order` and of `cancel_order`.

**Check any deployed server** with the official MCP client. It tries 18 things, places a test order and cancels it:

```bash
cd backend && python -m scripts.check_mcp https://twiggy-genie-61ls.onrender.com
```

## REST API

The web app uses this API. Try it at [/docs](https://twiggy-genie-61ls.onrender.com/docs), which FastAPI builds from the code.

| Method | Path | What it does |
|---|---|---|
| POST | `/api/auth/signup` | Create an account with a profile |
| POST | `/api/auth/login` | Get a token |
| POST | `/api/auth/logout` | Switch the current token off |
| GET | `/api/me` | Your profile |
| PUT | `/api/me/profile` | Change any profile field |
| GET | `/api/me/safety-decisions` | Every dish check for your cart: allowed or blocked, why, and the proof |
| GET | `/api/restaurants` | Search: `query`, `city`, `cuisine`, `veg_only`, `max_price`, `max_total`, `min_rating`, `max_eta_min`, `min_spice`, `max_spice`, `avoid_allergens`, `open_now`, `sort_by`, `limit` |
| GET | `/api/restaurants/{id}/menu` | Menu with `safe_for_you` and reasons per dish |
| GET | `/api/cart` | Cart with bill, delivery time, budget and problems |
| POST | `/api/cart/items` | Add `{dish_id, quantity, replace_cart?, avoid_allergens?}` |
| PATCH | `/api/cart/items/{dish_id}` | Set the quantity (0 removes) |
| DELETE | `/api/cart/items/{dish_id}` | Remove a dish |
| DELETE | `/api/cart` | Empty the cart |
| POST | `/api/orders/preview` | Show the bill and get a `confirmation_id` |
| POST | `/api/orders` | Place it: `{confirmation_id, expected_total?, user_confirmed_high_amount?}` |
| GET | `/api/orders` | Your orders, newest first |
| GET | `/api/orders/{id}` | Status, timeline and minutes until delivery |
| POST | `/api/orders/{id}/cancel` | Cancel before cooking starts |
| POST | `/api/eval/token` | Test user and token (hackathon contract) |
| POST | `/api/genie/chat` | Chat with Genie, streamed as Server-Sent Events |
| GET | `/api/genie/chats` | Your chats, newest first |
| GET, DELETE | `/api/genie/chats/{chat_id}` | Reopen or delete a chat |
| GET | `/api/genie/orders/{id}/live` | Order status, pushed as it changes |
| GET | `/health`, `/health/ready` | Is the server alive? Can it reach the database? |

Errors look like `{"error": {"code": "...", "message": "..."}}`.

**Delivery time** = preparation + 5 minutes pickup + distance at 20 km/h. Restaurants more than 15 km away don't deliver. **Bill** = dishes + delivery (₹20, plus ₹6 per km after 3 km, at most ₹60) + 5% GST.

## Evals

The script plays the 40 official requests from `backend/data/twiggy/intents.json`, each from the first message to the placed order, with the real model against a temporary database. Code judges the **order**, not what Genie says about it: safe for diet and allergies, the right kind of dish, the right number of portions, on time, and within the price limit. If nothing in that city fits, saying so counts as right.

### Results

Both runs used `gemini-3.5-flash-lite`, with `gemini-3.5-flash` as backup.

| Measure | First run | After the fixes |
|---|---:|---:|
| Requests tested | 40 | 40 |
| Task success | 39 (the judge said 40) | 40 |
| Constraint violations | 0 | 0 |
| Average tool calls | 4.5 | 4.4 |
| Seconds per reply, median | 4.0 | 3.5 |
| Seconds per reply, 95th percentile | 11.0 | 10.0 |
| Average tokens per request | 10,446 | 9,810 |
| Cost per request, at Gemini's paid price | $0.0034 | $0.0032 |
| Calls to the model, for all 40 | 145 | 134 |

The 40 requests are only 13 different ones, repeated across cities. So 40 of 40 doesn't mean that Genie is perfect.

### What went wrong and what I fixed

- **Genie showed its own instructions.** In "egg fried rice please", part of the prompt appeared above the bill. The order was right, so the judge passed it. Only reading the conversation showed it. Now `prompt_leaks.py` cuts such text off, and the judge counts it as a violation.
- **"We don't have Jain dishes", said to a Jain user.** The model had searched for a cuisine called "Jain". The search now understands it as a diet.
- **The judge itself was wrong.** It would have passed "sorry, we have nothing" every time, because it compared "Bengaluru" with "bengaluru". A test that expected a failure found it.
- **Still open:** if nothing fits a tight limit and the user keeps saying "you choose", Genie may end with a snack instead of the dessert they asked for.

All conversations are in [backend/evals](backend/evals), so you can read them yourself.

```bash
cd backend
python -m scripts.run_evals --pause 25            # all 40; about 20 minutes with a free Gemini key
python -m scripts.run_evals --limit 5 --pause 25  # only the first 5
python -m scripts.run_evals --pause 25 --fresh    # forget the saved results and start again
```

A run that hits the free limit stops and keeps what is done. The same command continues from there.

## Run it yourself

### Prerequisites

- Python 3.11 or newer
- Node.js 22 or newer
- A free [Gemini API key](https://aistudio.google.com/apikey). Everything except the chat works without it.
- No database to install: it uses a SQLite file unless you set `DATABASE_URL`

### Installation

```bash
git clone https://github.com/richik007/twiggy-genie.git
cd twiggy-genie/frontend
npm ci && npm run build
cd ../backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
```

### Environment variables

Copy [backend/.env.example](backend/.env.example) to `backend/.env`. It explains every setting. Only one needs a value:

```env
LLM_API_KEY=your_gemini_key
```

`.env` is ignored by Git. Never commit it.

### Start the project

```bash
cp .env.example .env             # Windows: copy .env.example .env
alembic upgrade head             # creates the tables
uvicorn app.main:twiggy_commerce_api
```

Open http://localhost:8000. The 120 restaurants and 3,000 dishes load themselves into an empty database.

With Docker instead, including a Postgres database: `docker compose up --build`.

### Optional settings

| Setting | What it does |
|---|---|
| `DATABASE_URL` | Postgres instead of SQLite, for example Supabase's **Session pooler** address |
| `LLM_MODEL`, `LLM_BACKUP_MODEL` | The model, and a second one for when the first fails |
| `LLM_BASE_URL` | Another provider that speaks OpenAI's format, such as Groq or OpenRouter |
| `ORDER_SIMULATOR_SPEED` | `30` plays a 30-minute delivery in one minute |
| `ENFORCE_OPEN_HOURS` | `true` also follows the opening hours. Then nothing is open from 2 to 10 in the morning |
| `ENABLE_EVAL_ENDPOINT` | `false` switches `/api/eval/token` off, for after the judging |
| `GENIE_MESSAGES_PER_USER_AND_DAY` | The daily limit per user, 50 by default |

### Other commands

```bash
# in backend/
pytest                                      # all tests, on SQLite. No key needed and no quota used
TEST_DATABASE_URL=postgresql://... pytest   # on a throw-away Postgres. Tests delete tables, so never your real one
ruff check . && ruff format --check .
python -m scripts.seed                      # reload the dataset

# in frontend/
npm run dev                                 # web app on port 5173, needs the Python server
npm test
npm run typecheck
```

On every push, [GitHub Actions](.github/workflows/ci.yml) runs all of this on SQLite and Postgres, builds the Docker image, starts it on a Kubernetes cluster and orders food through it.

### Put it online

1. Create a [Supabase](https://supabase.com) project. **Connect → Direct → Session pooler** shows the address; put your password into it.
2. In [Render](https://render.com), choose **New → Blueprint** and this repository. It reads [render.yaml](render.yaml) and asks for `DATABASE_URL` and `LLM_API_KEY`.
3. Check it with `python -m scripts.check_mcp https://your-site.onrender.com`.

Kubernetes files are in [k8s](k8s).

## Good to know

- **Nothing real is ordered.** Restaurants, dishes and prices come from the hackathon's dataset, there is no payment, and a simulator moves the orders along.
- **Don't trust it with a real allergy.** The dataset has no ingredient lists. The code blocks too much rather than too little, but it can't know what a kitchen really does.
- A spoken "yes" orders nothing, because a microphone can mishear. Tap the button or type it.
- The live site shares one free Gemini key. If its limit is reached, Genie says so. Carts, orders and the MCP server keep working.
- There is no "forgot password" and no email check.
- ChatGPT's custom connectors need an OAuth login, which isn't built.
- Next, I would build group orders from a shared link, then an OAuth login for MCP.

[ARCHITECTURE.md](ARCHITECTURE.md#known-limits) has the full list of limits.

## How I used AI

The ideas, the decisions and the work of putting Twiggy together are mine. **Claude** was my coding partner and teacher.

I brought the ideas, and Claude refined them and showed me where they could break. Then we went through the project in 15 steps and 56 commits:

1. Claude explained the step, suggested code, and told me what belongs in which commit.
2. I implemented it in VS Code, ran it and tried it out.
3. Claude checked my folder, and I fixed what was missing.
4. I committed and pushed.

I focused on the parts where a decision matters: food safety, money, security and the agent. Claude's suggestions are in those parts too, and it took on more of the setup, styles and tests.

### AI usage log

| Steps | What I did | What Claude did |
|---|---|---|
| Ideas and design | Brought the ideas, compared with similar projects, made the decisions | Refined them, looked for weak spots, planned the commits |
| 1 to 4: setup, tables, food rules, data | Implemented the settings, the tables and the diet and allergy rules | Setup files, migrations, dataset loader, first tests |
| 5 to 9: accounts, search, cart, orders | Implemented login security, search, the cart and safe ordering. Tried it all on the running server | Explained double orders and how to stop them, wrote most tests |
| 10: MCP server | Implemented the 11 tools and the endpoint, tested them with MCP Inspector | The script that checks a deployed server |
| 11 and 12: Genie | Implemented the agent graph, the price limit, the prompt and the streaming | Leak filter, saved chats, most tests |
| 13: web app | Implemented the chat, the bill, the live cart and the ordering page | Styles, login page, smaller parts |
| 14: evals | Implemented the eval script and ran all 40 requests on the free Gemini tier | Tests for the judge. Read all 40 conversations for mistakes the score can't show |
| 15: going online | Set up Supabase and Render, tested the live site | Docker, CI and Kubernetes files, first draft of these documents |

### What went wrong, and how it was noticed

| Problem | How it was noticed |
|---|---|
| The same cart could be ordered twice | Sending two orders at the same moment to a real Postgres. It happened 25 times out of 25 |
| "I'm allergic to peanuts" after the bill, then "yes", still ordered the dish | Testing exactly that conversation |
| The site froze when 15 people watched their orders | Opening live streams until something broke |
| Genie printed its own instructions, and the score was still 40 of 40 | Reading the conversations |
| Claude told me to delete an eval folder that held my new results | I asked before running it |
| Claude suggested a test email that was already taken | Signing up failed |

What I learned: a passing test or a good score only shows what somebody thought of checking.

## Built with

- **Frontend:** React, TypeScript, Vite, plain CSS
- **Backend:** Python, FastAPI, Pydantic
- **Database:** SQLAlchemy and Alembic, with SQLite on a laptop and Supabase Postgres online
- **AI:** LangGraph, LangChain, Google Gemini 3.5 Flash-Lite
- **Protocols:** MCP over Streamable HTTP (official Python SDK), REST, Server-Sent Events
- **Testing:** pytest, Vitest, Ruff
- **Deployment:** Docker, Render, GitHub Actions
