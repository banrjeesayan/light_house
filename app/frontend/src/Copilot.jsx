import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ArrowDownToLine, BarChart3, CalendarDays, Maximize2, Minimize2, Plus, Send, Sparkle, Store, X,
} from "lucide-react";
import { api, periodText, streamEvents } from "./api.js";
import { AnswerContent, IconButton, MetricIcon } from "./components.jsx";

const suggestions = [
  "How was last week compared with the week before?",
  "Why did gross margin drop last week?",
  "Which products sold the most units last week?",
  "Who gave the most discounts last month?",
];

export function useCopilot(user, onComplete) {
  const [messages, setMessages] = useState([]);
  const [approval, setApproval] = useState(null);
  const [busy, setBusy] = useState(false);
  const [working, setWorking] = useState("");
  const [showPreview, setShowPreview] = useState(true);
  const [restoring, setRestoring] = useState(Boolean(user));
  const threadRef = useRef(null);
  const streamRef = useRef(null);
  const restoreRef = useRef(null);
  const clarificationRef = useRef(false);
  const userId = user?.user_id;
  const sessionKey = `lighthouse-thread-${userId}`;

  function accept(data) {
    clarificationRef.current = Boolean(data.clarification);
    setApproval(data.approval || null);
    setMessages(previous => [
      ...(data.answer ? previous.map(item => item.kind === "answer" ? { ...item, canSave: false } : item) : previous),
      ...(data.answer ? [{ kind: "answer", answer: data.answer, memory: data.memory, canSave: !data.approval }] : []),
      ...(data.message ? [{ kind: "assistant", text: data.message }] : []),
    ]);
  }

  useEffect(() => {
    if (!userId) return;
    const restore = new AbortController();
    restoreRef.current = restore;
    const saved = sessionStorage.getItem(sessionKey);
    threadRef.current = saved;
    async function fetchThread() {
      try {
        if (saved) {
          const data = await api(`/api/threads/${saved}`, { signal: restore.signal });
          if (!restore.signal.aborted && threadRef.current === saved) accept(data);
        }
      } catch (error) {
        if (!restore.signal.aborted && [401, 403, 404].includes(error.status)) {
          threadRef.current = null;
          sessionStorage.removeItem(sessionKey);
        }
      } finally {
        if (!restore.signal.aborted) setRestoring(false);
      }
    }
    fetchThread();
    return () => {
      restore.abort();
      streamRef.current?.abort();
    };
  }, [userId, sessionKey]);

  function reset() {
    if (streamRef.current) return;
    restoreRef.current?.abort();
    setRestoring(false);
    threadRef.current = null;
    clarificationRef.current = false;
    sessionStorage.removeItem(sessionKey);
    setMessages([]);
    setApproval(null);
    setShowPreview(false);
  }

  async function run(body, text, decision = false) {
    if (!userId || streamRef.current || (decision && !threadRef.current)) return null;
    restoreRef.current?.abort();
    setRestoring(false);
    const controller = new AbortController();
    streamRef.current = controller;
    setBusy(true);
    setWorking("Preparing your request…");
    setShowPreview(false);
    if (text) setMessages(previous => [...previous, { kind: "user", text }]);
    const path = decision ? `/api/threads/${threadRef.current}/approval` : "/api/chat";
    const request = decision ? body : { ...body, thread_id: threadRef.current };
    try {
      let result;
      for await (const [event, data] of streamEvents(path, request, controller.signal)) {
        if (event === "thread") {
          threadRef.current = data.thread_id;
          sessionStorage.setItem(sessionKey, data.thread_id);
        } else if (event === "progress") {
          setWorking(data.message);
        } else if (event === "complete") {
          result = data;
        } else if (event === "error") {
          throw new Error(data.detail);
        }
      }
      if (!result) throw new Error("The connection closed before an answer arrived.");
      accept(result);
      if (result.action) {
        if (body.action === "save") {
          setMessages(previous => previous.map(item => item.kind === "answer" ? { ...item, canSave: false } : item));
        }
        onComplete();
      }
      return result;
    } catch (error) {
      if (!controller.signal.aborted) setMessages(previous => [...previous, { kind: "assistant", text: error.message }]);
      return null;
    } finally {
      if (streamRef.current === controller) {
        streamRef.current = null;
        if (!controller.signal.aborted) {
          setBusy(false);
          setWorking("");
        }
      }
    }
  }

  function ask(text, store) {
    const question = text.trim();
    if (!question) return Promise.resolve(null);
    const scoped = store && !clarificationRef.current &&
      !/\b(?:stores?|branches?|outlets?|locations?|shops?|share|send|schedule|save)\b/i.test(question)
      ? `${question} at Store ${store}` : question;
    return run({ question: scoped }, scoped);
  }

  const save = () => run({ action: "save" });
  function decide(approved) {
    return run({ approval_id: approval.id, approved }, null, true);
  }
  return { messages, approval, working, busy, restoring, showPreview, reset, run, ask, save, decide };
}

function CopilotAnswer({ answer, memory, preview, onSave, busy }) {
  return <article className="copilot-answer">
    <div className="copilot-answer-body">
      <h3 className="answer-heading"><MetricIcon metric={answer.metric} />{answer.title}</h3>
      <AnswerContent answer={answer} preview={preview} />
      {memory && <p className="answer-memory">
        Similar past case{memory.source ? ` via ${memory.source}` : ""} · {memory.question}. Fresh queries ran for this answer.
      </p>}
    </div>
    {onSave && <div className="answer-actions">
      <button className="outline" disabled={busy} onClick={onSave}><ArrowDownToLine size={17} />Save report</button>
    </div>}
  </article>;
}

function ApprovalCard({ approval, decide, busy }) {
  return <section className="copilot-answer approval-card">
    <div className="copilot-answer-body">
      <h3>Owner approval required</h3>
      <p><strong>{approval.title}</strong><br />{approval.recipient} · Mock email</p>
      <p>{periodText(approval.period)} · {approval.scope.join(", ")}<br />Customer personal data excluded</p>
      <div className="actions">
        <button className="primary" disabled={busy} onClick={() => decide(true)}>Approve share</button>
        <button className="outline" disabled={busy} onClick={() => decide(false)}>Decline</button>
      </div>
    </div>
  </section>;
}

export function Copilot({ controller, user, scope, store, preview, savePreview, open, setOpen,
  expanded, setExpanded, question, setQuestion, questionRef, onNew }) {
  const history = useRef(null);
  const { messages, approval, busy, working, restoring, showPreview, ask, save, decide } = controller;
  useLayoutEffect(() => {
    if (messages.length || working || approval) {
      history.current.scrollTop = history.current.scrollHeight;
    }
  }, [messages, working, approval]);
  const active = messages.length || approval || working;
  const previewAnswer = !active && !restoring && showPreview ? preview : null;

  function submit(text) {
    if (!text.trim() || busy || !user) return;
    setQuestion("");
    ask(text, store);
  }

  return <aside className={`copilot ${open ? "is-open" : ""} ${expanded ? "is-expanded" : ""}`} aria-label="Insights Copilot">
    <header className="copilot-header">
      <span className="copilot-mark"><Sparkle size={21} fill="currentColor" aria-hidden="true" /></span>
      <div className="copilot-heading">
        <strong>Insights Copilot</strong>
        {user && <span className="connected"><i />Connected to sandbox</span>}
      </div>
      <div className="copilot-header-actions">
        <IconButton icon={Plus} label="New conversation" onClick={onNew} disabled={!user || busy} />
        <IconButton icon={expanded ? Minimize2 : Maximize2} label={expanded ? "Restore copilot panel" : "Expand copilot panel"}
          className="expand-copilot" aria-pressed={expanded} onClick={() => setExpanded(!expanded)} />
        <IconButton icon={X} label="Close copilot" className="close-copilot" onClick={() => setOpen(false)} />
      </div>
    </header>
    <div className={`copilot-history${previewAnswer ? " with-preview" : ""}`} ref={history} aria-live="polite">
      {messages.map((item, index) => item.kind === "answer"
        ? <CopilotAnswer key={index} answer={item.answer} memory={item.memory} busy={busy}
          onSave={item.canSave && !approval ? save : null} />
        : <p key={index} className={`chat-message ${item.kind}`}>{item.text}</p>)}
      {approval && <ApprovalCard approval={approval} decide={decide} busy={busy} />}
      {working && <div className="chat-message assistant status-message" role="status">
        <Sparkle size={17} aria-hidden="true" /><div><strong>Working</strong><p>{working}</p></div>
      </div>}
      {previewAnswer && <CopilotAnswer answer={previewAnswer} preview busy={busy} onSave={savePreview} />}
      {!active && !previewAnswer && user && <div className="copilot-welcome">
        <span className="welcome-mark"><Sparkle size={26} aria-hidden="true" /></span>
        <h2>What would you like to know?</h2>
        <div className="suggestions">
          {suggestions.map((item, index) => {
            const Icon = index === 0 ? CalendarDays : BarChart3;
            return <button key={item} type="button" onClick={() => submit(item)}><Icon size={17} aria-hidden="true" />{item}</button>;
          })}
        </div>
      </div>}
    </div>
    <footer className="composer-footer">
      <form className="composer" onSubmit={event => { event.preventDefault(); submit(question); }}>
        <div className="composer-entry">
          <textarea ref={questionRef} aria-label="Ask about store performance" placeholder="Ask about store performance…"
            maxLength={800} rows={2} disabled={!user} value={question}
            onChange={event => setQuestion(event.target.value)} onKeyDown={event => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                submit(question);
              }
            }} />
          <button type="submit" className="primary send" aria-label="Send question" disabled={!user || busy}>
            <Send size={17} aria-hidden="true" />
          </button>
        </div>
        <span className="composer-scope"><Store size={15} aria-hidden="true" />{scope}</span>
      </form>
    </footer>
  </aside>;
}
