# Agentic Payments Harness

[![tests](https://github.com/dhanwariagarvit21/payments_harness/actions/workflows/tests.yml/badge.svg)](https://github.com/dhanwariagarvit21/payments_harness/actions/workflows/tests.yml)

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

Every check returns a **signal** with a weight. Hard mandate rules weigh 1.0; behavior signals weigh 0.5–1.0 (a new item, a rare item, or an untrusted device weigh 0.5, while a quantity spike/drop, unusual frequency, or a brand-new category weigh 1.0). A total of 1.0 or more means reauth. Regulatory-style violations block outright. Behavior signals are discounted when the user explicitly asked for the item (intent beats habit). Repeated failed attempts under one mandate also block.

The LLM context match asks whether the item fits the user's original request. It runs last, only when cheaper checks cannot decide, is cached, and every call (match and intake alike) is recorded against a daily cap (`HARNESS_LLM_MAX_CALLS_PER_DAY`). It fails cautiously: an outage or a reached cap adds a weak "unverified" signal and never crashes the harness.

## Run it

The fastest look needs no server and no API key — 15 scripted scenarios
against a throwaway database, with approved purchases paid through the mock
bank and reported back:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m scripts.demo
```

Expected output ends with:

```
PASS r1 ThinkPad X1: expected approve, got approve
PASS r2 MacBook Pro: expected reauth, got reauth
...
PASS r15 MacBook Pro: expected block, got block
15/15 scenarios as expected
```

To run the actual API (Windows PowerShell; on macOS/Linux use
`export HARNESS_ENV=development` etc. instead of `$env:`):

```powershell
$env:HARNESS_ENV = "development"     # local demo only; see Configuration
$env:HARNESS_DATA_REGION = "IN"
python -m scripts.seed_history      # u1's purchase history (safe to re-run)
python -m scripts.gen_pool          # optional: pooled users for the rarity signal
python -m uvicorn harness.main:app --reload
```

`seed_history` and `gen_pool` can run in either order; neither wipes the
other's data. In a second terminal with the venv active:

```powershell
$env:HARNESS_ENV = "development"
python -m mock_agent.agent          # scripted scenarios against the live server
python -m scripts.cli_demo "ThinkPad X1" 900
```

## Tests

```powershell
python -m pytest -v
```

84 tests. Each runs on a fresh temporary database with a fake LLM, so there is no network and no cost. CI (`.github/workflows/tests.yml`) runs the suite plus the demo smoke test on every push and pull request.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /evaluate` | Decide on one purchase (idempotent by `request_id`) |
| `POST /report` | The agent reports paid, failed, refund_requested, or refunded. Transitions are state-checked: repeats and out-of-order reports (e.g. `failed` after `paid`, a second `paid` overwriting the payment source) are rejected with 409 |
| `POST /intake`, `POST /intake/{id}/confirm` | Turn a specific request into a mandate (broad requests are sent back) |
| `GET /overdue` | Debited failures past their turnaround deadline with no refund |
| `GET /audit/verify` | Check the audit log's hash chain |

## Configuration

The harness **fails closed**: unless `HARNESS_ENV` explicitly says
`development`/`test`, it refuses to start without a signing key and an
explicit data region, and it never seeds the demo payment aggregators
(`pa-test`/`pa-demo`). Local demos set `HARNESS_ENV=development` and get a
loud warning that the known dev signing key is in use.

| Variable | Purpose |
|---|---|
| `HARNESS_ENV` | `development`/`test` for local demos; anything else (including unset) is treated as production |
| `ANTHROPIC_API_KEY` | Needed only for the live LLM match and intake. Never commit it |
| `HARNESS_LLM_ENABLED=1` | Turn on the LLM context match (off by default) |
| `HARNESS_LLM_MODEL`, `HARNESS_LLM_MAX_CALLS_PER_DAY` | Model name and daily call cap (default 100; match and intake calls both count) |
| `HARNESS_SIGNING_KEY` | Clearance signing secret. **Required** outside dev/test — there is no usable default |
| `HARNESS_DATA_REGION` | Must be set to `IN` outside dev/test, or the app refuses to start |
| `HARNESS_DB_PATH` | SQLite database path (default `harness.db`) |
| `HARNESS_SEED_DEMO_PAS=1` | Seed the demo PAs outside dev/test (demo seeding only; never in production) |
| `HARNESS_ALLOW_ALTERNATE_REFUND_SOURCE=1` | Allow refunds to a non-original source when the payer opted in. Off by default: the agent's `payer_opted_alternate` flag alone never unlocks it |
| `HARNESS_TAT_HOURS` | Placeholder refund turnaround, to be set from RBI's circular |

## Regulatory mapping

Rules cite the RBI Master Direction on Payment Aggregators (issued 15 September 2025, updated 11 November 2026): paragraphs 10(c)-(f), 11(c), 11(d), 11(g)-(h), 13(e)-(f), 4(j), 16, 9(c), 8(a), and Annexure 1. Each signal's `citation` field says whether it was verified against the text. The e-mandate checks (UMN plus 24-hour pre-debit notice) are implemented, but their citation is marked unverified in `harness/citations.py`. Not yet verified or built: the authorised-PA list (a stub table here) and DPDP consent. This is an engineering project, not legal advice.

## Limitations

- All data is synthetic, so there are no real-world accuracy numbers yet.
- The agent currently sends the mandate inside each request. Production should load the stored, human-confirmed mandate by id.
- No API authentication, and the confirm endpoint must become human-only.
- Clearance signing uses a shared secret. Production would use public-key signatures. Clearances carry a unique `jti`, but single-use enforcement is still the PA's job (the mock bank dedupes by request id in memory only).
- Several compliance inputs are still agent-asserted (`cross_border`, `small_ppi`, `device_trusted`, `category`), and the request timestamp is agent-supplied. Production should derive these server-side. Enum fields (`rail`, `payment_kind`) are validated and normalised, and unknown fields are rejected, so case/typo variants cannot skip checks.
- Weights and thresholds are hand-picked, and one lock plus SQLite are prototype choices.

## Roadmap

Load mandates by id and add API auth, adaptive per-user baselines, a feedback loop from re-auth outcomes, a labeled evaluation (precision, recall, false-alarm rate, ablations on held-out data), and a pilot with a licensed partner.
