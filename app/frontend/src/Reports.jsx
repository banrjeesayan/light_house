import { useState } from "react";
import {
  ArrowRight, CalendarDays, Check, Clock, Ellipsis, FileText, Package, Plus, Search, Store,
} from "lucide-react";
import { actionKey, api, bodyRequest, periodText } from "./api.js";
import { Badge, IconButton, MetricIcon } from "./components.jsx";

const tabs = [
  ["saved", "Saved reports", FileText],
  ["watch", "Daily watch & digest", CalendarDays],
  ["schedules", "Schedules", Clock],
  ["shared", "Delivery log", Package],
];
const demoEvents = [
  ["close", "day_closed", "2026-11-29", "29 Nov close"],
  ["gap", "day_closed", "2026-11-26", "26 Nov close"],
  ["week", "week_started", "2026-11-30", "30 Nov week start"],
];

export function Hero({ eyebrow, title, description, children, art = false }) {
  return <header className={`hero ${art ? "with-art" : ""}`}>
    <div className="hero-copy">
      {eyebrow && <span className="eyebrow">{eyebrow}</span>}
      <h1>{title}</h1>
      <p>{description}</p>
    </div>
    {children}
    {art && <img className="hero-illustration" src={`${import.meta.env.BASE_URL}report-illustration.webp`} alt="" />}
  </header>;
}

function ReportDetails({ report }) {
  return <p className="report-meta">
    <span><CalendarDays size={15} aria-hidden="true" />{periodText(report.answer.period)}</span>
    <span><Store size={15} aria-hidden="true" />{report.answer.scope.join(", ")}</span>
  </p>;
}

function ReportRow({ report, user, onOpen, onShare, onSchedule, busy }) {
  const [menu, setMenu] = useState(false);
  const choose = action => {
    setMenu(false);
    action();
  };
  return <article className="saved-row">
    <MetricIcon metric={report.answer.metric} />
    <div className="saved-row-copy">
      <h3>{report.title}</h3>
      <ReportDetails report={report} />
    </div>
    <div className="saved-row-status">
      {report.stale ? <Badge tone="warning">Old definition</Badge> : <Badge tone="success" icon={Check}>Verified</Badge>}
    </div>
    <div className="saved-row-actions">
      <button className="outline open-report" onClick={() => onOpen(report)}>Open <ArrowRight size={16} /></button>
      <div className="report-menu" onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget)) setMenu(false);
      }} onKeyDown={event => {
        if (event.key === "Escape") {
          setMenu(false);
          event.currentTarget.querySelector("button").focus();
        }
      }}>
        <IconButton icon={Ellipsis} label={`More actions for ${report.title}`} className="row-more"
          aria-expanded={menu} onClick={() => setMenu(!menu)} />
        {menu && <div className="menu-flyout">
          <button onClick={() => choose(() => onOpen(report))}>View report</button>
          {user.role === "owner" && <>
            <button disabled={busy} onClick={() => choose(() => onShare(report))}>Share with accountant</button>
            {!report.stale && <>
              <button disabled={busy} onClick={() => choose(() => onSchedule(report, "day_closed"))}>Schedule after close</button>
              <button disabled={busy} onClick={() => choose(() => onSchedule(report, "week_started"))}>Schedule Mondays</button>
            </>}
          </>}
        </div>}
      </div>
    </div>
  </article>;
}

function SavedReports({ reports, user, onOpen, onShare, onSchedule, onNew, busy }) {
  const [search, setSearch] = useState("");
  const filter = search.trim().toLocaleLowerCase();
  const matches = reports.filter(report => [report.title, periodText(report.answer.period), ...report.answer.scope]
    .some(value => value.toLocaleLowerCase().includes(filter)));
  return <section className="panel saved-panel" aria-label="Saved reports">
    <div className="section-heading saved-heading">
      <h2><FileText size={20} aria-hidden="true" />Saved reports ({reports.length})</h2>
      <div className="report-controls">
        <label className="search-field">
          <Search size={17} aria-hidden="true" />
          <input type="search" aria-label="Search reports" placeholder="Search reports…" value={search}
            onChange={event => setSearch(event.target.value)} />
        </label>
        <button className="primary new-report" onClick={onNew} disabled={busy}><Plus size={17} />New report</button>
      </div>
    </div>
    {matches.length ? <div className="report-list">
      {matches.map(report => <ReportRow key={report.id} {...{ report, user, onOpen, onShare, onSchedule, busy }} />)}
    </div> : <div className="empty-state">
      <span className="empty-icon"><FileText size={23} aria-hidden="true" /></span>
      <h3>{filter ? "No matching reports" : "No saved reports yet"}</h3>
      <p>{filter ? "Try a different title, date, or store." : "Ask the copilot a question, then save the answer to find it here."}</p>
    </div>}
  </section>;
}

function ActivityRow({ title, children, action, icon: Icon = FileText }) {
  return <article className="activity-row">
    <span className="metric-icon"><Icon size={20} aria-hidden="true" /></span>
    <div><h3>{title}</h3>{children}</div>
    {action && <div className="activity-action">{action}</div>}
  </article>;
}

function WatchReports({ data, user, onOpenNotice, reload, notify }) {
  const [pending, setPending] = useState("");
  const notices = data.notifications.filter(item => item.kind !== "external_report");
  async function replay([id, kind, date]) {
    setPending(id);
    try {
      const queued = await api("/api/demo/events", bodyRequest({ id: `demo-${id}`, kind, date, stores: user.stores }));
      notify(queued.duplicate ? "This event is already queued or complete." : "Sandbox event queued.");
      for (let attempt = 0; attempt < 10; attempt++) {
        const updated = await reload();
        if (queued.duplicate || updated?.notifications.length !== data.notifications.length) break;
        await new Promise(resolve => setTimeout(resolve, 750));
      }
    } catch (error) {
      notify(error.message);
    } finally {
      setPending("");
    }
  }
  return <section className="panel activity-panel">
    <div className="section-heading"><h2><CalendarDays size={20} />Daily watch &amp; digest</h2></div>
    {user.demo && user.role === "owner" && <div className="event-playback">
      <div><h3>Sandbox events</h3><p>Replay a close or week start to generate a note.</p></div>
      <div className="actions">{demoEvents.map(event => <button key={event[0]} className="outline"
        disabled={Boolean(pending)} onClick={() => replay(event)}>{pending === event[0] ? "Queuing…" : event[3]}</button>)}</div>
    </div>}
    {notices.length ? <div className="activity-list">{notices.map(item => <ActivityRow key={item.id}
      title={item.payload.title} icon={CalendarDays} action={<button className="outline" onClick={() => onOpenNotice(item)}>Open</button>}>
      <p>{periodText(item.payload.period)} · {item.payload.stores.map(store => `Store ${store}`).join(", ")}</p>
      <p>{item.payload.narrative}</p>
    </ActivityRow>)}</div> : <div className="empty-state"><h3>No watch deliveries yet</h3>
      <p>Daily close and week-start events create notes for your account.</p>
    </div>}
  </section>;
}

function ScheduleReports({ data, onOpenRun, reload, notify }) {
  const [cancelling, setCancelling] = useState("");
  async function cancel(item) {
    setCancelling(item.id);
    try {
      await api(`/api/schedules/${item.id}/cancel`, bodyRequest({ key: actionKey() }));
      notify("Schedule cancelled.");
      await reload();
    } catch (error) {
      notify(error.message);
    } finally {
      setCancelling("");
    }
  }
  return <section className="panel activity-panel">
    <div className="section-heading"><h2><Clock size={20} />Schedules</h2></div>
    {data.schedules.length ? <div className="activity-list">
      {data.schedules.map(item => <ActivityRow key={item.id} title={item.title} icon={Clock}
        action={item.active && <button className="outline" disabled={cancelling === item.id} onClick={() => cancel(item)}>Cancel</button>}>
        <p>{item.trigger === "day_closed" ? "After daily close" : "Monday morning"} · {
          item.active ? item.stale ? "Paused for definition review" : "Active" : "Cancelled"}</p>
      </ActivityRow>)}
      {data.runs.map(run => <ActivityRow key={`${run.event_id}:${run.schedule_id}`} title={run.result.title}
        action={run.result.answer && <button className="outline" onClick={() => onOpenRun(run)}>Open run</button>}>
        <p>{run.result.status} · {run.result.answer ? periodText(run.result.answer.period) : run.result.reason}</p>
      </ActivityRow>)}
    </div> : <div className="empty-state"><h3>No schedules</h3>
      <p>Open a saved report to schedule a run when a sandbox event arrives.</p>
    </div>}
  </section>;
}

function DeliveryReports({ notifications }) {
  const deliveries = notifications.filter(item => item.kind === "external_report");
  return <section className="panel activity-panel">
    <div className="section-heading"><h2><Package size={20} />Delivery log</h2></div>
    {deliveries.length ? <div className="activity-list">{deliveries.map(item =>
      <ActivityRow key={item.id} title={item.recipient} icon={Package} action={<Badge tone="success" icon={Check}>Mock delivered</Badge>}>
        <p>{periodText(item.payload.period)} · Customer personal data excluded</p>
      </ActivityRow>)}</div> : <div className="empty-state"><h3>No external deliveries</h3>
      <p>Reports appear here after the owner approves mock email delivery.</p>
    </div>}
  </section>;
}

export function Reports({ data, error, tab, setTab, user, ...actions }) {
  return <>
    <Hero eyebrow="Analytics workspace" title="Reports"
      description="Save verified answers, review activity, and manage scheduled runs." art />
    <div className="page-body reports-body">
      <nav className="report-tabs" aria-label="Report views">
        {tabs.filter(([id]) => id !== "shared" || user.role === "owner").map(([id, title, Icon]) =>
          <button type="button" key={id} aria-pressed={tab === id} onClick={() => setTab(id)}>
            <Icon size={18} aria-hidden="true" />{title}
          </button>
        )}
      </nav>
      {error && <p className="banner-error" role="alert">{error}</p>}
      {!data && !error && <section className="panel saved-panel loading" aria-live="polite">Loading reports…</section>}
      {data && tab === "saved" && <SavedReports reports={data.reports} user={user} {...actions} />}
      {data && tab === "watch" && <WatchReports data={data} user={user} {...actions} />}
      {data && tab === "schedules" && <ScheduleReports data={data} {...actions} />}
      {data && tab === "shared" && user.role === "owner" && <DeliveryReports notifications={data.notifications} />}
    </div>
  </>;
}
