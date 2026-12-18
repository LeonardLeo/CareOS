"use client";

import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { ErrorNote } from "./ui";

/** Preserve the mounted draft and stable retry reference without persistent browser storage. */
export function RecoveryForm({ action, errorMessage, busyMessage, children, destination = "recovery" }: {
  action: string;
  errorMessage: string;
  busyMessage: string;
  children: ReactNode;
  destination?: "recovery" | "correction" | "reconciliation" | "impact" | "rota";
}) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const active = useRef(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current) return;
    active.current = true;
    const body = new FormData(event.currentTarget);
    setBusy(true);
    setFailed(false);
    try {
      const response = await fetch(action, { method: "POST", body, credentials: "same-origin" });
      const target = new URL(response.url);
      const expected = destination === "rota"
        ? /^\/clients\/[a-f0-9-]{36}\/rota\/assignments$/i
        : destination === "correction"
        ? /^\/exceptions\/correction\/[a-f0-9-]{36}$/i
        : destination === "reconciliation"
          ? /^\/exceptions\/reconciliation\/[a-f0-9-]{36}$/i
          : destination === "impact"
            ? /^\/exceptions\/impact\/[a-f0-9-]{36}$/i
            : /^\/exceptions\/recovery\/[a-f0-9-]{36}$/i;
      // Do not discard the current draft on an error or authentication redirect.
      if (!response.ok || target.origin !== window.location.origin ||
          !expected.test(target.pathname) ||
          target.searchParams.has("error") || target.searchParams.has("event_error")) {
        setFailed(true);
        return;
      }
      window.location.assign(target.href);
    } catch {
      setFailed(true);
    } finally {
      active.current = false;
      setBusy(false);
    }
  }

  return <form method="post" action={action} onSubmit={submit} className="stack" aria-busy={busy}>
    {failed && <ErrorNote title={errorMessage} />}
    <fieldset disabled={busy} style={{border: 0, padding: 0, margin: 0, minWidth: 0}} className="stack">
      {children}
    </fieldset>
    {busy && <p role="status" className="muted small">{busyMessage}</p>}
  </form>;
}
