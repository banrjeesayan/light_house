import { useEffect, useId, useRef } from "react";
import {
  AlertCircle, BarChart3, CalendarDays, ChevronRight, FileText, Percent, Store, X,
} from "lucide-react";
import { display, periodText } from "./api.js";

export function IconButton({ icon: Icon, label, className = "", ...props }) {
  return <button type="button" className={`icon-button ${className}`} title={label} aria-label={label} {...props}>
    <Icon size={19} aria-hidden="true" />
  </button>;
}

export function MetricIcon({ metric }) {
  const Icon = metric === "discounts" ? Percent : ["sales", "margin", "basket"].includes(metric) ? BarChart3 : FileText;
  return <span className="metric-icon"><Icon size={20} aria-hidden="true" /></span>;
}

export function Badge({ children, tone = "", icon: Icon }) {
  return <span className={`badge ${tone}`}>{Icon && <Icon size={14} aria-hidden="true" />}{children}</span>;
}

export function Dialog({ title, onClose, children }) {
  const dialog = useRef(null);
  const titleId = useId();
  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => element.close();
  }, []);
  return <dialog ref={dialog} aria-labelledby={titleId} onCancel={event => {
    event.preventDefault();
    onClose?.();
  }} onClick={event => {
    if (event.target === event.currentTarget) onClose?.();
  }}>
    <div className="dialog-inner">
      <header className="dialog-heading"><h2 id={titleId}>{title}</h2>
        {onClose && <IconButton icon={X} label="Close dialog" onClick={onClose} />}
      </header>
      {children}
    </div>
  </dialog>;
}

export function Disclosure({ title, children, open = false }) {
  return <details open={open || undefined}>
    <summary><ChevronRight size={15} aria-hidden="true" />{title}</summary>
    <div className="disclosure-body">{children}</div>
  </details>;
}

export function Queries({ queries = [] }) {
  return <Disclosure title={`Verified queries (${queries.length})`}>
    {queries.map((query, index) => <div key={index} className="query">
      <p><strong>{query.part?.replaceAll("_", " ")}</strong>{query.stores?.length ? ` · ${query.stores.join(", ")}` : ""}</p>
      <pre>{query.sql}{"\n\n"}Parameters: {JSON.stringify(query.parameters)}</pre>
    </div>)}
  </Disclosure>;
}

function AnswerTable({ answer, compare }) {
  if (!answer.table.length) return null;
  const group = answer.group || "result";
  return <div className="table-scroll">
    <table>
      <thead><tr><th scope="col">{group[0].toUpperCase() + group.slice(1)}</th><th scope="col">Current</th>
        {compare && <th scope="col">Previous</th>}
      </tr></thead>
      <tbody>{answer.table.map((row, index) => <tr key={index}>
        <th scope="row">{row.label}</th><td>{display(row.current, answer.metric, answer.unit)}</td>
        {compare && <td>{display(row.previous, answer.metric, answer.unit)}</td>}
      </tr>)}</tbody>
    </table>
  </div>;
}

function TieOut({ check }) {
  return <Disclosure title={`Tie-out · ${check.status}`} open={Boolean(check.notes.length)}>
    {check.notes.length > 0 && <p>{check.notes.join(" ")}</p>}
    {check.evidence?.length > 0 && <div className="table-scroll">
      <table className="tie-table">
        <thead><tr><th scope="col">Measure</th><th scope="col">Query</th><th scope="col">Close</th></tr></thead>
        <tbody>{check.evidence.map(item => <tr key={`${item.period}-${item.measure}`}>
          <th scope="row">{item.period} · {item.measure.replaceAll("_", " ")}
            {item.unit === "paise" || (!item.unit && item.measure !== "bills") ? " (paise)" : ""}</th>
          <td>{display(item.query_total, null, item.unit)}</td><td>{display(item.close_total, null, item.unit)}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </Disclosure>;
}

export function AnswerContent({ answer, preview = false }) {
  const { scope, period, comparison_period: comparison, definition, tie_out: tie } = answer;
  const evidence = preview ? tie.evidence?.filter(item => item.period === "current") : tie.evidence;
  const previewTotal = answer.value == null ? "unavailable" : display(answer.value, answer.metric, answer.unit);
  const narrative = preview
    ? `${definition.label} was ${previewTotal}.${tie.status === "matched" ? "" : " The tie-out flagged incomplete or conflicting data."}`
    : answer.narrative;
  return <div className="answer-content">
    <div className="answer-meta">
      <Badge icon={CalendarDays}>{periodText(period)}</Badge>
      <Badge>{scope.join(", ")}</Badge>
      <Badge tone={tie.status === "matched" ? "success" : "warning"}>
        {tie.status === "matched" ? "Matched close" : "Coverage review"}
      </Badge>
    </div>
    {!preview && comparison && <p>Compared with {periodText(comparison)}.{answer.weekend ? " Weekends only." : ""}</p>}
    {answer.weekend && !comparison && <p>Weekends only.</p>}
    <p className="answer-narrative">{narrative}</p>
    <AnswerTable answer={answer} compare={!preview && Boolean(comparison)} />
    <div className="answer-disclosures">
      {answer.drivers?.length > 0 && <Disclosure title="Ranked evidence" open>
        {answer.drivers.map(driver => <p key={driver.label}>
          <strong>{driver.label} · {driver.kind}</strong><br />{driver.evidence}<br />{driver.question}
        </p>)}
      </Disclosure>}
      <Disclosure title={`Metric definition · v${definition.version}`}>
        <p>{definition.label}. {definition.description}</p>
        {answer.runtime && <p className="secondary">Analysis worker · {answer.runtime}</p>}
      </Disclosure>
      <TieOut check={preview ? { ...tie, evidence } : tie} />
      <Queries queries={answer.queries} />
    </div>
  </div>;
}

export function FindingList({ items }) {
  return <ul className="findings">
    {items.map((item, index) => <li key={index}>
      <span className="finding-icon"><AlertCircle size={19} aria-hidden="true" /></span>
      <div><h3>{item.title ?? item.label}</h3>
        <p>{item.store ? `Store ${item.store} · ` : ""}{item.evidence}</p>
      </div>
      {item.severity && <Badge tone={item.severity >= 85 ? "warning" : ""}>{item.severity >= 85 ? "Review" : "Watch"}</Badge>}
    </li>)}
  </ul>;
}

export function WatchContent({ payload }) {
  return <div className="watch-content">
    <p className="report-meta"><CalendarDays size={15} /> {periodText(payload.period)}
      {payload.stores?.length > 0 && <><Store size={15} /> {payload.stores.map(store => `Store ${store}`).join(", ")}</>}
    </p>
    <p>{payload.narrative}</p>
    {payload.findings?.length > 0 && <FindingList items={payload.findings} />}
    {payload.definition && <p>{payload.definition}</p>}
    {payload.answers?.map(answer => <section key={answer.title} className="panel compact">
      <h3>{answer.title}</h3><AnswerContent answer={answer} />
    </section>)}
    <Queries queries={payload.queries} />
    {payload.evidence && <Disclosure title="Checked daily figures">
      <pre>{JSON.stringify(payload.evidence, null, 2)}</pre>
    </Disclosure>}
  </div>;
}
