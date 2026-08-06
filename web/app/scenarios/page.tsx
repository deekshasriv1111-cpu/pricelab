import Link from "next/link";
import { pricesAsOf, scenarios, type ScenarioData } from "../../lib/data";

const usd = (n: number, places = 0) =>
  `${n < 0 ? "−" : ""}$${Math.abs(n).toLocaleString("en-US", {
    minimumFractionDigits: places,
    maximumFractionDigits: places,
  })}`;
const pct = (n: number | null, places = 1) => (n === null ? "—" : `${(n * 100).toFixed(places)}%`);
const num = (n: number) => Math.round(n).toLocaleString();

function Scenario({ s }: { s: ScenarioData }) {
  const e = s.economics;
  const c = s.customer;
  const losing = e.gross_profit_usd < 0;

  return (
    <article className="surface scenario">
      <div style={{ display: "flex", justifyContent: "space-between", gap: 16, alignItems: "start" }}>
        <div>
          <p className="industry-tag eyebrow">{s.industry}</p>
          <h3 className="display">{s.name}</h3>
          <p className="eyebrow" style={{ color: "var(--ink-soft)" }}>
            {s.archetype.name} · {num(s.workload.monthly_requests)} requests/mo ·{" "}
            {e.plan.name} · {s.workload.routing.replace("_", "-")}
          </p>
        </div>
        <span className={`stamp ${losing ? "" : "stamp-ok"}`}>
          {losing ? "LOSES MONEY" : "PROFITABLE"}
        </span>
      </div>

      <p className="question" style={{ marginTop: 14 }}>
        {s.question}
      </p>

      <div className="numbers data">
        <div>
          <span className="k">Cost / request</span>
          <span className="v">${e.cost.cost_per_request_usd.toFixed(5)}</span>
        </div>
        <div>
          <span className="k">Monthly cost</span>
          <span className="v">{usd(e.cost.total_monthly_usd)}</span>
        </div>
        <div>
          <span className="k">Monthly revenue</span>
          <span className="v">{usd(e.monthly_revenue_usd)}</span>
        </div>
        <div>
          <span className="k">Gross margin</span>
          <span className={`v ${losing ? "neg" : "pos"}`}>{pct(e.gross_margin)}</span>
        </div>
        <div>
          <span className="k">Break-even</span>
          <span className={`v ${e.break_even.reachable ? "" : "neg"}`}>
            {e.break_even.monthly_requests === null ? "NEVER" : num(e.break_even.monthly_requests)}
          </span>
        </div>
      </div>

      <h4>Verdict</h4>
      <p style={{ fontSize: "var(--text-sm)", maxWidth: "76ch" }}>{e.verdict}</p>

      <h4>Assumptions</h4>
      <ul>
        {s.assumptions.map((a) => (
          <li key={a}>{a}</li>
        ))}
        <li>
          Fixed cost of {usd(s.workload.fixed_monthly_usd)}/mo: {s.fixed_cost_note}
        </li>
        <li>
          Token profile from the {s.archetype.name.toLowerCase()} archetype:{" "}
          {num(s.workload.input_tokens)} in / {num(s.workload.output_tokens)} out,{" "}
          {pct(s.workload.cacheable_share, 0)} cacheable at a{" "}
          {pct(s.workload.cache_hit_rate, 0)} hit rate, {pct(s.workload.retry_rate, 1)} retries.
        </li>
      </ul>

      <h4>Per customer</h4>
      <p style={{ fontSize: "var(--text-sm)", maxWidth: "76ch" }}>
        At {num(c.requests_per_customer_month)} requests a month, a customer brings{" "}
        <strong className="data">{usd(c.revenue_per_customer_month_usd, 2)}</strong> and costs{" "}
        <strong className="data">{usd(c.cost_per_customer_month_usd, 2)}</strong>, contributing{" "}
        <strong className="data">{usd(c.contribution_per_customer_month_usd, 2)}</strong>{" "}
        ({pct(c.contribution_margin)}). {c.payback_note}
      </p>

      <h4>What moves the margin (±{pct(s.sensitivity.delta, 0)} on each input)</h4>
      <div className="tornado">
        {s.sensitivity.impacts.map((impact, i) => {
          const widest = s.sensitivity.impacts[0].swing || 1;
          return (
            <div className={`tornado-row ${i === 0 ? "dominant" : ""}`} key={impact.lever}>
              <span className="lever">{impact.label}</span>
              <span className="tornado-track">
                <span
                  className="tornado-fill"
                  style={{ width: `${Math.max(1, (impact.swing / widest) * 100)}%` }}
                />
              </span>
              <span className="swing">{(impact.swing * 100).toFixed(1)}pp</span>
            </div>
          );
        })}
      </div>

      <h4>The same revenue under four pricing models</h4>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Plan</th>
              <th className="num">Margin today</th>
              <th className="num">Break-even</th>
              <th className="num">Margin at 3× usage</th>
              <th className="num">Revenue at 3× usage</th>
            </tr>
          </thead>
          <tbody className="data">
            {s.plan_comparison.map((row) => (
              <tr key={row.plan.kind}>
                <td>{row.plan.name}</td>
                <td className="num">{pct(row.margin)}</td>
                <td className="num">
                  {row.break_even.monthly_requests === null
                    ? "never"
                    : num(row.break_even.monthly_requests)}
                </td>
                <td className="num" style={{ color: (row.margin_at_3x_usage ?? 0) < 0 ? "var(--fail)" : undefined }}>
                  {pct(row.margin_at_3x_usage)}
                </td>
                <td className="num">{usd(row.revenue_at_3x_usage)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p style={{ fontSize: "var(--text-sm)", color: "var(--ink-soft)", marginTop: 10, maxWidth: "76ch" }}>
        All four plans are calibrated to earn the same revenue today, so any difference is a
        property of the plan&apos;s shape. The last two columns hold the customer count fixed
        and let each customer use the feature three times as hard — success, in other words.
      </p>
    </article>
  );
}

export default function ScenariosPage() {
  const losers = scenarios.filter((s) => s.economics.gross_profit_usd < 0);

  return (
    <>
      <header className="masthead">
        <div className="col masthead-inner">
          <span className="eyebrow">PriceLab / worked scenarios</span>
          <nav className="eyebrow">
            <Link href="/">← simulator</Link>{" "}
            <a href="https://github.com/deekshasriv1111-cpu/pricelab">repo →</a>
          </nav>
        </div>
      </header>

      <main>
        <div className="col hero">
          <p className="eyebrow">
            {scenarios.length} industries, {scenarios.length} different economic conclusions
          </p>
          <h1 className="display">
            Worked<span className="volt"> scenarios</span>
          </h1>
          <blockquote className="thesis">
            {losers.length} of these {scenarios.length} lose money at their stated price, for{" "}
            {losers.length} completely different reasons.
            <cite>
              They are published anyway. A pricing model that only produces flattering
              answers is a brochure, not a model. Each scenario below is decided by a
              different thing — the price of human labour, a compliance floor, the model
              you route to, or the month the deadlines land in — because the useful skill
              is telling which one you are in.
            </cite>
          </blockquote>
        </div>

        <section>
          <div className="col">{scenarios.map((s) => <Scenario key={s.id} s={s} />)}</div>
        </section>

        <section>
          <div className="col">
            <div className="section-head strip">
              <h2 className="display">What would you charge?</h2>
              <p className="note">
                Four pricing models, what each is good for, and the way each one fails. There
                is no winner — there is a match between how your cost scales and how your
                revenue scales, or there is a slow leak.
              </p>
            </div>

            <div className="surface plan-card">
              <h4>Per usage — price per request, per token, or per credit</h4>
              <p className="rec">
                <strong>Use it when</strong> cost per customer varies by more than about 3×
                across your base, which is normal for anything that takes a document or a
                conversation as input. Revenue tracks cost automatically, so margin is stable
                by construction and your heaviest customers are your best ones.
              </p>
              <p className="fails">
                <strong>Fails when:</strong> Revenue is unforecastable and buyers hate it.
                Procurement cannot approve an unbounded line item, so enterprise deals stall;
                and because margin is constant, you have no structural incentive to make the
                feature efficient.
              </p>
            </div>

            <div className="surface plan-card">
              <h4>Per seat — a flat monthly price per user</h4>
              <p className="rec">
                <strong>Use it when</strong> usage per seat is genuinely bounded — an approval
                workflow, a weekly report — or when you are selling into a budget line that
                only understands seats. It is the easiest plan to sell and the easiest to
                forecast, which is exactly why it is chosen when it should not be.
              </p>
              <p className="fails">
                <strong>Fails when:</strong> Your best customers lose you the most money.
                Revenue is flat per seat while cost scales with usage, so the power users who
                prove the product works are the ones destroying the margin — and you cannot
                see it in aggregate because light users subsidise them until they don&apos;t.
                This is the single most common way AI products lose money.
              </p>
            </div>

            <div className="surface plan-card">
              <h4>Tiered with overage — included volume, then metered</h4>
              <p className="rec">
                <strong>Use it when</strong> you need the forecastability of seats and the
                cost-tracking of usage. Tiers give procurement a number to approve while the
                overage rate protects the margin. This is the honest default for most B2B AI
                features.
              </p>
              <p className="fails">
                <strong>Fails when:</strong> Inside a tier the marginal request earns nothing,
                so a customer parked just under a ceiling has the same economics as a per-seat
                customer. Tiers only work if the overage rate is real and you are willing to
                enforce it — a ceiling nobody is ever billed past is a flat fee with extra
                steps.
              </p>
            </div>

            <div className="surface plan-card">
              <h4>Freemium — a free tier funded by conversions</h4>
              <p className="rec">
                <strong>Use it when</strong> the free tier is cheap enough to be a marketing
                cost and capped hard in requests, not just in features. The cap has to be a
                token budget, because that is the thing that costs money.
              </p>
              <p className="fails">
                <strong>Fails when:</strong> The free tier is a variable cost with no revenue
                attached, and unlike storage or bandwidth it does not get cheaper at scale. At
                a 3% conversion rate, 97 users&apos; worth of inference is funded by three
                subscriptions — which only works if a free user cannot cost more than a paid
                one earns. Note what that means for the clinic above: a free tier on a product
                with an $8,000 compliance floor is not a marketing cost, it is a second
                unfunded deployment.
              </p>
            </div>

            <div className="callout">
              <strong>The rule underneath all four:</strong> match the shape of your revenue
              to the shape of your cost. LLM cost scales with tokens consumed. Any plan whose
              revenue does not scale with tokens consumed is a bet that usage stays where you
              assumed it would — and the whole point of shipping a good feature is that it
              doesn&apos;t.
            </div>
          </div>
        </section>
      </main>

      <footer>
        <div className="col">
          <p>
            Every figure here is <strong>modelled, not measured</strong>. Volumes and usage
            intensities are stated assumptions; token profiles are documented estimates;
            provider prices are list prices as published {pricesAsOf} and will drift. Costs
            cover tokens plus one flat infrastructure figure, and exclude engineering
            salaries, sales and marketing, support headcount, and negotiated rates.
          </p>
          <p>
            <Link href="/">simulator</Link> ·{" "}
            <a href="https://github.com/deekshasriv1111-cpu/pricelab">github</a>
          </p>
        </div>
      </footer>
    </>
  );
}
