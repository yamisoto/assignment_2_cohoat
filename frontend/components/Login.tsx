"use client";

import { useState } from "react";
import { DEMO_USERS } from "@/lib/demo-users";

export default function Login({ onLogin }: { onLogin: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState(false);
  async function login(username: string) {
    setBusy(username); setError(false);
    try {
      const response = await fetch("/api/session/login", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ username }) });
      if (!response.ok) throw new Error("login");
      onLogin();
    } catch { setError(true); } finally { setBusy(null); }
  }
  return <main className="login-layout">
    <section className="login-intro" aria-labelledby="login-title">
      <p className="eyebrow">VERIDIAN LEGAL · LOCAL DEMO</p>
      <h1 id="login-title">CounselBot</h1>
      <p className="lead">Authorized legal research across documents and structured matter data.</p>
      <div className="trust-note"><strong>Private by design</strong><span>Session credentials remain on the server and expire automatically.</span></div>
    </section>
    <section className="account-panel" aria-labelledby="account-title">
      <div><p className="step">01 / SELECT PROFILE</p><h2 id="account-title">Enter the workbench</h2><p>Choose a seeded identity. Access is resolved by the API.</p></div>
      {error && <p role="alert" className="error-banner">Unable to start a session. Confirm the local API is available.</p>}
      <div className="account-grid">
        {DEMO_USERS.map((user, i) => <button key={user.username} className="account-card" onClick={() => login(user.username)} disabled={busy !== null} aria-label={`${user.displayName}, ${user.detail}`}>
          <span className="account-index">{String(i + 1).padStart(2, "0")}</span><span><strong>{user.displayName}</strong><small>{user.detail}</small><code>{user.username}</code></span><span aria-hidden="true" className="arrow">→</span>
        </button>)}
      </div>
      {busy && <p role="status" aria-live="polite">Establishing secure session…</p>}
    </section>
  </main>;
}
