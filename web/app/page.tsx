"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { archetypes, pricesAsOf, SELECTABLE_MODELS } from "../lib/data";
import {
  breakEvenVolume,
  costBreakdown,
  evaluate,
  perRequest,
  PRICING,
  tornado,
  type Routing,
  type Workload,
} from "../lib/economics";

const usd = (n: number, places = 2) =>
  `$${n.toLocaleString("en-US", { minimumFractionDigits: places, maximumFractionDigits: places })}`;
const compactUsd = (n: number) => {
  const abs = Math.abs(n);
  if (abs >= 1_000_000) return `${n < 0 ? "−" : ""}$${(abs / 1_000_000).toFixed(1)}M`;
  if (abs >= 1_000) return `${n < 0 ? "−" : ""}$${(abs / 1_000).toFixed(abs >= 10_000 ? 0 : 1)}K`;
  return `${n < 0 ? "−" : ""}$${abs.toFixed(0)}`;
};
const compactNum = (n: number) => {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 10_000 ? 0 : 1)}K`;
  return n.toFixed(0);
};
const pct = (n: number | null, places = 1) => (n === null ? "—" : `${(n * 100).toFixed(places)}%`);

/** Volume slider works in log space: request volume spans orders of magnitude. */
const VOL_MIN = 1_000;
const VOL_MAX = 10_000_000;
const volFromSlider = (t: number) =>
  Math.round(Math.pow(10, Math.log10(VOL_MIN) + t * (Math.log10(VOL_MAX) - Math.log10(VOL_MIN))));
const sliderFromVol = (v: number) =>
  (Math.log10(v) - Math.log10(VOL_MIN)) / (Math.log10(VOL_MAX) - Math.log10(VOL_MIN));

export default function Page() {
  const [archetypeId, setArchetypeId] = useState("chatbot");
  const archetype = archetypes.find((a) => a.id === archetypeId)!;

  const [monthlyRequests, setMonthlyRequests] = useState(500_000);
  const [inputTokens, setInputTokens] = useState(archetype.input_tokens);
  const [outputTokens, setOutputTokens] = useState(archetype.output_tokens);
  const [cacheableShare, setCacheableShare] = useState(archetype.cacheable_share);
  const [cacheHitRate, setCacheHitRate] = useState(0.6);
  const [retryRate, setRetryRate] = useState(archetype.retry_rate);
  const [cheapModel, setCheapModel] = useState("gpt-4o-mini");
  const [bestModel, setBestModel] = useState("gpt-4o");
  const [cheapShare, setCheapShare] = useState(0.8);
  const [routing, setRouting] = useState<Routing>("quality_bar");
  const [fixedMonthly, setFixedMonthly] = useState(600);
  const [pricePerRequest, setPricePerRequest] = useState(0.01);

  /** Selecting an archetype resets the token profile to its documented shape. */
  function pickArchetype(id: string) {
    const a = archetypes.find((x) => x.id === id)!;
    setArchetypeId(id);
    setInputTokens(a.input_tokens);
    setOutputTokens(a.output_tokens);
    setCacheableShare(a.cacheable_share);
    setRetryRate(a.retry_rate);
  }

  const workload: Workload = useMemo(
    () => ({
      monthlyRequests,
      inputTokens,
      outputTokens,
      modelMix: { [cheapModel]: cheapShare, [bestModel]: 1 - cheapShare },
      cacheableShare,
      cacheHitRate,
      retryRate,
      routing,
      fixedMonthlyUsd: fixedMonthly,
      priceMultiplier: 1,
    }),
    [
      monthlyRequests, inputTokens, outputTokens, cheapModel, bestModel, cheapShare,
      cacheableShare, cacheHitRate, retryRate, routing, fixedMonthly,
    ],
  );

  const plan = useMemo(() => perRequest(pricePerRequest), [pricePerRequest]);
  const econ = useMemo(() => evaluate(workload, plan), [workload, plan]);
  const cost = econ.cost;
  const be = econ.breakEven;
  const impacts = useMemo(() => tornado(workload, plan, 0.2), [workload, plan]);

  // What routing is worth, priced against the honest baseline: everything to
  // the dearer model. Both sides are computed explicitly rather than against
  // the current policy, so the figure is the value of routing either way —
  // what you are banking, or what you are leaving on the table.
  const routedCost = costBreakdown({ ...workload, routing: "quality_bar" }).costPerRequestUsd;
  const alwaysBestCost = costBreakdown({ ...workload, routing: "always_best" }).costPerRequestUsd;
  const routingSaving = alwaysBestCost - routedCost;

  const losing = econ.grossProfitUsd < 0;

  return (
    <>
      <header className="masthead">
        <div className="col masthead-inner">
          <span className="eyebrow">PriceLab / simulator</span>
          <nav className="eyebrow">
            <Link href="/scenarios/">worked scenarios →</Link>{" "}
            <a href="https://github.com/deekshasriv1111-cpu/pricelab">repo →</a>
          </nav>
        </div>
      </header>

      <main>
        <div className="col hero">
          <p className="eyebrow">
            What an LLM feature costs to run, what to charge for it, and where it stops making money
          </p>
          <h1 className="display">
            Price<span className="volt">Lab</span>
          </h1>
          <blockquote className="thesis">
            Volume never improves your unit economics. Model choice and caching are the
            only levers that do.
            <cite>
              Growing volume spreads fixed cost and nothing more — push the volume slider
              far enough and its effect on margin decays to exactly zero, while the model
              lever holds steady. Turn the knobs and watch which readout actually reacts.
              Every number is computed in your browser from provider list prices as
              published {pricesAsOf} — modelled, never measured.
            </cite>
          </blockquote>
        </div>

        <section>
          <div className="col">
            <div className="lab">
              <div className="surface controls">
                <h2 className="display">Inputs</h2>

                <div className="field">
                  <label id="archetype-label">Feature archetype</label>
                  <div className="archetype-grid" role="group" aria-labelledby="archetype-label">
                    {archetypes.map((a) => (
                      <button
                        key={a.id}
                        type="button"
                        aria-pressed={a.id === archetypeId}
                        onClick={() => pickArchetype(a.id)}
                      >
                        {a.name}
                      </button>
                    ))}
                  </div>
                  <p className="why">{archetype.assumption}</p>
                </div>

                <div className="field">
                  <label htmlFor="volume">
                    Monthly requests <span className="val">{monthlyRequests.toLocaleString()}</span>
                  </label>
                  <input
                    id="volume"
                    type="range"
                    min={0}
                    max={1}
                    step={0.001}
                    value={sliderFromVol(monthlyRequests)}
                    onChange={(e) => setMonthlyRequests(volFromSlider(Number(e.target.value)))}
                  />
                </div>

                <div className="field">
                  <label htmlFor="tin">
                    Input tokens / request <span className="val">{inputTokens.toLocaleString()}</span>
                  </label>
                  <input
                    id="tin" type="range" min={100} max={20000} step={100}
                    value={inputTokens}
                    onChange={(e) => setInputTokens(Number(e.target.value))}
                  />
                </div>

                <div className="field">
                  <label htmlFor="tout">
                    Output tokens / request <span className="val">{outputTokens.toLocaleString()}</span>
                  </label>
                  <input
                    id="tout" type="range" min={20} max={4000} step={20}
                    value={outputTokens}
                    onChange={(e) => setOutputTokens(Number(e.target.value))}
                  />
                </div>

                <div className="field">
                  <label htmlFor="cheap">Model — routine traffic</label>
                  <select id="cheap" value={cheapModel} onChange={(e) => setCheapModel(e.target.value)}>
                    {SELECTABLE_MODELS.map((m) => (
                      <option key={m} value={m}>
                        {m} — ${PRICING[m][0]}/${PRICING[m][1]} per 1M
                      </option>
                    ))}
                  </select>
                </div>

                <div className="field">
                  <label htmlFor="best">Model — escalations</label>
                  <select id="best" value={bestModel} onChange={(e) => setBestModel(e.target.value)}>
                    {SELECTABLE_MODELS.map((m) => (
                      <option key={m} value={m}>
                        {m} — ${PRICING[m][0]}/${PRICING[m][1]} per 1M
                      </option>
                    ))}
                  </select>
                </div>

                <div className="field">
                  <label htmlFor="mix">
                    Share on routine model <span className="val">{(cheapShare * 100).toFixed(0)}%</span>
                  </label>
                  <input
                    id="mix" type="range" min={0} max={1} step={0.01}
                    value={cheapShare}
                    onChange={(e) => setCheapShare(Number(e.target.value))}
                  />
                </div>

                <div className="field">
                  <label id="routing-label">Routing policy</label>
                  <div className="segmented" role="group" aria-labelledby="routing-label">
                    <button
                      type="button"
                      aria-pressed={routing === "quality_bar"}
                      onClick={() => setRouting("quality_bar")}
                    >
                      Quality-bar
                    </button>
                    <button
                      type="button"
                      aria-pressed={routing === "always_best"}
                      onClick={() => setRouting("always_best")}
                    >
                      Always best
                    </button>
                  </div>
                  <p className="why">
                    Quality-bar routing sends each request to the cheapest model that clears
                    the bar — the policy EvalKit&apos;s router produces from measured pass
                    rates. Always-best is the honest baseline it is measured against.
                  </p>
                </div>

                <div className="field">
                  <label htmlFor="cacheable">
                    Cacheable share of prompt <span className="val">{(cacheableShare * 100).toFixed(0)}%</span>
                  </label>
                  <input
                    id="cacheable" type="range" min={0} max={1} step={0.01}
                    value={cacheableShare}
                    onChange={(e) => setCacheableShare(Number(e.target.value))}
                  />
                  <p className="why">
                    The part of the prompt that repeats verbatim — system prompt, rubric,
                    tool schemas. Retrieved chunks and user text do not count.
                  </p>
                </div>

                <div className="field">
                  <label htmlFor="hit">
                    Cache hit rate <span className="val">{(cacheHitRate * 100).toFixed(0)}%</span>
                  </label>
                  <input
                    id="hit" type="range" min={0} max={1} step={0.01}
                    value={cacheHitRate}
                    onChange={(e) => setCacheHitRate(Number(e.target.value))}
                  />
                  <p className="why">
                    Misses pay a write premium to populate the entry, so a cache that never
                    hits costs more than no cache at all.
                  </p>
                </div>

                <div className="field">
                  <label htmlFor="retry">
                    Retry rate <span className="val">{(retryRate * 100).toFixed(1)}%</span>
                  </label>
                  <input
                    id="retry" type="range" min={0} max={0.3} step={0.005}
                    value={retryRate}
                    onChange={(e) => setRetryRate(Number(e.target.value))}
                  />
                </div>

                <div className="field">
                  <label htmlFor="fixed">Fixed monthly cost (USD)</label>
                  <input
                    id="fixed" type="number" min={0} step={100}
                    value={fixedMonthly}
                    onChange={(e) => setFixedMonthly(Math.max(0, Number(e.target.value)))}
                  />
                  <p className="why">
                    Everything that is not tokens: serving, vector DB, observability. Excludes
                    salaries and sales — see the README on what is left out and why.
                  </p>
                </div>

                <div className="field">
                  <label htmlFor="price">Your price per request (USD)</label>
                  <input
                    id="price" type="number" min={0} step={0.001}
                    value={pricePerRequest}
                    onChange={(e) => setPricePerRequest(Math.max(0, Number(e.target.value)))}
                  />
                </div>
              </div>

              <div>
                <div className="readouts">
                  <div className="readout">
                    <span className="k">Cost / request</span>
                    <span className="v" data-testid="cost-per-request">
                      ${cost.costPerRequestUsd.toFixed(5)}
                    </span>
                    <span className="sub">
                      {usd(cost.costPer1kRequestsUsd)} per 1,000 · cache saves{" "}
                      ${cost.cacheSavingsUsd.toFixed(5)}
                    </span>
                  </div>
                  <div className="readout">
                    <span className="k">Monthly cost</span>
                    <span className="v" data-testid="monthly-cost">
                      {compactUsd(cost.totalMonthlyUsd)}
                    </span>
                    <span className="sub">
                      {compactUsd(cost.variableMonthlyUsd)} tokens + {compactUsd(cost.fixedMonthlyUsd)} fixed
                    </span>
                  </div>
                  <div className={`readout ${losing ? "readout-loss" : "readout-win"}`}>
                    <span className="k">Gross margin</span>
                    <span className="v" data-testid="gross-margin">
                      {pct(econ.grossMargin)}
                    </span>
                    <span className="sub">
                      {compactUsd(econ.grossProfitUsd)}/mo on {compactUsd(econ.monthlyRevenueUsd)} revenue
                    </span>
                  </div>
                  <div className={`readout ${be.reachable ? "" : "readout-loss"}`}>
                    <span className="k">Break-even</span>
                    <span className="v" data-testid="break-even">
                      {be.monthlyRequests === null ? "NEVER" : `${compactNum(be.monthlyRequests)}`}
                    </span>
                    <span className="sub">
                      {be.monthlyRequests === null
                        ? "No volume fixes a negative contribution."
                        : `requests/mo · you are at ${(monthlyRequests / Math.max(be.monthlyRequests, 1e-9)).toFixed(2)}x`}
                    </span>
                  </div>
                </div>

                <p className={`verdict ${losing ? "is-loss" : "is-win"}`} data-testid="verdict">
                  <strong>{losing ? "LOSS" : "PROFIT"}</strong> — {econ.verdict}
                </p>

                <div style={{ marginTop: 24 }}>
                  <div className="section-head strip">
                    <h2 className="display">Cost vs revenue across volume</h2>
                    <p className="note">
                      Both lines are straight because both scale with requests. That is the
                      finding: under usage pricing, volume buys you fixed-cost amortisation
                      and nothing else.
                    </p>
                  </div>
                  <div className={`breakeven-banner ${be.reachable ? "" : "never"}`}>
                    {be.monthlyRequests === null ? (
                      // `reason` already opens with "Never breaks even" — repeating it
                      // in the lead would stutter, so the emphasis goes on the number.
                      <>
                        <strong>No break-even volume exists.</strong> {be.reason}
                      </>
                    ) : (
                      <>
                        <strong>Break-even at {Math.round(be.monthlyRequests).toLocaleString()} requests/mo.</strong>{" "}
                        {be.reason}
                      </>
                    )}
                  </div>
                  <CostChart
                    workload={workload}
                    pricePerRequest={pricePerRequest}
                    breakEven={be.monthlyRequests}
                  />
                  <div className="chart-legend">
                    <span><i className="swatch swatch-cost" /> total cost</span>
                    <span><i className="swatch swatch-rev" /> revenue</span>
                    <span>▏ dashed vertical = today&apos;s volume</span>
                  </div>
                </div>

                <div style={{ marginTop: 30 }}>
                  <div className="section-head strip">
                    <h2 className="display">What moves the margin</h2>
                    <p className="note">
                      Each input nudged ±20%, one at a time. Ranked by the swing in gross
                      margin, in percentage points.
                    </p>
                  </div>
                  <div className="tornado">
                    {impacts.map((impact, i) => {
                      const widest = impacts[0].swing || 1;
                      return (
                        <div className={`tornado-row ${i === 0 ? "dominant" : ""}`} key={impact.lever}>
                          <span className="lever">{impact.label}</span>
                          <span className="tornado-track">
                            <span
                              className="tornado-fill"
                              style={{ width: `${Math.max(1, (impact.swing / widest) * 100)}%` }}
                            />
                          </span>
                          <span className="swing" data-testid={`swing-${impact.lever}`}>
                            {(impact.swing * 100).toFixed(1)}pp
                          </span>
                        </div>
                      );
                    })}
                  </div>
                  <div className="callout">
                    <strong>Read this with a second filter: achievability.</strong> A ±20% miss
                    on a traffic forecast is a normal planning error. A ±20% move in blended
                    token price is the smallest model change worth making — the realistic
                    range there runs to −90%, because switching tier or routing is a
                    decision you control. Right now, routing{" "}
                    {routing === "always_best" ? (
                      <>
                        is off: switching to quality-bar routing would save{" "}
                        <strong>${routingSaving.toFixed(5)} per request</strong> (
                        {compactUsd(routingSaving * monthlyRequests)}/mo).
                      </>
                    ) : (
                      <>
                        is saving you <strong>${routingSaving.toFixed(5)} per request</strong>{" "}
                        versus sending everything to {bestModel} —{" "}
                        {compactUsd(routingSaving * monthlyRequests)}/mo.
                      </>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer>
        <div className="col">
          <p>
            Every figure on this page is <strong>modelled, not measured</strong>. Token
            profiles are documented estimates; provider prices are list prices as published{" "}
            {pricesAsOf} and will drift. The model counts tokens and one flat monthly
            infrastructure figure — it excludes engineering salaries, sales and marketing,
            support headcount, and negotiated rates off list.
          </p>
          <p>
            <Link href="/scenarios/">worked scenarios</Link> ·{" "}
            <a href="https://github.com/deekshasriv1111-cpu/pricelab">github</a> · prices as of{" "}
            {pricesAsOf}
          </p>
        </div>
      </footer>
    </>
  );
}

/**
 * Cost and revenue against volume, drawn as inline SVG.
 *
 * Deliberately no chart library: the deploy runs under a strict CSP, and the
 * design system should own its own marks. Linear axes, because the whole point
 * is that both lines are straight and cross exactly once — a log axis would
 * bend them and hide the crossing.
 */
function CostChart({
  workload,
  pricePerRequest,
  breakEven,
}: {
  workload: Workload;
  pricePerRequest: number;
  breakEven: number | null;
}) {
  const W = 720;
  const H = 300;
  const padL = 64;
  const padR = 18;
  const padT = 16;
  const padB = 36;

  const cpr = costBreakdown(workload).costPerRequestUsd;
  const today = workload.monthlyRequests;
  const xMax = Math.max(today * 2.2, (breakEven ?? 0) * 1.35, 1);

  const costAt = (v: number) => workload.fixedMonthlyUsd + cpr * v;
  const revAt = (v: number) => pricePerRequest * v;
  const yMax = Math.max(costAt(xMax), revAt(xMax), 1) * 1.08;

  const x = (v: number) => padL + (v / xMax) * (W - padL - padR);
  const y = (d: number) => H - padB - (d / yMax) * (H - padT - padB);

  const costPath = `M ${x(0)} ${y(costAt(0))} L ${x(xMax)} ${y(costAt(xMax))}`;
  const revPath = `M ${x(0)} ${y(revAt(0))} L ${x(xMax)} ${y(revAt(xMax))}`;

  // The region between the two lines, split at the crossing: red before it,
  // green after. If there is no crossing the whole span is a loss.
  const split = breakEven !== null && breakEven > 0 && breakEven < xMax ? breakEven : null;
  const region = (a: number, b: number) =>
    `M ${x(a)} ${y(revAt(a))} L ${x(b)} ${y(revAt(b))} L ${x(b)} ${y(costAt(b))} L ${x(a)} ${y(costAt(a))} Z`;
  const profitableFirst = revAt(0) > costAt(0);

  const yTicks = [0, yMax / 2, yMax];
  const xTicks = [0, xMax / 2, xMax];

  return (
    <svg
      className="chart surface"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={
        breakEven === null
          ? `Cost rises faster than revenue at every volume; the lines never cross, so there is no break-even point.`
          : `Cost and revenue against monthly volume. The lines cross at ${Math.round(
              breakEven,
            ).toLocaleString()} requests per month, which is the break-even point.`
      }
    >
      {split !== null ? (
        <>
          <path className={profitableFirst ? "profit-fill" : "loss-fill"} d={region(0, split)} />
          <path className={profitableFirst ? "loss-fill" : "profit-fill"} d={region(split, xMax)} />
        </>
      ) : (
        <path className={profitableFirst ? "profit-fill" : "loss-fill"} d={region(0, xMax)} />
      )}

      {yTicks.map((t) => (
        <g key={`y${t}`}>
          <line className="grid" x1={padL} y1={y(t)} x2={W - padR} y2={y(t)} />
          <text className="tick" x={padL - 8} y={y(t) + 3.5} textAnchor="end">
            {compactUsd(t)}
          </text>
        </g>
      ))}

      <path className="cost-line" d={costPath} />
      <path className="rev-line" d={revPath} />

      <line className="today" x1={x(today)} y1={padT} x2={x(today)} y2={H - padB} />

      {split !== null && (
        <g>
          <line className="be-line" x1={x(split)} y1={y(revAt(split))} x2={x(split)} y2={H - padB} />
          <circle cx={x(split)} cy={y(revAt(split))} r={6} fill="var(--ink)" />
          <rect
            className="be-stamp-box"
            x={Math.min(x(split) + 8, W - padR - 132)}
            y={y(revAt(split)) - 26}
            width={128}
            height={19}
          />
          <text
            className="be-stamp"
            x={Math.min(x(split) + 14, W - padR - 126)}
            y={y(revAt(split)) - 12}
          >
            BREAK-EVEN {compactNum(split)}
          </text>
        </g>
      )}

      <line className="axis" x1={padL} y1={H - padB} x2={W - padR} y2={H - padB} />
      <line className="axis" x1={padL} y1={padT} x2={padL} y2={H - padB} />

      {xTicks.map((t) => (
        <text key={`x${t}`} className="tick" x={x(t)} y={H - padB + 16} textAnchor="middle">
          {compactNum(t)}
        </text>
      ))}
      <text className="tick" x={(W + padL) / 2} y={H - 6} textAnchor="middle">
        monthly requests
      </text>
    </svg>
  );
}
