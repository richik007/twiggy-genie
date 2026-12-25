# Twiggy Genie

Order food from any AI assistant over MCP. One server will give you:

1. **Genie web app** at `/`: chat, every tool call explained, a bill to approve, live cart and order tracking.
2. **MCP server** at `/mcp`: the same tools for Claude, Cursor or any MCP client, one bearer token per user.
3. **Commerce API** at `/api`: restaurants, menus, carts, orders.

This project is being built step by step.

## Set up

Needs Python 3.11+.

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python check_dataset.py
```

## Data

The official dataset (120 restaurants, 3,000 dishes, 40 intents) is in `backend/data/twiggy/`.
