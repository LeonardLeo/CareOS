"use client";

import { useRef, useState } from "react";

const MAX_BYTES = 25 * 1024 * 1024;

export function LocalDigestInput({id, labels}: {
  id: string;
  labels: { observed:string; compute:string; help:string; failed:string; busy:string };
}) {
  const [digest,setDigest] = useState("");
  const [busy,setBusy] = useState(false);
  const [failed,setFailed] = useState(false);
  const generation = useRef(0);
  async function compute(file: File | undefined) {
    const current = ++generation.current;
    setFailed(false);
    setDigest("");
    if (!file) { setBusy(false); return; }
    if (file.size > MAX_BYTES || !globalThis.crypto?.subtle) {
      setFailed(true); setBusy(false); return;
    }
    setBusy(true);
    try {
      const bytes = await file.arrayBuffer();
      const hash = await crypto.subtle.digest("SHA-256",bytes);
      if (current === generation.current) setDigest(Array.from(new Uint8Array(hash), b=>b.toString(16).padStart(2,"0")).join(""));
    } catch {
      if (current === generation.current) setFailed(true);
    } finally {
      if (current === generation.current) setBusy(false);
    }
  }
  return <div className="stack">
    <label className="field__label" htmlFor={id+"-file"}>{labels.compute}</label>
    <input id={id+"-file"} type="file" className="field__input" onChange={e=>{
      const file = e.currentTarget.files?.[0];
      e.currentTarget.value = "";
      void compute(file);
    }} />
    <p className="small muted">{labels.help}</p>
    {busy && <p role="status">{labels.busy}</p>}
    {failed && <p role="alert">{labels.failed}</p>}
    <label className="field__label" htmlFor={id}>{labels.observed}</label>
    <input className="field__input" id={id} name="observed_sha256" value={digest} onChange={e=>{++generation.current;setBusy(false);setDigest(e.target.value);}} required pattern="[0-9a-fA-F]{64}" maxLength={64} autoComplete="off" readOnly={busy}/>
  </div>;
}
