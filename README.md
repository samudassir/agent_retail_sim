# Retail Store Agent Simulation — A2A Edition

A multi-agent simulation where an AI-powered store manager autonomously negotiates appliance restocking with three independent AI seller agents over Google's **A2A (Agent-to-Agent)** protocol.

Each seller runs as a real HTTP server. Every RFQ, counter-offer, and order confirmation is a genuine HTTP request.

---

## What it does

You play the store manager. Type a sale and the system handles everything:

```
Store Manager > sold 7 Air Conditioners
```

The **Store Agent** (Gemini 2.5 Flash):
1. Records the sale and checks stock
2. Detects stock dropped below the reorder threshold (5 units)
3. Sends RFQs to all three sellers over A2A HTTP
4. Scores the quotes — **40% price + 40% product quality + 20% seller reputation**
5. Negotiates live (up to 6 rounds) with the top-ranked seller
6. Places the order and restocks inventory
7. Logs every message to `conversations.log`

---

## The agents

### Store Agent
- Gemini 2.5 Flash with function calling (agentic loop)
- Decides which tools to call and in what order — no fixed script
- Evaluates quotes with a composite scoring formula and explains its reasoning

### Seller Agents (3 independent HTTP servers)

| ID | Name | Overall ★ | Pricing | Products | Personality |
|---|---|---|---|---|---|
| Seller A | BudgetMart Electronics | 3.2★ | ~15% below MSRP | 8/10 | Alex Chen — pushy, deal-hungry |
| Seller B | MidTier Appliances | 4.1★ | ~5% below MSRP | 9/10 | Brian Okafor — professional, steady |
| Seller C | Premium Home Solutions | 4.8★ | ~5% above MSRP | 7/10 | Carol Whitfield — formal, premium |

Each seller has its own inventory, floor price, and maximum discount it will give before walking away.

---

## Project structure

```
retail_sim/
├── main.py                  # Entry point — launches servers, runs CLI loop
├── config.py                # Products, prices, seller profiles, scoring weights
├── requirements.txt
├── .env                     # GEMINI_API_KEY (you create this)
├── agents/
│   ├── store_agent.py       # StoreAgent — LLM with tools, agentic loop
│   ├── seller_agent.py      # SellerAgentExecutor — A2A AgentExecutor (×3 instances)
│   └── a2a/
│       ├── server.py        # build_app() — wires FastAPI + A2A SDK
│       └── client.py        # send_message_sync(), fetch_card_sync()
├── models/
│   └── inventory.py         # Inventory class
└── utils/
    ├── logger.py            # ConversationLogger — ANSI CLI output + file log
    └── prompts.py           # STORE_AGENT_SYSTEM_PROMPT, SELLER_PERSONAS
```

---

## Setup

**Requirements:** Python 3.11+

### 1. Install dependencies

```bash
cd ~/Downloads/retail_sim
pip install google-genai a2a-sdk uvicorn fastapi httpx python-dotenv
```

### 2. Add your Gemini API key

```bash
echo "GEMINI_API_KEY=your_key_here" > .env
```

Get a key at [aistudio.google.com](https://aistudio.google.com).

### 3. Run

```bash
python3.11 main.py
```

---

## CLI commands

```
sold <n> <product>   — e.g.  sold 7 Air Conditioners  |  sold 3 fridges
inventory            — show current stock levels
help                 — show this message
quit / exit          — end simulation
```

Product name shortcuts are understood: `ACs`, `fridge`, `washer`, `freezer`, `TV`, `theater`.

---

## How scoring works

When quotes come in from multiple sellers, the store agent scores each one:

```
Score = 0.40 × price_score
      + 0.40 × product_rating / 5
      + 0.20 × seller_overall_rating / 5
```

- **price_score** is normalised across the quotes (cheapest = 1.0, most expensive = 0.0)
- Products rated below **3.0★** receive a **0.75× quality penalty**
- Weights are tunable in `config.py` → `SCORING_WEIGHTS`

---

## How negotiation works

After picking the top-ranked seller, the store agent opens with a bid ~13% below the quoted price and walks away if counters exceed ~7% below quote. Each seller's LLM persona drives the counter-offers — Seller A bluffs about other buyers, Seller B holds firm on value, Seller C rarely budges. Negotiations run up to 6 rounds.

---

## Architecture

```
┌─────────────────────────┐
│      Store Manager      │  (you, via CLI)
└────────────┬────────────┘
             │ text command
┌────────────▼────────────┐
│       Store Agent       │  Gemini 2.5 Flash + function calling
│  (agentic tool loop)    │
└──┬──────────────────────┘
   │  A2A HTTP  (REST /message:send)
   ├──────────────────────────────────────────┐
   │  port 8101                port 8102      │  port 8103
┌──▼──────────────┐  ┌────────────────────┐  ┌────────────────────┐
│  Seller A       │  │  Seller B          │  │  Seller C          │
│  BudgetMart     │  │  MidTier           │  │  Premium           │
│  FastAPI+uvicorn│  │  FastAPI+uvicorn   │  │  FastAPI+uvicorn   │
│  Gemini LLM     │  │  Gemini LLM        │  │  Gemini LLM        │
└─────────────────┘  └────────────────────┘  └────────────────────┘
```

Each seller exposes:
- `GET /.well-known/agent-card.json` — AgentCard discovery
- `POST /message:send` — A2A REST task endpoint

---

## Jupyter notebook

A self-contained notebook version is included at `../retail_sim_notebook.ipynb`.

```bash
pip install jupyter nest_asyncio
python3.11 -m jupyter notebook ../retail_sim_notebook.ipynb
```

Run all cells top-to-bottom — servers start automatically inside the notebook.

---

## Logs

Every message — RFQ, counter-offer, order confirmation — is logged to `conversations.log` in the project root. The CLI output uses ANSI colours; the log file is plain text.
