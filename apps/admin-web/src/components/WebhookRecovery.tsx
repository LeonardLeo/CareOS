"use client";

import { useRef, useState } from "react";
import { ErrorNote, InfoNote } from "./ui";
import type { Delivery, RecoveryReceipt } from "@/lib/webhooks";

export function WebhookRecovery({delivery,locale,canWrite}:{
  delivery:Delivery;locale:string;canWrite:boolean;
}){
  const es=locale==="es",tr=(en:string,sp:string)=>es?sp:en;
  const [open,setOpen]=useState(false);
  const [reason,setReason]=useState("");
  const [ack,setAck]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [receipt,setReceipt]=useState<RecoveryReceipt|null>(delivery.recovery_receipt);
  const pending=useRef<Record<string,unknown>|null>(null);
  const active=useRef(false);
  const [submitted,setSubmitted]=useState(false);
  const [conflicted,setConflicted]=useState(false);
  const reasons:Record<string,string>={
    already_recovered:tr("Manual recovery already recorded","Recuperación manual ya registrada"),
    not_exhausted:tr("Not an exhausted delivery","Entrega no agotada"),
    expired:tr("Outside the seven-day recovery window","Fuera del período de siete días"),
    inactive_subscription:tr("Subscription or event inactive","Suscripción o evento inactivo"),
  };
  async function queue(){
    if(active.current||receipt||conflicted||!ack||!reason.trim()||!delivery.last_attempt_at)return;
    active.current=true;setBusy(true);setError("");
    try{
      if(!pending.current)pending.current={
        request_reference:crypto.randomUUID(),
        expected_attempts:delivery.attempts,
        expected_last_attempt_at:delivery.last_attempt_at,
        rationale:reason.trim(),duplicate_delivery_acknowledged:true,
      };
      setSubmitted(true);
      const response=await fetch("/api/webhooks/requeue",{
        method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({subscription:delivery.subscription_id,delivery:delivery.id,payload:pending.current}),
      });
      if(response.status===409){setConflicted(true);setError(tr("Delivery changed. Reload before reviewing again.","La entrega cambió. Recargue antes de revisar."));return;}
      if(!response.ok)throw new Error(tr("Request not confirmed. Retry the same request or reload to inspect current history.","Solicitud no confirmada. Reintente la misma solicitud o recargue el historial."));
      const result:RecoveryReceipt=await response.json();
      setReceipt(result);setOpen(false);
    }catch(e){setError(e instanceof Error?e.message:tr("Request not confirmed","Solicitud no confirmada"));}
    finally{active.current=false;setBusy(false);}
  }
  if(receipt)return <div className="stack">
    <InfoNote title={tr("Recovery recorded","Recuperación registrada")} detail={tr("Queued for a separate worker attempt; not proof of remote delivery.","En cola para otro intento; no prueba la entrega remota.")}/>
    <p className="small">{tr("Previous attempts","Intentos anteriores")}: {receipt.previous_attempts}</p>
    <p className="small">{tr("Recovery recorded at","Recuperación registrada el")}: {new Date(receipt.queued_at).toISOString()}</p>
    <p className="small muted" style={{overflowWrap:"anywhere"}}>{tr("Receipt","Comprobante")}: {receipt.receipt_id}</p>
  </div>;
  if(delivery.recovery_blocked)return <p className="small muted">{reasons[delivery.recovery_blocked]??tr("Recovery unavailable","Recuperación no disponible")}</p>;
  if(!canWrite)return <p className="small muted">{tr("Administrator review required","Se requiere revisión administrativa")}</p>;
  return <div className="stack">
    {!open?<button type="button" className="button button--secondary" onClick={()=>setOpen(true)}>{tr("Review recovery","Revisar recuperación")}</button>:<>
      <InfoNote title={tr("One additional retry cycle","Un ciclo adicional de reintentos")} detail={tr("Confirm the receiver has been repaired and deduplicates the original delivery ID. A previous attempt may already have reached it.","Confirme que el receptor se reparó y deduplica el ID original. Un intento anterior pudo haber llegado.")}/>
      <label className="field__label" htmlFor={"reason-"+delivery.id}>{tr("Recovery reason","Motivo de recuperación")}</label>
      <textarea id={"reason-"+delivery.id} className="field__input" rows={3} maxLength={500} value={reason} disabled={submitted||busy} onChange={e=>setReason(e.target.value)}/>
      <label className="handover-confirmation"><input type="checkbox" checked={ack} disabled={submitted||busy} onChange={e=>setAck(e.target.checked)}/><span>{tr("I acknowledge duplicate-delivery risk","Reconozco el riesgo de entrega duplicada")}</span></label>
      <button type="button" className="button" disabled={!ack||!reason.trim()||busy||conflicted} onClick={queue}>{busy?tr("Queuing…","Encolando…"):submitted?tr("Retry same request","Reintentar la misma solicitud"):tr("Queue reviewed recovery","Encolar recuperación revisada")}</button>
      {!submitted&&<button type="button" className="button button--secondary" onClick={()=>setOpen(false)}>{tr("Cancel review","Cancelar revisión")}</button>}
      {error&&<ErrorNote title={tr("Recovery not confirmed","Recuperación no confirmada")} detail={error}/>}
    </>}
  </div>;
}
