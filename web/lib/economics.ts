/**
 * The economics engine, ported from `pricelab/model.py` and `pricelab/pricing.py`.
 *
 * The web simulator is fully static — there is no backend to ask — so the same
 * arithmetic has to exist in the browser. Python remains the source of truth.
 * `web/public/data/parity.json` pins the contract between them, and both sides
 * assert against it (`tests/test_parity.py`, `web/scripts/parity.ts`). If you
 * change a formula here, change it there, and regenerate with `pricelab export`.
 *
 * Prices are provider list prices as published on PRICES_AS_OF. They drift.
 */

export const PRICES_AS_OF = "2026-02-01";

export type Routing = "quality_bar" | "always_best";

/** USD per 1M tokens: [input, output]. Mirrors pricelab/pricing.py. */
export const PRICING: Record<string, [number, number]> = {
  "gpt-4o": [2.5, 10.0],
  "gpt-4o-mini": [0.15, 0.6],
  "gpt-4.1": [2.0, 8.0],
  "gpt-4.1-mini": [0.4, 1.6],
  "claude-opus-4-1": [15.0, 75.0],
  "claude-sonnet-5": [3.0, 15.0],
  "claude-haiku-4-5": [1.0, 5.0],
  "gemini-2.5-flash": [0.3, 2.5],
};

/** Cache read/write multipliers on the input price, by provider. */
type CachePolicy = { read: number; write: number };

export function cachePolicy(model: string): CachePolicy {
  if (model.startsWith("claude-")) return { read: 0.1, write: 1.25 };
  if (model.startsWith("gpt-") || model.startsWith("o")) return { read: 0.5, write: 1.0 };
  if (model.startsWith("gemini-")) return { read: 0.25, write: 1.0 };
  return { read: 1.0, write: 1.0 };
}

export function priceOf(model: string): [number, number] {
  const p = PRICING[model];
  if (!p) throw new Error(`no published price for '${model}'`);
  return p;
}

/**
 * What one input token costs relative to list, given caching.
 *
 * Only `cacheableShare` of the prompt repeats verbatim and is therefore
 * cacheable. Of that share, hits bill at the read multiplier; misses pay the
 * write premium to populate the entry — which is why a cache that never hits
 * costs MORE than no cache at all on Anthropic.
 */
export function effectiveInputMultiplier(
  model: string,
  cacheableShare: number,
  cacheHitRate: number,
): number {
  const policy = cachePolicy(model);
  const cachedPart = cacheHitRate * policy.read + (1 - cacheHitRate) * policy.write;
  return 1 - cacheableShare + cacheableShare * cachedPart;
}

export function requestCostUsd(
  model: string,
  inputTokens: number,
  outputTokens: number,
  cacheableShare = 0,
  cacheHitRate = 0,
): number {
  const [inp, out] = priceOf(model);
  const multiplier = effectiveInputMultiplier(model, cacheableShare, cacheHitRate);
  return (inputTokens / 1e6) * inp * multiplier + (outputTokens / 1e6) * out;
}

export function mostExpensive(modelMix: Record<string, number>): string {
  return Object.keys(modelMix).reduce((best, m) => {
    const score = (x: string) => priceOf(x)[0] + priceOf(x)[1];
    return score(m) > score(best) ? m : best;
  });
}

export interface Workload {
  monthlyRequests: number;
  inputTokens: number;
  outputTokens: number;
  modelMix: Record<string, number>;
  cacheableShare: number;
  cacheHitRate: number;
  retryRate: number;
  routing: Routing;
  fixedMonthlyUsd: number;
  priceMultiplier: number;
}

export const emptyWorkload: Workload = {
  monthlyRequests: 100_000,
  inputTokens: 1000,
  outputTokens: 500,
  modelMix: { "gpt-4o-mini": 1 },
  cacheableShare: 0,
  cacheHitRate: 0,
  retryRate: 0,
  routing: "quality_bar",
  fixedMonthlyUsd: 0,
  priceMultiplier: 1,
};

/** The mix after routing policy, normalised to sum to 1. */
export function effectiveMix(w: Workload): Record<string, number> {
  if (w.routing === "always_best") return { [mostExpensive(w.modelMix)]: 1 };
  const total = Object.values(w.modelMix).reduce((a, b) => a + b, 0);
  if (total <= 0) throw new Error("model mix weights must sum to something positive");
  return Object.fromEntries(Object.entries(w.modelMix).map(([m, v]) => [m, v / total]));
}

export function costPerRequestUsd(w: Workload): number {
  const mix = effectiveMix(w);
  const perCall = Object.entries(mix).reduce(
    (sum, [model, weight]) =>
      sum +
      weight * requestCostUsd(model, w.inputTokens, w.outputTokens, w.cacheableShare, w.cacheHitRate),
    0,
  );
  // A retry is a whole second call, not a fraction of one.
  return perCall * (1 + w.retryRate) * w.priceMultiplier;
}

export interface CostBreakdown {
  costPerRequestUsd: number;
  costPer1kRequestsUsd: number;
  variableMonthlyUsd: number;
  fixedMonthlyUsd: number;
  totalMonthlyUsd: number;
  byModel: Record<string, number>;
  retryOverheadUsd: number;
  cacheSavingsUsd: number;
}

export function costBreakdown(w: Workload): CostBreakdown {
  const mix = effectiveMix(w);
  const retryMultiplier = 1 + w.retryRate;
  const byModel: Record<string, number> = {};
  for (const [model, weight] of Object.entries(mix)) {
    byModel[model] =
      weight *
      requestCostUsd(model, w.inputTokens, w.outputTokens, w.cacheableShare, w.cacheHitRate) *
      retryMultiplier *
      w.priceMultiplier;
  }
  const perRequest = Object.values(byModel).reduce((a, b) => a + b, 0);
  const variable = perRequest * w.monthlyRequests;

  return {
    costPerRequestUsd: perRequest,
    costPer1kRequestsUsd: perRequest * 1000,
    variableMonthlyUsd: variable,
    fixedMonthlyUsd: w.fixedMonthlyUsd,
    totalMonthlyUsd: variable + w.fixedMonthlyUsd,
    byModel,
    retryOverheadUsd: perRequest - costPerRequestUsd({ ...w, retryRate: 0 }),
    cacheSavingsUsd: costPerRequestUsd({ ...w, cacheHitRate: 0 }) - perRequest,
  };
}

// --------------------------------------------------------------------------
// Price plans
// --------------------------------------------------------------------------

export type PlanKind = "per_request" | "per_seat" | "tiered" | "freemium";

export interface PricePlan {
  kind: PlanKind;
  name: string;
  monthlyRevenueUsd(requests: number): number;
  /** Revenue from one more request at this volume — the number that decides
   *  whether growth helps or hurts. */
  marginalRevenuePerRequest(requests: number): number;
  constantMarginalRevenue: boolean;
  /** The same plan when each customer uses the feature `factor` times more. */
  withUsageGrowth(factor: number): PricePlan;
  failureMode: string;
}

export function perRequest(pricePerRequestUsd: number): PricePlan {
  return {
    kind: "per_request",
    name: "Per usage",
    constantMarginalRevenue: true,
    monthlyRevenueUsd: (r) => pricePerRequestUsd * r,
    marginalRevenuePerRequest: () => pricePerRequestUsd,
    withUsageGrowth() {
      return this;
    },
    failureMode:
      "Revenue is unforecastable and buyers hate it. Procurement cannot approve an unbounded line item, so enterprise deals stall; and because margin is constant, you have no incentive to make the feature efficient.",
  };
}

export function perSeat(pricePerSeatMonthUsd: number, requestsPerSeatMonth: number): PricePlan {
  return {
    kind: "per_seat",
    name: "Per seat",
    constantMarginalRevenue: true,
    monthlyRevenueUsd: (r) => (r / requestsPerSeatMonth) * pricePerSeatMonthUsd,
    marginalRevenuePerRequest: () => pricePerSeatMonthUsd / requestsPerSeatMonth,
    withUsageGrowth: (f) => perSeat(pricePerSeatMonthUsd, requestsPerSeatMonth * f),
    failureMode:
      "Your best customers lose you the most money. Revenue is flat per seat while cost scales with usage, so the power users who prove the product works are the ones destroying the margin — and you cannot see it in aggregate because light users subsidise them until they don't.",
  };
}

export function tiered(
  tiers: [number, number][],
  overagePerRequestUsd: number,
): PricePlan {
  return {
    kind: "tiered",
    name: "Tiered with overage",
    constantMarginalRevenue: false,
    monthlyRevenueUsd(r) {
      for (const [included, price] of tiers) if (r <= included) return price;
      const [topIncluded, topPrice] = tiers[tiers.length - 1];
      return topPrice + (r - topIncluded) * overagePerRequestUsd;
    },
    marginalRevenuePerRequest(r) {
      for (const [included] of tiers) if (r <= included) return 0;
      return overagePerRequestUsd;
    },
    withUsageGrowth() {
      return this;
    },
    failureMode:
      "Inside a tier the marginal request earns nothing, so a customer parked just under a tier ceiling has the same economics as a per-seat customer. Tiers only work if the overage rate is real and you are willing to enforce it — a tier ceiling nobody is ever billed past is a flat fee.",
  };
}

export function freemium(
  requestsPerUserMonth: number,
  paidPricePerUserMonthUsd: number,
  conversionRate: number,
): PricePlan {
  return {
    kind: "freemium",
    name: "Freemium",
    constantMarginalRevenue: true,
    monthlyRevenueUsd: (r) =>
      (r / requestsPerUserMonth) * conversionRate * paidPricePerUserMonthUsd,
    marginalRevenuePerRequest: () =>
      (conversionRate * paidPricePerUserMonthUsd) / requestsPerUserMonth,
    withUsageGrowth: (f) => freemium(requestsPerUserMonth * f, paidPricePerUserMonthUsd, conversionRate),
    failureMode:
      "The free tier is a variable cost with no revenue attached, and unlike storage or bandwidth it does not get cheaper at scale. At a 3% conversion rate, 97 users' worth of inference is funded by three subscriptions — which only works if the free tier is capped hard enough that a free user cannot cost more than a paid one earns.",
  };
}

// --------------------------------------------------------------------------
// Break-even and margin
// --------------------------------------------------------------------------

export interface BreakEven {
  reachable: boolean;
  monthlyRequests: number | null;
  contributionPerRequestUsd: number;
  reason: string;
}

const SEARCH_CEILING = 1e10;

function breakEvenNumeric(
  w: Workload,
  plan: PricePlan,
  cpr: number,
  contribution: number,
): BreakEven {
  const profit = (v: number) => plan.monthlyRevenueUsd(v) - (cpr * v + w.fixedMonthlyUsd);

  if (profit(0) >= 0) {
    return {
      reachable: true,
      monthlyRequests: 0,
      contributionPerRequestUsd: contribution,
      reason: "Profitable at any volume: the plan's base fee already covers fixed cost.",
    };
  }

  const steps = 600;
  const ratio = Math.pow(SEARCH_CEILING, 1 / steps);
  let prev = 1;
  for (let i = 1; i <= steps; i++) {
    let v = Math.pow(ratio, i);
    if (profit(v) >= 0) {
      for (let k = 0; k < 80; k++) {
        const mid = (prev + v) / 2;
        if (profit(mid) >= 0) v = mid;
        else prev = mid;
      }
      return {
        reachable: true,
        monthlyRequests: v,
        contributionPerRequestUsd: contribution,
        reason:
          "First volume at which revenue covers fixed cost plus tokens. Revenue is stepped, so profit is not monotonic — above a tier ceiling it can fall again until overage billing catches up.",
      };
    }
    prev = v;
  }

  return {
    reachable: false,
    monthlyRequests: null,
    contributionPerRequestUsd: contribution,
    reason:
      "Never breaks even at any plausible volume. Tier prices do not cover the cost of the traffic they include, so more usage inside a tier only deepens the loss.",
  };
}

export function breakEvenVolume(w: Workload, plan: PricePlan): BreakEven {
  const cpr = costPerRequestUsd(w);
  const marginal = plan.marginalRevenuePerRequest(w.monthlyRequests);
  const contribution = marginal - cpr;

  if (!plan.constantMarginalRevenue) return breakEvenNumeric(w, plan, cpr, contribution);

  if (contribution <= 0) {
    return {
      reachable: false,
      monthlyRequests: null,
      contributionPerRequestUsd: contribution,
      reason: `Never breaks even. Each request earns $${marginal.toFixed(6)} and costs $${cpr.toFixed(
        6,
      )}, so every additional request loses $${(-contribution).toFixed(
        6,
      )}. Volume makes this worse, not better — the price or the cost has to move.`,
    };
  }

  if (w.fixedMonthlyUsd <= 0) {
    return {
      reachable: true,
      monthlyRequests: 0,
      contributionPerRequestUsd: contribution,
      reason:
        "Profitable from the first request: contribution is positive and there is no fixed cost to recover.",
    };
  }

  return {
    reachable: true,
    monthlyRequests: w.fixedMonthlyUsd / contribution,
    contributionPerRequestUsd: contribution,
    reason: `$${w.fixedMonthlyUsd.toLocaleString()}/mo of fixed cost divided by $${contribution.toFixed(
      6,
    )} of contribution per request.`,
  };
}

export interface Economics {
  cost: CostBreakdown;
  monthlyRevenueUsd: number;
  grossProfitUsd: number;
  grossMargin: number | null;
  contributionMargin: number | null;
  breakEven: BreakEven;
  verdict: string;
}

const money = (n: number) =>
  n.toLocaleString("en-US", { maximumFractionDigits: 0, minimumFractionDigits: 0 });

export function evaluate(w: Workload, plan: PricePlan): Economics {
  const cost = costBreakdown(w);
  const revenue = plan.monthlyRevenueUsd(w.monthlyRequests);
  const profit = revenue - cost.totalMonthlyUsd;
  const grossMargin = revenue > 0 ? profit / revenue : null;
  const contributionMargin = revenue > 0 ? (revenue - cost.variableMonthlyUsd) / revenue : null;
  const be = breakEvenVolume(w, plan);

  let verdict: string;
  if (revenue <= 0) {
    verdict = "No revenue at this volume — there is nothing to take a margin on.";
  } else if (profit < 0) {
    const head =
      `Losing $${money(-profit)}/mo. Revenue of $${money(revenue)} does not cover ` +
      `$${money(cost.totalMonthlyUsd)} of cost. `;
    if (!be.reachable) {
      verdict = head + "Growth will not fix it: " + be.reason;
    } else if (be.monthlyRequests && be.monthlyRequests > w.monthlyRequests) {
      // Reachable means scale is the answer, so say how far away it is rather
      // than restating the arithmetic that produced the number.
      const shortfall = be.monthlyRequests - w.monthlyRequests;
      verdict =
        head +
        `It clears at ${money(be.monthlyRequests)} requests/mo — ${money(shortfall)} more ` +
        `than today, or ${(be.monthlyRequests / w.monthlyRequests).toFixed(2)}x the current volume.`;
    } else {
      verdict = head + be.reason;
    }
  } else {
    verdict = `Making $${money(profit)}/mo at a ${((grossMargin ?? 0) * 100).toFixed(
      0,
    )}% gross margin ($${cost.costPerRequestUsd.toFixed(5)} cost per request).`;
  }

  return {
    cost,
    monthlyRevenueUsd: revenue,
    grossProfitUsd: profit,
    grossMargin,
    contributionMargin,
    breakEven: be,
    verdict,
  };
}

// --------------------------------------------------------------------------
// Sweep and sensitivity
// --------------------------------------------------------------------------

export interface SweepRow {
  monthlyRequests: number;
  totalCostUsd: number;
  variableCostUsd: number;
  revenueUsd: number;
  grossProfitUsd: number;
  grossMargin: number | null;
}

export function sweep(w: Workload, plan: PricePlan, volumes: number[]): SweepRow[] {
  return volumes.map((v) => {
    const econ = evaluate({ ...w, monthlyRequests: v }, plan);
    return {
      monthlyRequests: v,
      totalCostUsd: econ.cost.totalMonthlyUsd,
      variableCostUsd: econ.cost.variableMonthlyUsd,
      revenueUsd: econ.monthlyRevenueUsd,
      grossProfitUsd: econ.grossProfitUsd,
      grossMargin: econ.grossMargin,
    };
  });
}

export function logVolumes(low: number, high: number, points = 9): number[] {
  const step = (Math.log10(high) - Math.log10(low)) / (points - 1);
  return Array.from({ length: points }, (_, i) => Math.round(Math.pow(10, Math.log10(low) + step * i)));
}

export type LeverName =
  | "monthlyRequests"
  | "inputTokens"
  | "outputTokens"
  | "priceMultiplier"
  | "cacheHitRate"
  | "retryRate";

export const LEVER_LABELS: Record<LeverName, string> = {
  monthlyRequests: "Traffic forecast",
  inputTokens: "Prompt size",
  outputTokens: "Response length",
  priceMultiplier: "Model price tier",
  cacheHitRate: "Prompt-cache hit rate",
  retryRate: "Retry rate",
};

const LEVER_APPLY: Record<LeverName, (w: Workload, f: number) => Workload> = {
  monthlyRequests: (w, f) => ({ ...w, monthlyRequests: w.monthlyRequests * f }),
  inputTokens: (w, f) => ({ ...w, inputTokens: w.inputTokens * f }),
  outputTokens: (w, f) => ({ ...w, outputTokens: w.outputTokens * f }),
  priceMultiplier: (w, f) => ({ ...w, priceMultiplier: w.priceMultiplier * f }),
  // Clamped: a hit rate above 1 would report a saving nobody can bank.
  cacheHitRate: (w, f) => ({ ...w, cacheHitRate: Math.min(1, Math.max(0, w.cacheHitRate * f)) }),
  retryRate: (w, f) => ({ ...w, retryRate: Math.max(0, w.retryRate * f) }),
};

export interface LeverImpact {
  lever: LeverName;
  label: string;
  marginLow: number | null;
  marginHigh: number | null;
  swing: number;
}

export function tornado(w: Workload, plan: PricePlan, delta = 0.2): LeverImpact[] {
  const impacts = (Object.keys(LEVER_LABELS) as LeverName[]).map((lever) => {
    const low = evaluate(LEVER_APPLY[lever](w, 1 - delta), plan).grossMargin;
    const high = evaluate(LEVER_APPLY[lever](w, 1 + delta), plan).grossMargin;
    return {
      lever,
      label: LEVER_LABELS[lever],
      marginLow: low,
      marginHigh: high,
      swing: Math.abs((high ?? 0) - (low ?? 0)),
    };
  });
  // Ties broken by name so the ranking never reshuffles between renders.
  impacts.sort((a, b) => b.swing - a.swing || a.lever.localeCompare(b.lever));
  return impacts;
}
