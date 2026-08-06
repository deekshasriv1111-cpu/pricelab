/**
 * The exported bundle, typed. Written by `pricelab export` and imported at
 * build time, so the deployed site carries the analysis with no backend.
 */

import bundle from "../public/data/bundle.json";

export interface ArchetypeData {
  id: string;
  name: string;
  input_tokens: number;
  output_tokens: number;
  cacheable_share: number;
  retry_rate: number;
  requests_per_user_month: number;
  assumption: string;
}

export interface BreakEvenData {
  reachable: boolean;
  monthly_requests: number | null;
  contribution_per_request_usd: number;
  reason: string;
}

export interface PlanData {
  kind: string;
  name: string;
  failure_mode: string;
  [key: string]: unknown;
}

export interface ScenarioData {
  id: string;
  name: string;
  industry: string;
  question: string;
  assumptions: string[];
  fixed_cost_note: string;
  archetype: ArchetypeData;
  workload: {
    monthly_requests: number;
    input_tokens: number;
    output_tokens: number;
    cacheable_share: number;
    cache_hit_rate: number;
    retry_rate: number;
    model_mix: Record<string, number>;
    routing: string;
    fixed_monthly_usd: number;
  };
  economics: {
    plan: PlanData;
    cost: {
      cost_per_request_usd: number;
      cost_per_1k_requests_usd: number;
      variable_monthly_usd: number;
      fixed_monthly_usd: number;
      total_monthly_usd: number;
      cache_savings_usd: number;
      retry_overhead_usd: number;
    };
    monthly_revenue_usd: number;
    gross_profit_usd: number;
    gross_margin: number | null;
    contribution_margin: number | null;
    break_even: BreakEvenData;
    verdict: string;
  };
  customer: {
    requests_per_customer_month: number;
    revenue_per_customer_month_usd: number;
    cost_per_customer_month_usd: number;
    contribution_per_customer_month_usd: number;
    contribution_margin: number | null;
    cac_usd: number | null;
    payback_months: number | null;
    payback_note: string;
  };
  sensitivity: {
    delta: number;
    base_margin: number | null;
    dominant: string | null;
    impacts: {
      lever: string;
      label: string;
      margin_low: number | null;
      margin_high: number | null;
      swing: number;
    }[];
  };
  plan_comparison: {
    plan: PlanData;
    margin: number | null;
    margin_at_3x_usage: number | null;
    revenue_at_3x_usage: number;
    break_even: BreakEvenData;
  }[];
}

export interface Bundle {
  generated_by: string;
  prices_as_of: string;
  pricing: Record<string, { input_per_1m: number; output_per_1m: number }>;
  archetypes: ArchetypeData[];
  scenarios: ScenarioData[];
}

export const data = bundle as unknown as Bundle;
export const archetypes = data.archetypes;
export const scenarios = data.scenarios;
export const pricesAsOf = data.prices_as_of;

/** Models the simulator offers, cheapest first — the order itself is the point. */
export const SELECTABLE_MODELS = [
  "gpt-4o-mini",
  "gemini-2.5-flash",
  "gpt-4.1-mini",
  "claude-haiku-4-5",
  "gpt-4.1",
  "gpt-4o",
  "claude-sonnet-5",
  "claude-opus-4-1",
];
