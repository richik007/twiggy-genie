# Architecture

```
 Browser (React) ──/api/genie/chat (SSE)──► Genie (LangGraph) ──► LLM (Gemini, Groq, OpenRouter)
        │                                        │ MCP, with the user's own token (in-process)
        │ /api/cart, /api/orders                 ▼
        │                 Claude, Cursor ──► /mcp server
        ▼                                        ▼
      REST routers ───────────────► services/ ◄──┘   search, cart, orders
                                       │
                                       ▼
                     guardrails.py, pricing.py, order_lifecycle.py ──► SQLAlchemy ──► SQLite / Supabase
```

Everything runs in one FastAPI process and one Docker image.

## Decisions

**Rules live below every entrance.** REST, MCP and Genie all call `services/`, so no path skips a diet, allergen, budget
or opening-hours check.

**The confirmation id lives in code.** `place_order` needs an unused, unexpired id from `preview_order`, issued to the same
user for exactly the same cart, total and address. A prompt can be argued with; this check can't.

**The database settles races, not Python.** Three small guards, no locks and no queue: a confirmation is claimed with one
`UPDATE ... WHERE used_at IS NULL`; a cart has a version number, so two requests can't both order it; an order's status only changes with
`UPDATE ... WHERE status = <what we saw>`, so a slow tracking request can't undo a cancellation.

**Three sources for allergens.** The label, the dish's own words, and what the dish is usually made with. The third is our cooking knowledge, not
restaurant data, and the message says so. It can only block more, never less. Every decision is stored with its proof.

**No background worker for order statuses.** Each status has a scheduled time, written when someone looks. A worker, Redis and a queue would add
three things that can fail and change nothing the user sees.

**In Genie, the model can't order at all.** The server can't know whether a human typed "yes" or a model made it up. So Genie's model isn't given the `place_order` tool. The graph's first step
is code: is a bill open, and does the user's message consist only of words that mean yes? Then code places the order. Above ₹2,000 (or the user's budget) two such messages are needed. Other MCP clients have
their own approval prompts instead.

**The model isn't asked for what we already know.** The bill and the "order placed" message come from tool results, so code writes them. That saves three of five requests per order, and a wrong total
in a sentence becomes impossible. The price: these replies always sound the same. The model still explains its choice of dish and everything that goes wrong.

**A graph, not a swarm, and no intent classifier.** Five steps, one model. Asking the model to classify every message first would double the calls and add a new way to be wrong; the tool it picks already is its answer. The
only decision that spends money is made by code.

**An allergy said in the chat isn't left to the model.** Code reads it from the user's own words and adds it to every tool call. The reader is a safety net: it knows common phrasings in English,
Hinglish and Hindi, not every possible sentence, and the model still reads the message too.

**A price limit isn't left to the model either.** After a few empty searches a small model forgets "under 150" and offers something dearer. Code reads the limit, adds it to every search and refuses a bill above it. It goes up only
when the user names a higher one or says yes to a price Genie has shown.

**Copied instructions are cut off by code.** A small model sometimes repeats its prompt. Seven words in a row from the prompt end the reply, and the stream stays ten words behind so that nothing of it is shown.

**A small model, and more rules in code.** Genie runs on Gemini Flash-Lite: it's cheaper and quicker, with the bigger Flash as backup. What a small model gets wrong (language, limits, allergies) is worked out by code and
told to it.

**Opening hours are off by default.** The dataset's README names one rule: `is_open: false` takes no orders. That's always enforced. The hours (mostly 10:00 to 23:00) are a setting, because otherwise the site is empty every night.

**Recommendations are a sum, not a model.** Rating, restaurant, past orders, waiting time and budget. It can be explained and tested, and there's no order history to train on.

**One pass gives results and suggestions.** Each dish gets the list of limits it breaks: none means it fits, exactly one makes it a suggestion. Diet and allergens are never on that list.

**The model reads a shortened chat.** The database and the web app keep everything.

**Chats are one row each, not checkpoints.** LangGraph's own checkpointer writes the whole state after every step into four tables, over its own connections. We need the chat as it is now, so we save that.

**Several copies, no shared memory.** Chats, carts and orders live in the database, so any copy can answer any request. Copies that start together take turns through a Postgres advisory lock. A copy that is replaced keeps serving
for five seconds, ends its live streams, finishes its replies and exits; the web app reconnects to another one.

**CI publishes what it tested.** The image is built once, ordered through on a real cluster, and that very file is uploaded. Third-party code in the pipeline is pinned to commits and kept to five actions by GitHub itself.

**Streams hold no database connection.** A live order stream lasts until delivery. With one connection each, fifteen viewers froze the site.

**Ask or act** is decided by the model from the prompt's rule: act if the message names a food, taste, price or time; ask one
question if it is too vague to search. The `clarify` evals measure it.

**Genie is an ordinary MCP client.** It uses `/mcp` with the user's token and gets no special powers. The requests stay inside the process, so a server that no longer accepts connections can still finish its chats.

**MCP errors are written for a model.** One method, `TwiggyMcpServer.call_tool`, sees every call. It limits calls per user and tool, writes one log line, and turns
every failure into a code and a sentence. An argument the tool doesn't know is refused with "did you mean...?", because an ignored
`allergens=["milk"]` would be a silent safety hole.

**The Origin is checked, not the hostname.** A browser page from an unknown site gets 403, which stops DNS rebinding. The SDK's stricter hostname list would
lock out every assistant if one hostname were missing after a deployment.

**The web app believes tools, not the model.** The bill and the "placed" card are drawn from tool results. A reply that only claims an order was placed
shows no card. The approve button sends a chat message, so it passes the same checks as a typed "yes".

**Injected restaurant text** is hidden before any response leaves the server, and obeying it could not break a rule anyway.

## Known limits

- An allergy mentioned only in chat depends on the model passing `avoid_allergens` once; the cart remembers it after that. Allergies in the
  profile don't depend on the model at all.
- The dataset has no ingredient lists. Scanning words and usual recipes blocks too much rather than too little, but it can't know what a
  particular kitchen does. An allergy nobody labels (kiwi) needs a second yes.
- Price limits are read from common phrases in English, Hinglish and Hindi. An unusual one is left to the model. MCP clients have to pass `max_total` themselves: the server doesn't see their chat.
- That a message was spoken is reported by the browser. It protects from a bad microphone, not from someone who controls the browser.
- Login attempts and MCP calls are counted in memory, so each server copy counts its own.
- MCP uses bearer tokens, as the brief asks. Claude, Cursor and Claude Code can send one. ChatGPT's custom connectors have no field for it: they'd need
  an OAuth login, which isn't built.
- The server can't see whether a human or the model said "yes" in Claude Desktop or Cursor. Their own approval prompt is the last gate.
- `/api/eval/token` lets anyone create a user, as the brief requires. Set `ENABLE_EVAL_ENDPOINT=false` after judging.

