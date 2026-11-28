"use client";

import { useCallback, useEffect, useState } from "react";
import Login from "@/components/Login";
import Workbench from "@/components/Workbench";
import type { Me } from "@/lib/contracts";
import { isMe } from "@/lib/contracts";

export default function CounselBotApp() {
  const [me, setMe] = useState<Me | null>(null);
  const [checking, setChecking] = useState(true);
  const refresh = useCallback(async () => {
    setChecking(true);
    try {
      const response = await fetch("/api/session/me", { cache: "no-store" });
      if (!response.ok) { setMe(null); return; }
      const data: unknown = await response.json();
      setMe(isMe(data) ? data : null);
    } catch { setMe(null); } finally { setChecking(false); }
  }, []);
  useEffect(() => {
    let active = true;
    void fetch("/api/session/me", { cache: "no-store" })
      .then(async (response) => response.ok ? response.json() as Promise<unknown> : null)
      .then((data) => { if (active) setMe(isMe(data) ? data : null); })
      .catch(() => { if (active) setMe(null); })
      .finally(() => { if (active) setChecking(false); });
    return () => { active = false; };
  }, []);
  if (checking) return <main className="boot" role="status">Loading secure workbench…</main>;
  return me ? <Workbench me={me} onLogout={() => setMe(null)} /> : <Login onLogin={refresh} />;
}
