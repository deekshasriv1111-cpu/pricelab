"""Model price table and per-request token pricing.

The base table is EvalKit's — the same numbers its cost scoreboard bills
against — extended here with the models an AI PM actually shortlists and with
the two things EvalKit never needed: prompt-cache read/write multipliers.

PRICES ARE AS PUBLISHED ON THE DATE BELOW AND WILL DRIFT. They are list prices
for the standard (non-batch, non-committed) tier. Every number this tool
produces inherits that staleness; re-check the table before quoting anything
to anyone who can sign a contract.
"""

from __future__ import annotations

from dataclasses import dataclass

from evalkit.providers import PRICING as EVALKIT_PRICING
from evalkit.providers import cost_usd as evalkit_cost_usd

PRICES_AS_OF = "2026-02-01"

# USD per 1M tokens (input, output), extending EvalKit's table. EvalKit carries
# the four models it benchmarks plus its mocks; a pricing conversation needs the
# frontier tier (to price the "always use the best model" baseline honestly) and
# the floor tier (to price what routing escapes to).
EXTRA_PRICING: dict[str, tuple[float, float]] = {
    "claude-opus-4-1": (15.00, 75.00),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gemini-2.5-flash": (0.30, 2.50),
}

PRICING: dict[str, tuple[float, float]] = {**EVALKIT_PRICING, **EXTRA_PRICING}


@dataclass(frozen=True)
class CachePolicy:
    """How a provider bills tokens served from, and written to, a prompt cache.

    Multipliers are applied to the model's *input* price. `read` is what a cache
    hit costs; `write` is the premium on the call that populates the entry. The
    write premium is why a cache that never gets hit is worse than no cache —
    modelling reads alone would flatter every cache-rate number on the page.
    """

    read: float
    write: float


# Cache economics differ by provider, not by model within a provider.
ANTHROPIC_CACHE = CachePolicy(read=0.10, write=1.25)
OPENAI_CACHE = CachePolicy(read=0.50, write=1.00)
GOOGLE_CACHE = CachePolicy(read=0.25, write=1.00)
NO_CACHE = CachePolicy(read=1.00, write=1.00)


def cache_policy(model: str) -> CachePolicy:
    if model.startswith("claude-"):
        return ANTHROPIC_CACHE
    if model.startswith("gpt-") or model.startswith("o"):
        return OPENAI_CACHE
    if model.startswith("gemini-"):
        return GOOGLE_CACHE
    # Mocks and anything unrecognised are priced without a cache discount, so an
    # unknown model can never invent savings it hasn't earned.
    return NO_CACHE


def price_of(model: str) -> tuple[float, float]:
    if model not in PRICING:
        raise KeyError(f"no published price for '{model}' (known: {', '.join(sorted(PRICING))})")
    return PRICING[model]


def cost_usd(model: str, input_tokens: float, output_tokens: float) -> float:
    """Uncached token cost. Delegates to EvalKit for models it knows."""
    if model in EVALKIT_PRICING:
        return evalkit_cost_usd(model, input_tokens, output_tokens)
    inp, out = price_of(model)
    return input_tokens / 1e6 * inp + output_tokens / 1e6 * out


def effective_input_multiplier(model: str, cacheable_share: float, cache_hit_rate: float) -> float:
    """What one input token costs relative to list price, given caching.

    Only `cacheable_share` of the prompt is stable enough to cache (the system
    prompt, the rubric, the tool schemas — not the user's question or the
    retrieved chunks). Of that share, hits bill at the read multiplier and
    misses pay the write premium to populate the entry.
    """
    if not 0.0 <= cacheable_share <= 1.0:
        raise ValueError(f"cacheable_share must be in [0, 1], got {cacheable_share}")
    if not 0.0 <= cache_hit_rate <= 1.0:
        raise ValueError(f"cache_hit_rate must be in [0, 1], got {cache_hit_rate}")
    policy = cache_policy(model)
    cached_part = cache_hit_rate * policy.read + (1.0 - cache_hit_rate) * policy.write
    return (1.0 - cacheable_share) + cacheable_share * cached_part


def request_cost_usd(
    model: str,
    input_tokens: float,
    output_tokens: float,
    cacheable_share: float = 0.0,
    cache_hit_rate: float = 0.0,
) -> float:
    """Cost of one call to one model, with prompt caching applied to the input."""
    inp, out = price_of(model)
    multiplier = effective_input_multiplier(model, cacheable_share, cache_hit_rate)
    return input_tokens / 1e6 * inp * multiplier + output_tokens / 1e6 * out


def blended_price_per_1m(model_mix: dict[str, float]) -> tuple[float, float]:
    """Weighted list price of a mix, for reporting 'what tier am I buying'."""
    total = sum(model_mix.values())
    if total <= 0:
        raise ValueError("model mix weights must sum to something positive")
    inp = sum(price_of(m)[0] * w for m, w in model_mix.items()) / total
    out = sum(price_of(m)[1] * w for m, w in model_mix.items()) / total
    return inp, out


def most_expensive(model_mix: dict[str, float]) -> str:
    """The 'best model' in a mix, priced as a proxy for capability.

    Price is a stand-in for quality here, which is exactly the assumption
    EvalKit exists to check — it measures pass rates so you don't have to guess
    that the dearer model is the better one. Within a single vendor's lineup the
    proxy holds well enough to price the always-best baseline.
    """
    return max(model_mix, key=lambda m: price_of(m)[0] + price_of(m)[1])
