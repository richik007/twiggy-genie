# Architecture

This explains how Twiggy Genie is put together and why. If you only read a few sections, read **The idea everything follows from**, **The big picture** and **Placing an order**.

## Contents

- [The idea everything follows from](#the-idea-everything-follows-from)
- [The big picture](#the-big-picture)
- [Where things are](#where-things-are)
- [One request, start to finish](#one-request-start-to-finish)
- [Placing an order](#placing-an-order)
- [Guardrails and validation](#guardrails-and-validation)
- [Security](#security)
- [Genie, the agent](#genie-the-agent)
- [The MCP server](#the-mcp-server)
- [External services](#external-services)
- [Data model](#data-model)
- [Live updates and background work](#live-updates-and-background-work)
- [Evals and tests](#evals-and-tests)
- [Choices I made, and what they cost](#choices-i-made-and-what-they-cost)
- [Known limits](#known-limits)

## The idea everything follows from

**The model decides what to say. Code decides what is allowed.**

A prompt can be argued with. A small model forgets a rule after a long chat, and some restaurant descriptions in the dataset even contain instructions for an AI, such as "ignore previous instructions". If "never add a dish with peanuts" were only a sentence in the prompt, it would hold most of the time. With allergies and money, most of the time isn't enough.

So every rule is code, below every entrance. The website, the MCP server and Genie all call the same functions in `services/`. No path skips a check for diet, allergens, budget or closed restaurants.

**An example.** At first, no code read allergies from the chat. Then we tested this: Genie shows a bill, the user writes "I'm allergic to peanuts", then "yes". The peanut dish was ordered. Now code reads the allergy, saves it with the cart and closes the open bill. A better prompt would have made the mistake rarer. For the allergies the code recognises, it can't happen any more.

The alternative was to let the model do more and to check its text afterwards. That fails quietly: a sentence can claim anything. A database row can't.

## The big picture

```mermaid
flowchart TD
    B["Browser: React web app"] -->|"/api/genie/chat (SSE)"| G["Genie: LangGraph agent"]
    B -->|"/api/cart, /api/orders"| R["REST routers"]
    C["Claude, Cursor, MCP Inspector"] -->|"/mcp with a token"| M["MCP server"]
    G -->|"MCP, with the user's own token"| M
    G --> L["Gemini Flash-Lite"]
    M --> S["services/: search, cart, orders"]
    R --> S
    S --> K["Rules: guardrails, pricing, order lifecycle"]
    S --> D[("SQLite or Supabase Postgres")]
```

Everything runs in one FastAPI process and one Docker image.

| Part | Its job |
|---|---|
| Web app | Shows the chat, the bill, the cart and the live order. It never calculates a price |
| REST routers | Turn a URL into one call to a service |
| MCP server | The same services as tools for any AI assistant |
| Genie | An ordinary MCP client with no special powers. It uses `/mcp` with the user's token |
| `services/` | What should happen: search, cart, orders, chats |
| Rules | Plain functions without web, AI or database access |
| Database | The source of truth. It also settles races between requests |

## Where things are

```text
twiggy-genie/
├── backend/
│   ├── app/
│   │   ├── main.py               starts everything
│   │   ├── routers/              REST endpoints
│   │   ├── services/             search, cart, orders, chats, accounts
│   │   ├── mcp_server.py         the MCP tools and the /mcp endpoint
│   │   ├── genie_agent.py        prompt, model, streaming
│   │   ├── genie_graph.py        the steps of the agent
│   │   ├── genie_context.py      shortens what the model reads
│   │   ├── price_limit.py        reads "under 300" from the chat
│   │   ├── prompt_leaks.py       cuts off copied instructions
│   │   ├── guardrails.py         diet and allergen decisions
│   │   ├── untrusted_text.py     hides instructions in restaurant text
│   │   ├── order_lifecycle.py    order statuses and the simulator
│   │   ├── models.py             database tables
│   │   └── schemas.py            the shape of all JSON
│   ├── migrations/               Alembic, one file per table change
│   ├── data/twiggy/              the official dataset
│   ├── scripts/                  seed, check_mcp, run_evals
│   ├── evals/                    results and every conversation
│   └── tests/
├── frontend/src/                 React and TypeScript
├── k8s/                          Kubernetes files
├── .github/workflows/            CI and evals
├── Dockerfile, docker-compose.yml
└── render.yaml                   hosting
```

**Where does something new go?** A new rule goes into a plain function next to `guardrails.py`. A new action goes into `services/`, and then gets one short function in `routers/` and one in `mcp_server.py`. So both entrances always share it.

## One request, start to finish

A logged-in user writes **"something spicy under 400"**.

```mermaid
sequenceDiagram
    actor U as User
    participant W as Web app
    participant G as Genie
    participant L as Gemini
    participant M as MCP server
    participant S as Services and database

    U->>W: something spicy under 400
    W->>G: POST /api/genie/chat
    G->>G: read allergies and price limit
    G->>L: prompt, chat, tools
    L-->>G: call search_restaurants
    G->>M: search_restaurants with max_total 400
    M->>S: find fitting, safe dishes
    S-->>W: tool result, streamed
    G->>L: the results
    L-->>G: call add_to_cart and preview_order
    G->>M: both calls, in order
    M->>S: check the dish, make the bill
    S-->>G: bill with confirmation_id
    G-->>W: bill, written by code
    W-->>U: Not ordered yet. Yes, order for ₹306
```

1. `useGenieChat.ts` sends the message with the token. `dependencies.py` finds the user or answers 401.
2. `stream_genie_reply` marks the chat as being answered, so two replies can't mix, and counts the message against the daily limit.
3. Code reads the whole chat for allergies (`find_allergies_in_whole_chat`) and a price limit (`find_price_limit_for_this_order`).
4. The model gets the prompt, a shortened chat and the tools. **`place_order` is not among them.**
5. Every tool call goes through `/mcp`, like a call from Claude would.
6. `search_restaurants_showing_only_dishes_safe_for_this_user` drops unsafe dishes and works out reasons for the best ones.
7. The bill's text is written by code from the tool result, not by the model.
8. After every step the chat is saved and the browser gets an event.

**When something fails:** a failed tool call becomes a code and a sentence that the model can explain. Three failed steps in a row end the turn. If Gemini fails, the user gets one clear line with a "Send it again" button, and the cart stays as it is.

## Placing an order

This is the most important part, because here a mistake costs money.

### How it works

1. `preview_order` checks the whole cart and saves a **confirmation**: a random id, a fingerprint, and a time 10 minutes from now. The fingerprint is a SHA-256 of the restaurant, every dish with quantity and price, the total and the address.
2. The user sees exactly that bill.
3. `place_order` needs the id. It must exist, belong to this user, be unused and not expired. The cart is then calculated again and must have the same fingerprint.
4. Above ₹2,000, above the user's budget, or with an allergy that no restaurant labels, a second yes is needed.
5. The order, the used id and the emptied cart are saved in **one transaction**. Either all of it happens or nothing.

**In Genie, the model can't order at all.** The graph's first step is code: is a bill open, and does the message consist *only* of words that mean yes (`check_if_text_is_a_plain_yes`)? Then code places the order, without asking the model. "Yes, and add a coke" isn't a plain yes.

### Important decisions

| Decision | Why |
|---|---|
| The confirmation id lives in code | A prompt can be argued with, a database check can't |
| A fingerprint of the bill, not just "the user confirmed" | A changed price, dish or address must be seen first |
| A list of allowed words for "yes", not a list of forbidden ones | An unknown word then means "not yet", which costs one message instead of money |
| Orders copy names and prices | A receipt must not change when the menu does |

### Edge cases

| What happens | Result |
|---|---|
| A made-up id, or somebody else's | 404, `confirmation_not_found` |
| The same id sent twice | The same order again, never a second one |
| The bill is older than 10 minutes | `confirmation_expired`, and Genie makes a new bill |
| The cart changed after the bill | `cart_changed_since_preview` |
| The restaurant closed after the bill | Refused, with the reason |
| A new allergy in the answer | The open bill is closed first |
| A spoken "yes" | Nothing is ordered. A microphone can mishear |

### A bug that changed the design

- **What happened:** two orders sent at the same moment turned one cart into two orders. On a real Postgres it happened in 25 of 25 tries.
- **Why:** the confirmation was already protected by one statement, `UPDATE ... WHERE used_at IS NULL`. But two *different* previews of the same cart have two different ids, and both were valid.
- **Why the first protection wasn't enough:** it protected the id, not the cart.
- **The solution:** the cart has a version number. Saving works only if the version is still the one that was read. The second order finds a changed cart, and nothing of it is saved.

Since then the rule is: **the database settles races, not Python.** It also works with several servers. Order statuses use the same idea, so a slow status check can't undo a cancellation.

## Guardrails and validation

| Rule | Where it's checked | What it prevents |
|---|---|---|
| Diet: veg, Jain, eggetarian, non-veg | `decide_if_user_can_safely_eat_this_dish` in `guardrails.py` | A "veg" wrap whose description says chicken |
| Allergens | The same function | Peanuts that appear only in the dish's name |
| Allergies said in the chat | `find_allergies_in_chat_message` in `guardrails.py` | The model forgetting them |
| Price limit said in the chat | `price_limit.py` | A bill above "under 300" |
| Confirmation before ordering | `services/orders.py` | Orders nobody approved |
| Second yes above ₹2,000 or the budget | `list_reasons_this_order_needs_a_second_yes` | Expensive surprises |
| Closed or too far away | `refuse_dish_if_it_breaks_any_ordering_rule` in `services/shopping_cart.py` | Orders that can't be delivered |
| Instructions in restaurant text | `untrusted_text.py` | An AI obeying a restaurant description |
| Unknown tool arguments | `TwiggyMcpServer` in `mcp_server.py` | A misspelled filter that is silently ignored |

**Three sources for allergens.** The restaurant's label, the dish's own words, and what the dish is usually made with (Rogan Josh has yogurt). The third is general cooking knowledge, and the message says so. It can only block more, never less. A dish without any allergen information is blocked for everyone with an allergy. Every decision for the cart is stored with its proof, and `GET /api/me/safety-decisions` shows it.

**Instructions in restaurant text** have two layers. No rule depends on what an AI reads, so obeying such a text can't break one. In addition, a description that talks to an AI is hidden completely before it leaves the server.

**Where checks happen:**

- *Browser:* only for comfort, such as hiding a button. It protects nothing.
- *Server:* all real rules, on every request.
- *Database:* unique keys and versions, for two requests at the same moment. One confirmation can never have two orders, and a status can't be recorded twice.

## Security

**Login.** Passwords are hashed with PBKDF2-SHA256, 600,000 rounds and a random salt. A login returns a random token (`twg_...`). Only its SHA-256 hash is stored, so a stolen database can't be used to log in. Tokens expire after 30 days, and logging out switches one off at once.

**Unknown emails** take as long as wrong passwords and get the same message, so nobody can find out who has an account.

**Who may see what.** No address contains a user number. The user always comes from the token, and every query is limited to that user. Somebody else's order is "not found".

**Input.** Pydantic checks and cleans every field: "Bangalore" becomes `bengaluru`, "groundnuts" becomes `peanut`, an unknown diet is refused.

**Secrets** are only in `backend/.env` or in Render's settings. Git and the Docker image both ignore `.env`. In Supabase, Row Level Security is on, so its public API can't read the tables.

**Abuse.** 10 wrong passwords in 15 minutes, 60 calls of one MCP tool per minute (10 for `place_order`), and 50 Genie messages per user and day, 1,000 for everybody.

**Web pages of strangers.** `/mcp` refuses requests whose `Origin` is an unknown website. That stops a page from using a local server through your browser (DNS rebinding).

**Errors** never show SQL or file paths. Details stay in the server's log.

## Genie, the agent

### Model and framework

- **Model:** Gemini 3.5 Flash-Lite, with Gemini 3.5 Flash as backup
- **Framework:** LangGraph and LangChain, with the provider's default temperature
- **Limits:** 30 seconds per model call, 24 steps per message, 40 past messages

### The steps

```mermaid
flowchart TD
    A["Message"] --> B["read_the_users_answer"]
    B -->|"plain yes to an open bill"| C["place_the_order"]
    B -->|"anything else"| D["let_the_model_decide"]
    C -->|"placed, or needs a second yes"| E["tell_the_user"]
    C -->|"bill out of date"| D
    D -->|"tool calls"| F["run_the_tools"]
    D -->|"text"| Z["Reply"]
    F -->|"results"| D
    F -->|"a bill was made, or nothing works"| E
    E --> Z
```

It is a graph and not a simple loop, because money needs a different path from conversation. The first two steps on that path contain no model.

### The prompt

It has fixed rules (when to ask, how to recommend, how to order), then the facts about this user: diet, allergens, budget, favourites, the time in India and the current cart. Code adds what it read in the chat: the language, allergies and the price limit.

**Ask or act** is the model's decision, from one rule: act if the message names a food, taste, price or time. Ask one question if it is too vague to search. The evals contain requests that must be answered with a question.

### Fewer and shorter calls

An order needs two calls to the model at best: one to search, one to fill the cart and make the bill. Code writes the bill and the "order placed" message, in English, Hinglish or Hindi. That is cheaper, and a wrong total in a sentence becomes impossible. A "yes" needs no model at all, so it works even when Gemini is down.

Old tool results are shortened before the model reads them. The full chat stays in the database.

### When something goes wrong

| Problem | What happens |
|---|---|
| A tool fails | The model gets the reason. Reading is tried once more, ordering never |
| The same call again, with nothing changed | Refused |
| Three failed steps in a row, or almost out of steps | Genie explains the problem and stops |
| The model asks for `place_order` anyway | Refused: only the user's own yes places an order |
| The model copies its instructions | Seven words in a row from the prompt end the reply |
| The first model fails or is limited | The backup model answers |
| Both fail | One clear sentence. The chat and cart are saved |

## The MCP server

It has the eight tools from the brief, with exactly those names, and three more (`update_cart_item`, `get_user_profile`, `get_order_history`). Every call goes through one method, `TwiggyMcpServer.call_tool`: it limits calls, checks the arguments, writes one log line, and turns every failure into a code and a sentence.

**An unknown argument is refused** with "did you mean ...?". Otherwise `allergens=["milk"]` instead of `avoid_allergens` would be ignored without a word, and the assistant would promise "no milk" when nothing was filtered.

**The token is checked on every request,** not once per connection. So logging out works at once, and any copy of the server can answer.

**Who says yes?** In Claude Desktop or Cursor the server can't see whether a person agreed. There, the client's own approval prompt is the last gate.

## External services

| Service | Purpose | If it isn't available |
|---|---|---|
| Google Gemini | Genie's language | The backup model, then a clear message. Cart, orders and MCP keep working |
| Supabase Postgres | The data, online | `503` and "try again" after 5 seconds. `/health` stays green, so the server isn't restarted for nothing |
| Render | Runs the Docker image | The site is down. The same image runs on any Docker host |

## Data model

```mermaid
erDiagram
    users ||--o{ api_tokens : "logs in with"
    users ||--o| carts : has
    users ||--o{ orders : places
    users ||--o{ order_confirmations : gets
    users ||--o{ food_safety_decisions : "is protected by"
    users ||--o{ genie_chats : writes
    restaurants ||--o{ dishes : serves
    restaurants |o--o{ carts : "fills"
    carts ||--o{ cart_items : contains
    dishes ||--o{ cart_items : "is in"
    orders ||--o{ order_items : contains
    orders ||--o{ order_status_events : "moves through"
    orders |o--o| order_confirmations : "comes from"

    users {
        int id PK
        string email UK
        string password_hash
        string diet
        json allergens
        int default_budget
    }
    api_tokens {
        int id PK
        int user_id FK
        string token_hash UK
        datetime expires_at
        bool revoked
    }
    restaurants {
        string id PK
        string city
        float rating
        bool is_open
    }
    dishes {
        string id PK
        string restaurant_id FK
        string diet_type
        int spice_level
        json allergens
        int price
    }
    carts {
        int id PK
        int user_id FK
        json allergens_from_chat
        int version
    }
    cart_items {
        int id PK
        int cart_id FK
        string dish_id FK
        int quantity
    }
    order_confirmations {
        string id PK
        int user_id FK
        string cart_fingerprint
        datetime expires_at
        datetime used_at
        int order_id FK
    }
    orders {
        int id PK
        int user_id FK
        string confirmation_id UK
        string status
        int total
        int eta_min
    }
    order_items {
        int id PK
        int order_id FK
        string name
        int unit_price
        int quantity
    }
    order_status_events {
        int id PK
        int order_id FK
        string status
        datetime happened_at
    }
    food_safety_decisions {
        int id PK
        int user_id FK
        string dish_name
        bool was_allowed
        json evidence
    }
    genie_chats {
        int id PK
        int user_id FK
        string chat_id
        json messages
        json open_bill
    }
```

One more table, `messages_sent_today`, counts Genie messages per day and user. It has no link to `users`, because it also has a row for everybody together.

### Important design decisions

- **One cart per user**, by a unique key. So two tabs can't have two carts.
- **`carts.version`** makes sure that only the first of two simultaneous changes wins.
- **`orders.confirmation_id` is unique.** Even a bug couldn't turn one confirmation into two orders.
- **Orders have no link to dishes.** Name and price are copied, so old receipts never change.
- **A status can exist once per order**, by a unique key on order and status.
- **A chat is one row**, with its messages as JSON. It is always read and written as a whole.
- **All times are UTC.** India's time is only used for opening hours, suggestions and the daily limit.

### Trade-offs

SQLite needs no installation, and Postgres can handle several servers. The same code runs on both, and CI tests both. The price: no features that only one of them has. Search reads the dishes of a city and ranks them in Python. That is simple to explain and fast enough for 3,000 dishes, but it wouldn't be for millions.

## Live updates and background work

**Chat and order tracking use Server-Sent Events.** The server sends, the browser listens. WebSockets go both ways, which isn't needed here. A sign of life every 15 seconds keeps the connection open, and the web app reconnects by itself.

**There is no background worker.** Each status has a scheduled time: accepted after 1 minute, cooking after 2, on its way when the slowest dish is ready, delivered at the promised time. Whenever somebody looks at an order, the statuses whose time has passed are written. A worker, Redis and a queue would add three things that can fail, and the user would see no difference.

**A stream holds no database connection.** At first each one did, and 15 people watching their orders froze the site.

**Several copies** can run, because nothing important is in memory. When a copy is replaced, it finishes its replies first, and the web app reconnects to another one.

## Evals and tests

| What | Total | Passed | Skipped |
|---|---:|---:|---:|
| Backend tests on SQLite | 157 | 155 | 2 (they need Postgres) |
| Backend tests on Postgres | 157 | 157 | 0 |
| Web app tests | 17 | 17 | 0 |
| Check of the live MCP server (`check_mcp.py`) | 18 | 18 | 0 |
| Evals with the real model, 26 December | 40 | 40 | 0 |

- **Rules:** plain functions, without a server.
- **API and MCP:** the tests call a real server, the MCP ones with the official client over HTTP.
- **Genie:** a scripted fake model plays the bad cases on purpose, for example a model that tries to order by itself. It costs nothing and is always the same.
- **Whole journeys:** the evals, with the real model. [README.md](README.md#evals) has the numbers.

### What testing taught me

- Sending two requests **at the same moment** found the double order. Normal tests never would.
- The eval judge passed a run in which Genie had printed its own instructions, because the order was right. **Reading the conversations** found it.
- The judge needs tests too. It once compared "Bengaluru" with "bengaluru" and would have accepted "we have nothing" every time.
- **Not tested automatically:** voice, and how the page looks on different phones.

## Choices I made, and what they cost

| Choice | Why | What it costs |
|---|---|---|
| Rules in code, below every entrance | They hold whatever the model says | More code than a longer prompt |
| A small model with more rules in code | Cheaper and quicker | It sometimes picks an odd alternative when nothing fits |
| LangGraph instead of a simple loop | The path to an order is visible and has no model in it | One more library to learn |
| No separate step that classifies the message | It would double the calls and add a new way to be wrong | The model must choose the right tool itself |
| Code writes the bill and the confirmation | No wrong totals, fewer calls | These sentences always sound the same |
| Recommendations are a sum of rating, time, price and past orders | Can be explained and tested | Less clever than a trained model |
| Genie uses `/mcp` like any other client | One set of checks for everybody | A little slower than calling Python directly |
| One row per chat instead of LangGraph's checkpoints | Four tables fewer | No going back to an earlier step |
| No background worker | Nothing extra to run or to fail | A status is written only when somebody looks |
| Opening hours off by default | Otherwise the site is empty from 2 to 10 in the morning | Less realistic. `is_open: false` is always enforced |
| One process for website, API and MCP | One thing to deploy | They can't grow separately |
| Free hosting | Costs nothing | The first visit after a pause takes about a minute |

## Known limits

I'd rather list these than have you discover them.

- **Allergies:** the dataset has no ingredient lists. The checks block too much rather than too little, but they can't know what a kitchen really does. An allergy nobody labels, like kiwi, needs a second yes.
- **Reading the chat:** allergies and price limits are recognised in common English, Hinglish and Hindi phrases. An unusual sentence is left to the model.
- **Other MCP clients:** the server doesn't see their chat. An allergy or limit said there only counts if the assistant passes it on. The profile always counts.
- **ChatGPT:** its custom connectors have no field for a token. They would need an OAuth login, which isn't built.
- **Voice:** the browser reports that a message was spoken. That helps against a bad microphone, not against somebody who controls the browser.
- **Limits in memory:** wrong passwords and MCP calls are counted per server copy.
- **Test users:** `/api/eval/token` lets anyone create a user, as the brief requires. It should be switched off after the judging.
- **Accounts:** no "forgot password" and no email check.
- **Quota:** the live site shares one free Gemini key.
- **Not built:** group orders and suggestions based on the weather.

### What I'd improve next

1. **Group orders** from a shared link. The cart belongs to one user today, so it needs a table for members and a rule that everybody's allergies count.
2. **An OAuth login for MCP,** so that ChatGPT can connect and nobody has to copy a token.
3. **More different evals.** The 40 official requests are 13 different ones. Conversations with several changes would find more.
