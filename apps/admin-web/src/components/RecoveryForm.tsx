"use client";

import { useRef, useState, type FormEvent, type ReactNode } from "react";

/**
 * Keep sensitive draft content only in the mounted form. No URL, local storage,
 * analytics or server-side draft. A retry after an uncertain response uses the
 * same office/event reference and exact input; full reload intentionally discards it.
 */
export function RecoveryForm({ action, errorMessage, busyMessage, children, destination = "recovery" }: {
  action: string;
  errorMessage: string;
  busyMessage: string;
  children: ReactNode;
  destination?: "recovery" | "correction";
}) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const active = useRef(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current) return;
    active.current = true;
    const form = event.currentTarget;
    const body = new FormData(form);
    setBusy(true);
    setFailed(false);
    try {
      const response = await fetch(action, { method: "POST", body, credentials: "same-origin" });
      const target = new URL(response.url);
      const expected = new RegExp(`^/exceptions/${destination}/[a-f0-9-]{36}"use client";

import { useRef, useState, type FormEvent, type ReactNode } from "react";

/**
 * Keep sensitive draft content only in the mounted form. No URL, local storage,
 * analytics or server-side draft. A retry after an uncertain response uses the
 * same office/event reference and exact input; full reload intentionally discards it.
 */
export function RecoveryForm({ action, errorMessage, busyMessage, children, destination = "recovery" }: {
  action: string;
  errorMessage: string;
  busyMessage: string;
  children: ReactNode;
  destination?: "recovery" | "correction";
}) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const active = useRef(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current) return;
    active.current = true;
    const form = event.currentTarget;
    const body = new FormData(form);
    setBusy(true);
    setFailed(false);
    try {
      const response = await fetch(action, { method: "POST", body, credentials: "same-origin" });
, "i");
      // Route handlers return 303 to the persisted case or an error page.
      // Never discard the current draft on an error or authentication redirect.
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
    {failed && <p className="notice" role="alert">{errorMessage}</p>}
    <fieldset disabled={busy} style={{border: 0, padding: 0, margin: 0, minWidth: 0}} className="stack">
      {children}
    </fieldset>
    {busy && <p role="status" className="muted small">{busyMessage}</p>}
  </form>;
}
