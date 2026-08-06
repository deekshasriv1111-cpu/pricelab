/**
 * The TypeScript side of the Python<->TypeScript parity contract.
 *
 * Reads the fixture Python generated (`pricelab export`) and asserts the
 * browser engine reproduces every number. Run with `npm run parity`; CI runs it
 * on every push. If this fails, one of the two engines has drifted and the
 * calculator on the site is quoting different economics from the CLI.
 */

import { readFileSync } from "node:fs";
// Explicit .ts extension: this script runs under `node --experimental-strip-types`,
// which resolves the real file rather than a bundler's extensionless guess.
import { evaluate, perRequest, type Routing, type Workload } from "../lib/economics.ts";

interface ParityCase {
  name: string;
  workload: {
    monthly_requests: number;
    input_tokens: number;
    output_tokens: number;
    model_mix: Record<string, number>;
    cacheable_share: number;
    cache_hit_rate: number;
    retry_rate: number;
    routing: Routing;
    fixed_monthly_usd: number;
    price_multiplier: number;
  };
  price_per_request_usd: number;
  expected: Record<string, number | boolean | null>;
}

const REL_TOLERANCE = 1e-9;

function toWorkload(c: ParityCase): Workload {
  const w = c.workload;
  return {
    monthlyRequests: w.monthly_requests,
    inputTokens: w.input_tokens,
    outputTokens: w.output_tokens,
    modelMix: w.model_mix,
    cacheableShare: w.cacheable_share,
    cacheHitRate: w.cache_hit_rate,
    retryRate: w.retry_rate,
    routing: w.routing,
    fixedMonthlyUsd: w.fixed_monthly_usd,
    priceMultiplier: w.price_multiplier,
  };
}

function close(actual: number, expected: number): boolean {
  if (expected === 0) return Math.abs(actual) < 1e-12;
  return Math.abs(actual - expected) / Math.abs(expected) < REL_TOLERANCE;
}

const fixture = JSON.parse(readFileSync("public/data/parity.json", "utf8")) as {
  cases: ParityCase[];
};

const failures: string[] = [];

for (const c of fixture.cases) {
  const econ = evaluate(toWorkload(c), perRequest(c.price_per_request_usd));
  const actual: Record<string, number | boolean | null> = {
    cost_per_request_usd: econ.cost.costPerRequestUsd,
    variable_monthly_usd: econ.cost.variableMonthlyUsd,
    total_monthly_usd: econ.cost.totalMonthlyUsd,
    monthly_revenue_usd: econ.monthlyRevenueUsd,
    gross_profit_usd: econ.grossProfitUsd,
    gross_margin: econ.grossMargin,
    contribution_margin: econ.contributionMargin,
    break_even_reachable: econ.breakEven.reachable,
    break_even_monthly_requests: econ.breakEven.monthlyRequests,
  };

  for (const [key, want] of Object.entries(c.expected)) {
    const got = actual[key];
    const ok =
      typeof want === "number" && typeof got === "number" ? close(got, want) : got === want;
    if (!ok) failures.push(`${c.name}.${key}: python=${want} typescript=${got}`);
  }
}

if (failures.length > 0) {
  console.error(`PARITY FAILED — the TypeScript engine has drifted from Python:\n`);
  for (const f of failures) console.error(`  ${f}`);
  process.exit(1);
}

console.log(`parity ok: ${fixture.cases.length} cases match pricelab/model.py exactly`);
