# Agentic Payments Harness

A decision layer between an AI shopping agent and a licensed payment provider. The user gives the agent a **mandate** (what it may buy, how much, until when). For every purchase the agent proposes, the harness answers **approve**, **reauth** (ask the user), or **block**, and explains why, citing the rule behind each signal.

**The harness never touches money.** On approval, it returns a signed, 10-minute **clearance**. Only a licensed payment aggregator moves funds, and the mock bank in this repo refuses to pay without a valid, matching clearance. A test fails if anything in `harness/` imports the bank or calls a charge function.

```
user text -> intake gate -> mandate (a human confirms it)
agent -> POST /evaluate -> harness -> decision + directives + clearance
agent + clearance -> licensed PA (mock_bank) -> money moves
agent -> POST /report (paid/failed/refund) -> harness records the outcome
```

## How a decision is made

| Stage | Checks | Result |
|---|---|---|
| 1. Consent and spend policy | price limit, category, expiry, total budget, item list, fee itemization | reauth |
| 2. Payee and PG boundary | authorised PA, merchant ID and MCC, escrow-style routing, onboarded marketplace seller | block |
| 3. Rail and credentials | card data scrubbed from every field, no ATM PIN for card-not-present, recurring mandate rules | block |
| 4. Cross-border and risk | 25 lakh cap, no small PPIs, reporting metadata; user history and behavior; device posture; LLM context match | block, or weighted doubt |
| 5. Audit and clearance | hash-chained decision log, signed clearance, directives for the agent | |
| 6. Refunds and disputes | refunds locked to the original source, failure reason codes, turnaround deadlines | |

Every check returns a **signal** with a weight. Hard mandate rules weigh 1.0, soft behavior signals weigh 0.5, and a total of 1.0 or more means reauth. Regulatory-style violations block outright. Behavior signals are discounted when the user explicitly asked for the item (intent beats habit). Repeated failed attempts under one mandate also block.

The LLM context match asks whether the item fits the user's original request. It runs last, only when cheaper checks cannot decide, is cached, capped per day, and fails cautiously: an outage adds a weak "unverified" signal and never crashes the harness.

## Run it (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m scripts.gen_pool
python -m scripts.seed_history
python -m uvicorn harness.main:app --reload
```

In a second terminal with the venv active:

```powershell
python -m mock_agent.agent     # scripted scenarios, PASS/FAIL against expected decisions
python -m scripts.demo         # colored decision table
```

## Tests

```powershell
python -m pytest -v
```

Each test runs on a fresh temporary database with a fake LLM, so there is no network and no cost.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /evaluate` | Decide on one purchase (idempotent by `request_id`) |
| `POST /report` | The agent reports paid, failed, refund_requested, or refunded |
| `POST /intake`, `POST /intake/{id}/confirm` | Turn a specific request into a mandate (broad requests are sent back) |
| `GET /overdue` | Debited failures past their turnaround deadline with no refund |
| `GET /audit/verify` | Check the audit log's hash chain |

## Configuration

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Needed only for the live LLM match and intake. Never commit it |
| `HARNESS_LLM_ENABLED=1` | Turn on the LLM context match (off by default) |
| `HARNESS_LLM_MODEL`, `HARNESS_LLM_MAX_CALLS_PER_DAY` | Model name and daily call cap |
| `HARNESS_SIGNING_KEY` | Clearance signing secret (change the dev default) |
| `HARNESS_DATA_REGION` | Must be `IN` for the audit log to start |
| `HARNESS_TAT_HOURS` | Placeholder refund turnaround, to be set from RBI's circular |

## Regulatory mapping

Rules cite the RBI Master Direction on Payment Aggregators (issued 15 September 2025, updated 11 November 2026): paragraphs 10(c)-(f), 11(c), 11(d), 11(g)-(h), 13(f), 4(j), 16, 9(c), 8(a), and Annexure 1. Each signal's `citation` field says whether it was verified against the text. Not yet verified or built: the authorised-PA list (a stub table here), the e-mandate 24-hour pre-debit rule, and DPDP consent. This is an engineering project, not legal advice.

## Limitations

- All data is synthetic, so there are no real-world accuracy numbers yet.
- The agent currently sends the mandate inside each request. Production should load the stored, human-confirmed mandate by id.
- No API authentication, and the confirm endpoint must become human-only.
- Clearance signing uses a shared secret. Production would use public-key signatures.
- Weights and thresholds are hand-picked, and one lock plus SQLite are prototype choices.

## Roadmap

Load mandates by id and add API auth, adaptive per-user baselines, a feedback loop from re-auth outcomes, a labeled evaluation (precision, recall, false-alarm rate, ablations on held-out data), and a pilot with a licensed partner.
