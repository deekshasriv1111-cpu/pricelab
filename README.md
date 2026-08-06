# PriceLab

**Live simulator:** [pricelab.vercel.app](https://pricelab.vercel.app) · **Prices and routing from [EvalKit](https://github.com/deekshasriv1111-cpu/evalkit)**

Unit-economics and pricing simulator for LLM-powered features: what a request costs,
what to charge for it, where it breaks even, and which input actually moves the margin.

Every other project in this portfolio measures AI **quality**. This one answers the
question a business actually asks — *what does this feature cost to run, what should we
charge, and where does it stop making money?*

## The question it answers

You have shipped an AI feature. Someone asks what it costs and what the price should be.
PriceLab turns that into arithmetic you can defend line by line: cost per request under a
given model mix, cache hit rate and retry rate; monthly cost at volume; gross margin at a
price; break-even volume; contribution per customer and CAC payback; a sensitivity
ranking of which input dominates; and four pricing models compared at matched revenue,
each with its failure mode stated.

## Quickstart

```bash
uv venv -q --python 3.12 && uv pip install -q -e ".[dev]"   # pulls evalkit from GitHub
pricelab archetypes                        # the four token profiles and their assumptions
pricelab simulate study-chatbot-freemium   # full economics for one worked scenario
pricelab sweep batch-grading-100k          # cost, revenue and margin across volumes
pricelab sensitivity internal-rag-200      # which input moves gross margin most
pricelab compare essay-feedback-5k         # four pricing models at matched revenue
pricelab export                            # bundle + parity fixture for the web app
pytest tests/ -q                           # 43 tests
```

## Headline findings

All four scenarios ship with their assumptions stated in `data/scenarios.yaml`. **Two of
the four lose money at their stated price.** They are published anyway — a pricing model
that only produces flattering answers is a brochure, not a model.

| Scenario | Cost/request | Monthly cost | Revenue | Gross margin | Break-even |
|---|---:|---:|---:|---:|---:|
| Essay feedback, 5,000 students | $0.01021 | $2,113 | $20,000 | **89.4%** | 4,642/mo |
| Batch grading, 100K essays/term | $0.00803 | $3,303 | $5,000 | **33.9%** | 59,571/mo |
| Internal RAG assistant, 200 employees | $0.02733 | $1,228 | $1,200 | **−2.3%** | 12,385/mo |
| Study chatbot, freemium, 12,500 users | $0.00715 | $4,175 | $3,375 | **−23.7%** | **never** |

**The internal RAG assistant loses $28/mo** — a rounding error that is entirely the
point. Its contribution margin is a healthy 72.7%; it is underwater only because $900/mo
of vector database and ingestion costs are spread across a $6 seat chargeback set by
analogy with other internal SaaS. It needs 12,385 requests a month to break even and gets
12,000. Nothing is wrong with the model choice; the chargeback was copied from a tool
whose cost does not scale with usage.

**The study chatbot loses $800/mo and never breaks even at any volume.** Each request
earns $0.00675 and costs $0.00715, so growth deepens the loss. It does not fail because
its 3% conversion rate is bad, and it does not fail because of caching — the scenario
already assumes an 80% hit rate. It fails because every message goes to GPT-4o. Routing
the same traffic to GPT-4o-mini turns −23.7% into a positive margin; there is a test
asserting exactly that (`test_routing_would_rescue_the_freemium_scenario`).

### Which input dominates margin

The tornado ranks levers by the gross-margin swing from a ±20% move. The honest answer
is more interesting than "model choice always wins":

**Volume looks like the dominant lever only while fixed cost is a large share of total
cost — and its power decays to exactly zero as that share shrinks.** Model price does not
decay at all. Taking the batch-grading scenario and scaling volume alone:

| Volume | Fixed cost as % of total | Volume swing | Model-price swing |
|---:|---:|---:|---:|
| 1× | 75.7% | 20.8pp | 6.4pp |
| 5× | 38.4% | 4.2pp | 6.4pp |
| 20× | 13.5% | 1.0pp | 6.4pp |
| 100× | 3.0% | 0.2pp | 6.4pp |
| with zero fixed cost | 0% | **0.0pp** | 6.4pp |

Growing volume spreads overhead. It does not improve unit economics, and at zero fixed
cost its effect on margin is exactly nil. Model choice, prompt size and response length
change the unit itself, so they hold their power at every scale. This is pinned by
`test_volume_stops_mattering_as_fixed_cost_amortises_but_model_price_never_does`.

Read the ranking with a second filter the tool cannot supply: **achievability**. A ±20%
miss on a traffic forecast is a normal planning error. A ±20% move in blended token price
is the *smallest* model change worth making — the realistic range there runs to −90%,
because switching tier or turning on routing is a decision you control.

### How AI products lose money on their best customers

Each scenario's plan comparison calibrates all four pricing models to earn the same
revenue today, then holds the customer count fixed and lets each customer use the feature
three times as hard — success, in other words. For the internal RAG assistant:

| Plan | Margin today | Margin at 3× usage | Revenue at 3× usage |
|---|---:|---:|---:|
| Per usage | −2.3% | **+47.7%** | $3,600 |
| Tiered with overage | −2.3% | +43.9% | $3,360 |
| Per seat | −2.3% | **−57.0%** | $1,200 |
| Freemium | −2.3% | **−57.0%** | $1,200 |

Identical revenue today, opposite outcomes on success. Per-seat and freemium revenue does
not move at all, because nobody bought another seat — the cost tripled and the invoice
didn't. **Match the shape of your revenue to the shape of your cost, or the customers who
prove the product works are the ones who sink it.**

## Assumptions and their sources

- **Provider prices** are list prices for the standard (non-batch, non-committed) tier,
  **as published 2026-02-01**, in `pricelab/pricing.py`. The base table is imported
  directly from EvalKit (`from evalkit.providers import PRICING`) — the same numbers its
  cost scoreboard bills against — and extended with the frontier and floor tiers a
  pricing conversation needs. **These drift.** Re-check before quoting anyone who can
  sign a contract.
- **Prompt-cache economics** are modelled per provider: Anthropic reads at 0.10× input
  and writes at 1.25×, OpenAI reads at 0.50×, Google at 0.25×. The write premium is
  modelled deliberately, so a cache that never hits correctly costs *more* than no cache.
- **Token profiles** for the four archetypes are documented estimates in
  `data/archetypes.yaml`, each carrying the reasoning behind its numbers. They are not
  measurements from a production system. Your prompt is not my prompt — measure your own
  traffic and replace them.
- **Retries** are modelled as a full second call (same prompt, same output budget),
  because a malformed response has to be re-asked in full.
- **Routing** reuses EvalKit's idea: `quality_bar` uses the given mix (cheap models take
  the traffic they can handle), `always_best` sends everything to the priciest model in
  the mix. The gap between them is what routing is worth, measured against the honest
  baseline rather than a flattering one.

## What is deliberately excluded

The cost model counts **tokens plus one flat monthly infrastructure figure** (serving,
vector DB, observability, on-call). It excludes:

- **Engineering salaries** — usually larger than inference, and unchanged by any knob here.
- **Sales, marketing and support headcount** — except as a CAC input for payback.
- **Negotiated rates off list** — model these with the price multiplier if you have them.
- **Batch API discounts**, which would materially cut the batch-classifier archetype.
- **Fine-tuning, embedding and re-ranking costs** for the RAG archetype — the retrieval
  side is priced only as part of the flat fixed figure.

These are excluded because they do not move when you turn the knobs this tool exposes,
and folding them in would let a good token decision hide inside a big fixed number.
`gross margin` here includes the fixed figure; `contribution margin` excludes it. Both
are reported, because the gap between them is usually the whole story.

## Python ↔ TypeScript mirror

The web simulator is fully client-side, so the economics engine exists twice: in
`pricelab/model.py` and in `web/lib/economics.ts`. Two implementations of the same
arithmetic drift, and a pricing tool that quotes different numbers on the site than at
the CLI is worth less than no tool at all.

`web/public/data/parity.json` is the contract — five fixtures covering multi-model mixes,
both routing policies, zero-cache and heavy-cache cases. **Python is the source of
truth.** `tests/test_parity.py` asserts Python still produces those numbers;
`web/scripts/parity.ts` (`npm run parity`) asserts TypeScript reproduces them to a
relative tolerance of 1e-9. CI runs both and also fails if the exported fixture is stale.

## Structure

```
pricelab/pricing.py      price table (extends EvalKit's) + cache economics
pricelab/archetypes.py   four feature token profiles
pricelab/model.py        cost, margin, break-even, price plans, customer economics
pricelab/sensitivity.py  one-at-a-time tornado ranking
pricelab/scenarios.py    the four worked scenarios
pricelab/cli.py          simulate · sweep · sensitivity · compare · archetypes · export
data/                    archetypes.yaml, scenarios.yaml — every assumption documented
web/                     Next.js static export: live simulator + worked scenarios
tests/                   43 tests, incl. hand-computed cost fixtures and Python↔TS parity
```

## Limitations

- **Everything here is modelled, never measured.** No request was ever sent to a provider.
- Provider prices change without notice; the table is dated and will go stale.
- Token estimates are estimates. A 20% error in your token profile is a 20% error in
  every cost figure downstream.
- One-at-a-time sensitivity ignores interactions. Cache rate and cacheable share are not
  independent, and a model switch usually changes the retry rate too. The tornado tells
  you where to look first, not what the combined effect is.
- Price is used as a proxy for capability when identifying the "best" model in a mix.
  That assumption is exactly what EvalKit exists to check — it measures pass rates so you
  don't have to guess that the dearer model is the better one.
- The four scenarios are illustrative, not benchmarks. Their volumes and usage
  intensities are the figures a PM would bring to a first pricing conversation, and they
  are stated as assumptions so you can argue with them.
