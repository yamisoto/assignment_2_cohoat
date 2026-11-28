"use client";

import { FormEvent, useState } from "react";
import type { ChatAnswer, Me } from "@/lib/contracts";
import { isChatAnswer } from "@/lib/contracts";

const SUGGESTIONS = [
  "What is the document retention period?",
  "How many contracts are accessible to me?",
  "Summarize the contract review process.",
  "What should I do when a litigation hold is issued?"
];

const retrievalLabel = { hybrid_rag: "Document retrieval", sql_rag: "Structured analysis" };
const accessLabel = { ok: "Answer available", role_restricted: "Unavailable for this role", no_accessible_results: "No accessible results" };

export default function Workbench({ me, onLogout }: { me: Me; onLogout: () => void }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<ChatAnswer | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);

  async function ask(value: string) {
    const clean = value.trim(); if (!clean || loading) return;
    setLoading(true); setError(false); setAnswer(null); setQuestion(clean);
    try {
      const response = await fetch("/api/chat", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ question: clean }) });
      if (response.status === 401) { onLogout(); return; }
      if (!response.ok) throw new Error("request");
      const data: unknown = await response.json();
      if (!isChatAnswer(data)) throw new Error("response");
      setAnswer(data);
    } catch { setError(true); } finally { setLoading(false); }
  }
  function submit(event: FormEvent) { event.preventDefault(); void ask(question); }
  async function logout() {
    try { await fetch("/api/session/logout", { method: "POST" }); } finally { onLogout(); }
  }

  return <div className="app-shell" data-testid="workbench-shell" data-responsive="sidebar-stack">
    <header className="masthead"><a href="#research" className="skip-link">Skip to research</a><div className="brand-mark">CB</div><strong>CounselBot</strong><span>LEGAL RESEARCH WORKBENCH</span><button onClick={logout}>Sign out</button></header>
    <aside className="context-panel" aria-label="Current access context">
      <p className="eyebrow">SIGNED IN</p><h1>{me.display_name}</h1><code>{me.username}</code>
      <section><h2>Role</h2><div className="tag-list"><span className="tag accent">{me.role.replaceAll("_", " ")}</span></div></section>
      <section><h2>Accessible collections</h2><div className="tag-list">{me.collections.length ? me.collections.map((value) => <span className="tag" key={value}>{value}</span>) : <span className="muted">No accessible collections</span>}</div></section>
      <section><h2>Assigned matters</h2><div className="tag-list">{me.matters.length ? me.matters.map((value) => <span className="tag" key={value}>{value}</span>) : <span className="muted">No assigned matters</span>}</div></section>
      <p className="authority-note">Access context is supplied by the authenticated API and cannot be changed here.</p>
    </aside>
    <main className="research" id="research">
      <div className="research-heading"><p className="step">RESEARCH SESSION</p><h2>Ask CounselBot</h2><p>Answers use only material accessible to your authenticated role and matters.</p></div>
      <form className="ask-form" onSubmit={submit}><label htmlFor="question">Ask a legal question</label><div><textarea id="question" value={question} maxLength={4000} rows={3} onChange={(e) => setQuestion(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} placeholder="e.g. What is the retention period for contract records?" /><button disabled={loading || !question.trim()} type="submit">Ask <span aria-hidden="true">→</span></button></div><small>{question.length} / 4000 · Enter to submit · Shift+Enter for a new line</small></form>
      <section className="suggestions" aria-labelledby="suggestions-title"><h3 id="suggestions-title">Suggested questions</h3><div>{SUGGESTIONS.map((item) => <button key={item} onClick={() => void ask(item)} disabled={loading}>{item}<span aria-hidden="true">↗</span></button>)}</div></section>
      <section className="answer-region" aria-live="polite" aria-atomic="false">
        {loading && <div className="loading" role="status"><span aria-hidden="true" />Researching accessible sources…</div>}
        {error && <div className="error-banner" role="alert"><strong>Unable to complete your request</strong><span>Try again or confirm the local CounselBot API is ready.</span></div>}
        {!loading && !error && !answer && <div className="empty-state"><span aria-hidden="true">§</span><h3>Ready for legal research</h3><p>Select a suggestion or enter a question above.</p></div>}
        {answer && <article className="answer-card">
          <header><p>COUNSELBOT RESPONSE</p><div><span className="status-badge">{retrievalLabel[answer.retrieval_type]}</span><span className={`status-badge ${answer.access_status !== "ok" ? "warning" : "success"}`}>{accessLabel[answer.access_status]}</span></div></header>
          <p className="answer-text">{answer.answer}</p>
          <section className="sources" aria-labelledby="sources-title"><h3 id="sources-title">Sources <span>{answer.sources.length}</span></h3>
            {answer.sources.length === 0 ? <p className="muted">No source documents accompany this response.</p> : <div>{answer.sources.map((source, index) => <article className="source-card" aria-label={`${source.source_document} source`} key={`${source.source_document}-${source.section_title}-${index}`}><span>{String(index + 1).padStart(2, "0")}</span><div><strong>{source.source_document}</strong><p>{source.section_title}</p><small>{source.collection}</small></div></article>)}</div>}
          </section>
        </article>}
      </section>
    </main>
  </div>;
}
