# PriceLab

**Live demo:** [pricelab-kappa.vercel.app](https://pricelab-kappa.vercel.app) · [worked scenarios](https://pricelab-kappa.vercel.app/scenarios/)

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
pricelab simulate clinic-documentation-20  # full economics for one worked scenario
pricelab sweep retail-location-attributes  # cost, revenue and margin across volumes
pricelab sensitivity bank-dispute-deflection  # which input moves gross margin most
pricelab compare essay-feedback-peak       # four pricing models at matched revenue
pricelab export                            # bundle + parity fixture for the web app
pytest tests/ -q                           # 46 tests
```

## Headline findings

Four scenarios across four industries, each landing on a **different** economic
conclusion — the useful skill is telling which situation you are in. All assumptions are
stated in `data/scenarios.yaml`. **Two of the four lose money at their stated price, for
two completely different reasons.** They are published anyway; a pricing model that only
produces flattering answers is a brochure, not a model.

| Industry | Scenario | Cost/request | Monthly cost | Revenue | Gross margin | Break-even |
|---|---|---:|---:|---:|---:|---:|
| Financial services | Card-dispute deflection, mid-size bank | $0.01814 | $8,035 | $87,500 | **90.8%** | 10,547/mo |
| Retail / location intel | Store-attribute classification, 8M records | $0.00023 | $5,838 | $12,000 | **51.4%** | 3,148,869/mo |
| Education | Essay feedback, 5,000 students at peak | $0.01021 | $5,176 | $5,000 | **−3.5%** | 407,922/mo |
| Healthcare | Clinical documentation, 20-clinician clinic | $0.04615 | $8,111 | $6,000 | **−35.2%** | 3,260/mo |

**Financial services — price against human labour, not against cost.** An agent-handled
card dispute costs the bank about $6; the assistant handles one for $0.018. At $0.35 a
conversation the bank keeps 94% of the saving and the margin is 90.8%. The finding is
what the sensitivity analysis *doesn't* show: no lever moves margin more than 2.1pp,
because token cost is 5.2% of the price. Cost-plus pricing at 3× cost would have set
$0.054 and earned $13,600/mo instead of $87,500 — the same product, priced against the
wrong thing. There is a test asserting the tornado stays flat
(`test_finance_cost_is_a_rounding_error_against_the_price`).

**Healthcare — a compliance floor, not a model problem.** The clinic loses $2,111/mo at
−35.2%, and inference is **1.4% of total cost**: $111 of tokens against $8,000 of
HIPAA-eligible infrastructure, BAAs, audit retention and clinical safety review. Making
the model *free* still loses money — the test asserts exactly that. Contribution margin
is 98.2%, so the unit works perfectly; the deployment is simply below the floor. It
breaks even at 3,260 notes a month, which is **28 clinicians**, and the clinic has 20.
The entire pricing conversation here is about minimum deployment size.

**Retail — routing is the whole business.** At 8M records a month with 92% cache hits and
5% escalation to GPT-4o, it makes $6,162/mo at 51.4%. Send the same 8M records to GPT-4o
instead — the always-best default — and it costs $21,174 against $12,000 of revenue: a
**−76.5% margin that never breaks even at any volume**. Same product, same price, same
customers. That 5% escalation rate is the difference between a business and a hole.

**Education — flat pricing meets seasonal usage.** On a $12-per-student annual licence,
an average month runs at 57.7% margin. This scenario models the *deadline* month, when
submissions spike 6× to 72 per student: cost rises to $5,176 while revenue stays pinned
at $5,000, for −3.5%. Nobody enrolled more students, so there is nothing to bill. The
cost side is already well tuned — routing is on and the rubric caches at 70% — and it
still goes underwater, because the problem is the shape of the contract, not the
efficiency of the feature. Infrastructure must be sized for the peak and is paid in all
twelve months.

### Which input dominates margin

The tornado ranks levers by the gross-margin swing from a ±20% move. The honest answer
is more interesting than "model choice always wins":

**Volume looks like the dominant lever only while fixed cost is a large share of total
cost — and its power decays to exactly zero as that share shrinks.** Model price does not
decay at all. Taking the retail scenario and scaling volume alone:

| Volume | Fixed cost as % of total | Volume swing | Model-price swing |
|---:|---:|---:|---:|
| 1× | 68.5% | 13.9pp | 6.1pp |
| 5× | 30.3% | 2.8pp | 6.1pp |
| 20× | 9.8% | 0.7pp | 6.1pp |
| 100× | 2.1% | 0.1pp | 6.1pp |
| with zero fixed cost | 0% | **0.0pp** | 6.1pp |

This is also why the healthcare scenario's tornado is dominated by traffic (55.6pp) while
the finance scenario's is flat (2.1pp on every lever). They are not disagreeing about
which lever matters in general; they are at opposite ends of the same curve.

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
three times as hard — success, in other words. For the education scenario:

| Plan | Margin today | Margin at 3× usage | Revenue at 3× usage |
|---|---:|---:|---:|
| Per usage | −3.5% | **+16.5%** | $15,000 |
| Tiered with overage | −3.5% | +10.5% | $14,000 |
| Per seat | −3.5% | **−150.6%** | $5,000 |
| Freemium | −3.5% | **−150.6%** | $5,000 |

Identical revenue today, opposite outcomes on success. Per-seat and freemium revenue does
not move at all, because nobody enrolled another student — the cost tripled and the
invoice didn't. **Match the shape of your revenue to the shape of your cost, or the
customers who prove the product works are the ones who sink it.**

The healthcare scenario is the honest counter-example, and it is why "never use per-seat"
would be the wrong lesson: a clinician cannot see more patients than the day allows, so
usage per seat is capped by a *human bottleneck* rather than by user enthusiasm. That is
the specific condition under which per-seat pricing is safe. Students facing a deadline
have no such ceiling.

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
tests/                   46 tests, incl. hand-computed cost fixtures and Python↔TS parity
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
- **The industry framing is a scenario, not domain expertise.** The archetypes stay
  generic on purpose; the verticals live in the volumes, prices and constraints in
  `data/scenarios.yaml`. The compliance costs, contact-centre volumes and clinical
  per-seat prices are informed estimates, not figures from a real deployment in any of
  these industries — and regulated domains in particular carry costs (validation,
  liability, procurement cycles) that this model does not attempt to capture.
