import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Barcode, Bell, ChevronDown, CircleDot, PanelsTopLeft, House, Rows3, Sparkles, Store,
} from "lucide-react";
import "@fontsource-variable/dm-sans";
import { api, bodyRequest } from "./api.js";
import { AnswerContent, Dialog, IconButton, WatchContent } from "./components.jsx";
import { Copilot, useCopilot } from "./Copilot.jsx";
import { Reports } from "./Reports.jsx";
import { MemoryPage, Overview } from "./WorkspacePages.jsx";
import "./styles.css";

const links = [
  ["overview", "Overview", "/overview", PanelsTopLeft],
  ["reports", "Reports", "/reports", Rows3],
  ["memory", "Memory & glossary", "/memory", CircleDot],
];

function currentPage() {
  return links.find(([, , path]) => path === location.pathname.replace(/\/$/, ""))?.[0] ?? "reports";
}

function StoreSelect({ user, value, onChange, label, id }) {
  return <label className="store-select" htmlFor={id}>
    <Store size={17} aria-hidden="true" />
    <select id={id} aria-label={label} value={value} onChange={event => onChange(event.target.value)}>
      {user.role === "owner" && <option value="">All stores</option>}
      {user.stores.map(store => <option key={store} value={store}>Store {store}</option>)}
    </select>
    <ChevronDown size={15} aria-hidden="true" />
  </label>;
}

function Sidebar({ page, user, store, setStore, onNavigate, onAccount, busy }) {
  return <aside className="sidebar" aria-label="Workspace navigation">
    <a href="/reports" className="brand" aria-label="MyBijnessGuru reports" onClick={event => {
      if (!event.metaKey && !event.ctrlKey && !event.shiftKey) { event.preventDefault(); onNavigate("reports"); }
    }}>
      <span className="brand-mark"><Barcode size={23} strokeWidth={2.5} aria-hidden="true" /></span>
      <div><strong>MyBijnessGuru</strong><small>Insights Copilot</small></div>
    </a>
    <details className="workspace-picker">
      <summary>
        <span className="workspace-initial">S</span>
        <span><strong>Shree Mart</strong>
          <small>{user.role === "owner" ? `${user.stores.length} store locations` : `Store ${user.store_id}`}</small>
        </span>
        <ChevronDown size={16} className="workspace-caret" aria-hidden="true" />
      </summary>
      <div className="workspace-options"><StoreSelect user={user} value={store} onChange={setStore}
        label="Select workspace store" id="workspace-store" /></div>
    </details>
    <nav className="sidebar-links">
      <p className="nav-label">Workspace</p>
      {links.map(([target, name, path, Icon]) => <a href={path} key={target} aria-label={name}
        title={name} aria-current={page === target ? "page" : undefined} onClick={event => {
          if (!event.metaKey && !event.ctrlKey && !event.shiftKey) { event.preventDefault(); onNavigate(target); }
        }}>
        <Icon size={18} strokeWidth={1.8} aria-hidden="true" /><span>{name}</span>
      </a>)}
    </nav>
    <footer className="sidebar-footer">
      <div className="sandbox">
        <i /><div><strong>Synthetic sandbox</strong><small>Shree Mart demo data</small></div>
      </div>
      <button className="account-button" type="button" onClick={onAccount} disabled={busy} aria-label="Switch sandbox user">
        <span className="avatar">{user.name.replace(/^Mrs\. /, "").slice(0, 1)}</span>
        <span className="account-copy"><strong>{user.name}</strong>
          <small>{user.role === "owner" ? "Business owner" : `Store ${user.store_id} manager`}</small>
        </span>
        <ChevronDown size={16} aria-hidden="true" />
      </button>
    </footer>
  </aside>;
}

function Login({ demo, profile, onClose, onSignIn }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event) {
    event.preventDefault();
    setError("");
    setBusy(true);
    const form = new FormData(event.currentTarget);
    try {
      const user = await api("/api/session", bodyRequest({
        user_id: form.get("account"),
        passcode: form.get("passcode"),
      }));
      onSignIn(user);
    } catch (error) {
      setError(error.message);
      setBusy(false);
    }
  }
  return <Dialog title="Access Shree Mart" onClose={onClose}>
    <form className="login-form" onSubmit={submit}>
      <label>Account<select name="account" defaultValue={profile?.user_id ?? demo.accounts[0].id}>
        {demo.accounts.map(account => <option key={account.id} value={account.id}>
          {account.name} · {account.store === "ALL" ? "Owner" : `Store ${account.store}`}
        </option>)}
      </select></label>
      <label>Passcode<input name="passcode" type="password" autoComplete="current-password" required defaultValue={demo.enabled ? "demo" : ""} /></label>
      {error && <p className="banner-error" role="alert">{error}</p>}
      <footer className="dialog-actions">
        {onClose && <button type="button" className="outline" onClick={onClose}>Cancel</button>}
        <button className="primary" disabled={busy}>Sign in</button>
      </footer>
    </form>
  </Dialog>;
}

function Workspace({ user, onAccount }) {
  const [page, setPage] = useState(currentPage);
  const [tab, setTab] = useState("saved");
  const [store, setStore] = useState(user.role === "owner" ? "" : user.store_id);
  const [expanded, setExpanded] = useState(false);
  const [open, setOpen] = useState(false);
  const [question, setQuestion] = useState("");
  const [detail, setDetail] = useState(null);
  const [toast, setToast] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [reports, setReports] = useState(null);
  const [reportsError, setReportsError] = useState("");
  const [overview, setOverview] = useState(null);
  const [overviewError, setOverviewError] = useState("");
  const [memory, setMemory] = useState(null);
  const [memoryError, setMemoryError] = useState("");
  const questionRef = useRef(null);
  const mainRef = useRef(null);
  const toastTimer = useRef(null);
  const reportSequence = useRef(0);
  const storeLabel = store ? `Store ${store}` : "All stores";

  const reloadReports = useCallback(async () => {
    const sequence = ++reportSequence.current;
    try {
      const data = await api("/api/reports");
      if (sequence === reportSequence.current) {
        setReports(data);
        setReportsError("");
      }
      return data;
    } catch (error) {
      if (sequence === reportSequence.current) setReportsError(error.message);
      return null;
    }
  }, []);

  const controller = useCopilot(user, reloadReports);

  useEffect(() => {
    reloadReports();
    return () => { reportSequence.current++; };
  }, [reloadReports]);

  useEffect(() => {
    const handlePop = () => setPage(currentPage());
    window.addEventListener("popstate", handlePop);
    return () => window.removeEventListener("popstate", handlePop);
  }, []);

  useEffect(() => () => clearTimeout(toastTimer.current), []);

  const needsOverview = page === "overview" || (page === "reports" && controller.showPreview && !controller.messages.length);
  useEffect(() => {
    if (!needsOverview) return;
    const request = new AbortController();
    api(`/api/overview?store=${encodeURIComponent(store)}`, { signal: request.signal })
      .then(data => {
        if (!request.signal.aborted) {
          setOverview({ store, data });
          setOverviewError("");
        }
      })
      .catch(error => { if (!request.signal.aborted) setOverviewError(error.message); });
    return () => request.abort();
  }, [store, needsOverview]);

  const reloadMemory = useCallback(async (signal) => {
    try {
      const [memory, glossary] = await Promise.all([
        api("/api/memory", { signal }), api("/api/definitions", { signal }),
      ]);
      if (signal?.aborted) return;
      setMemory({ memory, glossary });
      setMemoryError("");
    } catch (error) {
      if (!signal?.aborted) setMemoryError(error.message);
    }
  }, []);

  useEffect(() => {
    if (page !== "memory") return;
    const request = new AbortController();
    reloadMemory(request.signal);
    return () => request.abort();
  }, [page, reloadMemory]);

  function notify(message) {
    setToast(message);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(""), 4500);
  }

  function navigate(next, view = "saved") {
    if (next === "reports") setTab(view);
    if (next !== page || location.pathname === "/") {
      history.pushState({}, "", links.find(([name]) => name === next)[2]);
      setPage(next);
      mainRef.current.scrollTop = 0;
    }
  }

  function newConversation() {
    controller.reset();
    setQuestion("");
    setOpen(true);
    requestAnimationFrame(() => questionRef.current?.focus());
  }

  function share(report) {
    setDetail(null);
    setOpen(true);
    controller.run({
      action: "share", report_id: report.id, recipient: reports.accountant,
    }, "Share this report with the accountant");
  }

  function schedule(report, trigger) {
    setDetail(null);
    setOpen(true);
    controller.run({
      action: "schedule", report_id: report.id, trigger,
    }, trigger === "day_closed" ? "Schedule this report after close" : "Schedule this report on Mondays");
  }

  function changeStore(value) {
    setOverviewError("");
    setStore(value);
  }

  async function savePreview() {
    const where = store ? `at Store ${store}` : "across all stores";
    const generated = await controller.ask(`Show net sales last week ${where}`, store);
    if (generated?.answer) await controller.save();
  }

  async function clearMemory() {
    setDeleting(true);
    try {
      await api("/api/memory", { method: "DELETE" });
      controller.reset();
      setDetail(null);
      notify("Copilot memory cleared.");
      await reloadMemory();
    } catch (error) {
      notify(error.message);
    } finally {
      setDeleting(false);
    }
  }

  const closeDetail = () => setDetail(null);
  const openAnswer = answer => setDetail({ title: answer.title, answer });
  const openWatch = payload => setDetail({ title: payload.title, payload });
  const overviewData = overview?.store === store ? overview.data : null;
  const pageTitle = links.find(([name]) => name === page)[1];

  return <div className={`workspace-shell ${expanded ? "expanded" : ""}`}>
    <Sidebar {...{ page, user, store, onAccount }} setStore={changeStore} busy={controller.busy} onNavigate={navigate} />
    <main className="main-workspace" ref={mainRef}>
      <header className="topbar">
        <div className="breadcrumbs">
          <House size={19} aria-hidden="true" /><span>Workspace</span><span aria-hidden="true">/</span><strong>{pageTitle}</strong>
        </div>
        <div className="topbar-actions">
          <StoreSelect user={user} value={store} onChange={changeStore} label="Store scope" id="topbar-store" />
          <span className="notification-button">
            <IconButton icon={Bell} label="Open daily watch and digest" onClick={() => navigate("reports", "watch")} />
            {reports?.notifications.some(item => item.kind !== "external_report") && <i />}
          </span>
          <button className="outline show-copilot" onClick={() => {
            setOpen(true);
            requestAnimationFrame(() => questionRef.current?.focus());
          }}><Sparkles size={17} />Copilot</button>
        </div>
      </header>
      {page === "reports" && <Reports data={reports} error={reportsError} {...{ tab, setTab, user, notify }}
        busy={controller.busy || controller.restoring} reload={reloadReports} onNew={newConversation}
        onOpen={report => setDetail({ title: report.title, answer: report.answer, report })}
        onShare={share} onSchedule={schedule} onOpenNotice={item => openWatch(item.payload)}
        onOpenRun={run => openAnswer(run.result.answer)} />}
      {page === "overview" && <Overview user={user} data={overviewData} error={overviewError}
        onOpenAnswer={openAnswer} onOpenWatch={openWatch} />}
      {page === "memory" && <MemoryPage user={user} data={memory} error={memoryError} notify={notify}
        reload={reloadMemory} onDelete={() => setDetail({ title: "Clear your copilot memory?", clear: true })} />}
    </main>
    <Copilot controller={controller} user={user} scope={storeLabel} store={store}
      preview={page === "reports" ? overviewData?.metrics[0] : null} savePreview={savePreview}
      {...{ open, setOpen, expanded, setExpanded, question, setQuestion, questionRef }} onNew={newConversation} />
    {detail && <Dialog title={detail.title} onClose={closeDetail}>
      {detail.answer && <AnswerContent answer={detail.answer} />}
      {detail.payload && <WatchContent payload={detail.payload} />}
      {detail.report && user.role === "owner" && <footer className="dialog-actions">
        <button className="outline" disabled={controller.busy} onClick={() => share(detail.report)}>Share with accountant</button>
        {!detail.report.stale && <>
          <button className="outline" disabled={controller.busy} onClick={() => schedule(detail.report, "day_closed")}>Schedule after close</button>
          <button className="primary" disabled={controller.busy} onClick={() => schedule(detail.report, "week_started")}>Schedule Mondays</button>
        </>}
      </footer>}
      {detail.clear && <>
        <p>Your preferences, saved cases and chat threads will be deleted.</p>
        <footer className="dialog-actions">
          <button className="outline" onClick={closeDetail}>Cancel</button>
          <button className="danger" disabled={deleting || controller.busy} onClick={clearMemory}>Clear memory</button>
        </footer>
      </>}
    </Dialog>}
    {toast && <div className="toast" role="status">{toast}</div>}
  </div>;
}

function App() {
  const [demo, setDemo] = useState(null);
  const [user, setUser] = useState(null);
  const [login, setLogin] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const request = new AbortController();
    async function bootstrap() {
      try {
        const demo = await api("/api/demo", { signal: request.signal });
        setDemo(demo);
        try {
          setUser(await api("/api/session", { signal: request.signal }));
        } catch (error) {
          if (error.status !== 401) throw error;
          if (demo.enabled) setUser(await api("/api/session", {
            ...bodyRequest({ user_id: "rao", passcode: "demo" }), signal: request.signal,
          }));
          else setLogin(true);
        }
      } catch (error) {
        if (!request.signal.aborted) setError(error.message);
      }
    }
    bootstrap();
    return () => request.abort();
  }, []);

  return <>
    {user ? <Workspace key={user.user_id} user={user} onAccount={() => setLogin(true)} /> :
      <main className="bootstrap">
        <span className="brand-mark"><Barcode size={23} aria-hidden="true" /></span>
        <h1>Insights Copilot</h1>
        <p>{error || (login ? "Sign in to open your workspace." : "Loading workspace…")}</p>
        {error && <button className="outline" onClick={() => location.reload()}>Try again</button>}
      </main>}
    {login && demo && <Login demo={demo} profile={user} onClose={user ? () => setLogin(false) : undefined}
      onSignIn={profile => { setUser(profile); setLogin(false); }} />}
  </>;
}

createRoot(document.getElementById("root")).render(<App />);
