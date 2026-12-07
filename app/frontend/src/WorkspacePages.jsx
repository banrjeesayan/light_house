import { useEffect, useRef, useState } from "react";
import { CalendarDays, FileText, Settings2 } from "lucide-react";
import { actionKey, api, bodyRequest, calendarDate, display, number, periodText } from "./api.js";
import { Badge, Disclosure, FindingList, MetricIcon, Queries } from "./components.jsx";
import { drawChart } from "./chart.js";
import { Hero } from "./Reports.jsx";

function SalesChart({ sales }) {
  const chart = useRef(null);
  useEffect(() => {
    const canvas = chart.current;
    const paint = () => drawChart(canvas, sales.timeline, sales.comparison_timeline ?? []);
    const observer = new ResizeObserver(paint);
    observer.observe(canvas);
    paint();
    return () => observer.disconnect();
  }, [sales]);
  return <div className="chart-wrap">
    <canvas ref={chart} role="img" aria-label="Daily sales trend for the current and previous weeks. Open Net sales for exact values." />
  </div>;
}

function OverviewMetric({ metric, onOpen }) {
  const percentage = !["margin", "discounts"].includes(metric.metric);
  const change = percentage ? metric.change_pct : metric.change;
  const movement = change == null || change === 0 ? "" :
    (change > 0) !== (metric.metric === "discounts") ? "positive" : "negative";
  return <button className="overview-metric panel" onClick={() => onOpen(metric)}>
    <MetricIcon metric={metric.metric} />
    <span>{metric.definition.label}</span>
    <strong>{display(metric.value, metric.metric)}</strong>
    <small className={movement}>
      {change == null ? "No comparison" : `${change > 0 ? "+" : ""}${number(change)}${percentage ? "%" : " pp"} vs prior week`}
    </small>
  </button>;
}

export function Overview({ user, data, error, onOpenAnswer, onOpenWatch }) {
  const sales = data?.metrics[0];
  const title = user.role === "owner" ? "Welcome, Mrs. Rao" : `Welcome, ${user.name.split(" ")[0]}`;
  return <>
    <Hero title={title} eyebrow="Business overview" description="Sales, margins and activity across your selected stores.">
      {sales && <Badge icon={CalendarDays}>{periodText(sales.period)}</Badge>}
    </Hero>
    <div className="page-body overview-body">
      {error && <p className="banner-error" role="alert">{error}</p>}
      {!data && !error && <p className="panel loading" aria-live="polite">Loading overview…</p>}
      {data && <>
        <div className="overview-metrics">{data.metrics.map(metric =>
          <OverviewMetric key={metric.metric} metric={metric} onOpen={onOpenAnswer} />)}
        </div>
        <section className="panel workspace-section">
          <div className="section-heading">
            <div><h2>Sales trend</h2><p>{sales.definition.label} by day · {sales.scope.join(", ")}</p></div>
            <div className="chart-legend"><span><i />Current week</span><span><i />Prior week</span></div>
          </div>
          <SalesChart sales={sales} />
          <p className="secondary chart-note">{sales.tie_out.status === "matched" ? "Matched to daily close totals" : "Billing coverage gap · See net sales details"}</p>
        </section>
        <section className="panel workspace-section">
          <div className="section-heading">
            <div><h2>Daily watch</h2><p>Findings from the {calendarDate(data.watch.period)} close</p></div>
            <button className="outline" onClick={() => onOpenWatch(data.watch)}>View close details</button>
          </div>
          {data.watch.findings.length ? <FindingList items={data.watch.findings.slice(0, 4)} /> :
            <p className="secondary">The standard checks found no unusual activity.</p>}
        </section>
      </>}
    </div>
  </>;
}

function Preferences({ user, data, notify }) {
  const [busy, setBusy] = useState(false);
  async function save(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const store = form.get("store");
    setBusy(true);
    try {
      await api("/api/memory/preferences", bodyRequest({
        currency: form.get("currency"), week_start: form.get("week_start"),
        fiscal_start: form.get("fiscal_start"), stores: store ? [store] : [],
      }, "PUT"));
      notify("Preferences saved.");
    } catch (error) {
      notify(error.message);
    } finally {
      setBusy(false);
    }
  }
  return <section className="panel workspace-section">
    <div className="section-heading"><h2><Settings2 size={20} />Preferences</h2></div>
    <form className="fields-inline" onSubmit={save}>
      <label>Currency<select name="currency"><option>INR</option></select></label>
      <label>Week starts<select name="week_start" defaultValue={data.week_start}><option>Monday</option><option>Sunday</option></select></label>
      <label>Financial year<select name="fiscal_start" defaultValue={data.fiscal_start}><option>April</option><option>January</option></select></label>
      <label>Default store<select name="store" defaultValue={data.stores[0] ?? ""}>
        <option value="">Account scope</option>
        {user.stores.map(store => <option key={store} value={store}>Store {store}</option>)}
      </select></label>
      <button className="primary" disabled={busy}>Save</button>
    </form>
  </section>;
}

function Definition({ metric, glossary, notify, reload }) {
  const [busy, setBusy] = useState(false);
  const history = glossary.history.filter(item => item.metric === metric.metric);
  const rules = glossary.rules?.[metric.metric];
  async function publish(event) {
    event.preventDefault();
    const rule = new FormData(event.currentTarget).get("rule");
    setBusy(true);
    try {
      await api(`/api/definitions/${metric.metric}`, bodyRequest({ key: actionKey(), rule }));
      notify("Metric definition published.");
      reload();
    } catch (error) {
      notify(error.message);
    } finally {
      setBusy(false);
    }
  }
  return <article className="definition">
    <h3>{metric.label} <Badge tone={metric.version ? "" : "warning"}>{metric.version ? `v${metric.version}` : "Needs definition"}</Badge></h3>
    <p>{metric.description}</p>
    {history.length > 0 && <Disclosure title="Version history">
      {history.map(item => <p key={item.version}>v{item.version} · {item.effective.slice(0, 10)} · {item.description}</p>)}
    </Disclosure>}
    {rules && <form className="fields-inline" onSubmit={publish}>
      <label>Calculation<select name="rule" defaultValue={metric.formula ? "" : metric.rule} required>
        {metric.formula && <option value="">Choose a preset</option>}
        {Object.entries(rules).map(([value, [label]]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <button className="outline" disabled={busy}>Publish version</button>
    </form>}
    {glossary.formula_inputs?.length > 0 && <Disclosure title="Edit formula">
      <FormulaEditor {...{ metric, glossary, notify, reload }} />
    </Disclosure>}
  </article>;
}

function FormulaEditor({ metric, glossary, notify, reload }) {
  const [busy, setBusy] = useState(false);
  const creating = !metric;
  async function publish(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = Object.fromEntries(new FormData(form));
    setBusy(true);
    try {
      await api(`/api/definitions/${metric?.metric ?? "custom"}`, bodyRequest({ ...fields, key: actionKey() }));
      if (creating) form.reset();
      notify("Metric definition published.");
      await reload();
    } catch (error) {
      notify(error.message);
    } finally {
      setBusy(false);
    }
  }
  return <form className="fields-inline" onSubmit={publish}>
    {creating && <label>Metric name<input name="label" required maxLength={50} placeholder="Profit per bill" /></label>}
    <label>Formula<input name="formula" required maxLength={180} defaultValue={metric?.formula ?? ""}
      placeholder="(net_sales - purchase_cost) / bill_count" /></label>
    {(creating || metric.metric.startsWith("custom-")) && <label>Result format
      <select name="unit" defaultValue={metric?.unit ?? "number"}>
        <option value="number">Number</option><option value="currency">INR</option><option value="percent">Percent</option>
      </select>
    </label>}
    <button className="outline" disabled={busy}>Publish version</button>
    <p className="secondary">Available inputs {glossary.formula_inputs.join(", ")}. Use 100 × a ratio to return a percentage.</p>
  </form>;
}

export function MemoryPage({ data, user, error, notify, reload, onDelete }) {
  const glossary = data?.glossary;
  const memory = data?.memory;
  const definitions = glossary && (glossary.rules && !glossary.definitions.some(item => item.metric === "basket")
    ? [...glossary.definitions, { metric: "basket", label: "Average basket value", description: "Choose a calculation to publish this metric.", version: 0 }]
    : glossary.definitions);
  return <>
    <Hero eyebrow="Copilot settings" title="Memory & glossary"
      description="Manage your preferences, past cases and versioned metric definitions." />
    <div className="page-body">
      {error && <p className="banner-error" role="alert">{error}</p>}
      {!data && !error && <p className="panel loading" aria-live="polite">Loading memory…</p>}
      {data && <>
        <Preferences user={user} data={memory.preferences} notify={notify} />
        <section className="panel workspace-section">
          <div className="section-heading"><div><h2>Metric definitions</h2><p>New runs use the latest published version.</p></div></div>
          {glossary.formula_inputs?.length > 0 && <Disclosure title="Add metric">
            <FormulaEditor {...{ glossary, notify, reload }} />
          </Disclosure>}
          {definitions.map(metric => <Definition key={`${metric.metric}:${metric.version}`} {...{ metric, glossary, notify, reload }} />)}
        </section>
        <section className="panel workspace-section">
          <div className="section-heading">
            <div><h2><FileText size={20} />Past cases</h2><p>{memory.threads.length} threads · {memory.episodes.length} saved cases</p></div>
            <button className="danger" onClick={onDelete}>Clear my memory</button>
          </div>
          {memory.episodes.length > 0 ? memory.episodes.map(item => <Disclosure key={item.id} title={item.question}>
            <Queries queries={item.queries} />
          </Disclosure>) : <p className="secondary">Verified questions will appear here after the copilot runs a query.</p>}
        </section>
      </>}
    </div>
  </>;
}
