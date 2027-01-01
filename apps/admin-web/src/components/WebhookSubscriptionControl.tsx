"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ErrorNote, InfoNote } from "./ui";

export function WebhookSubscriptionControl({id,status,failures,locale}:{
  id:string;status:string;failures:number;locale:string;
}){
  const es=locale==="es",tr=(en:string,sp:string)=>es?sp:en;
  const [open,setOpen]=useState(false),[ack,setAck]=useState(false),[busy,setBusy]=useState(false);
  const [error,setError]=useState(""),[done,setDone]=useState(false);
  const active=useRef(false),router=useRouter(),pausing=status==="active";
  async function submit(){
    if(!ack||busy||done||active.current)return;
    active.current=true;setBusy(true);setError("");
    try{
      const response=await fetch("/api/webhooks/status",{
        method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({subscription:id,status:pausing?"paused":"active",expected_status:status,expected_consecutive_failures:failures}),
      });
      if(!response.ok)throw new Error(tr("Change not confirmed. Reload current status before trying again.","Cambio no confirmado. Recargue el estado antes de reintentar."));
      setDone(true);router.refresh();
    }catch(e){setError(e instanceof Error?e.message:tr("Change not confirmed","Cambio no confirmado"));}
    finally{active.current=false;setBusy(false);}
  }
  if(done)return <p role="status">{tr("Status change recorded. Refreshing current state.","Cambio registrado. Actualizando estado.")}</p>;
  return <div className="stack">
    {!open?<button type="button" className="button button--secondary" onClick={()=>setOpen(true)}>{pausing?tr("Review pause","Revisar pausa"):tr("Review activation","Revisar activación")}</button>:<>
      <InfoNote title={pausing?tr("Pause delivery","Pausar entrega"):tr("Activate subscription","Activar suscripción")} detail={pausing?tr("Pending deliveries may be abandoned by the worker. An in-flight request may already have reached the receiver.","El trabajador puede abandonar entregas pendientes. Una solicitud en curso pudo haber llegado."):tr("Activation clears consecutive failures. It does not automatically replay abandoned deliveries.","La activación borra los fallos consecutivos. No reenvía automáticamente entregas abandonadas.")}/>
      <label className="handover-confirmation"><input type="checkbox" checked={ack} disabled={busy} onChange={e=>setAck(e.target.checked)}/><span>{tr("I reviewed the effect on this subscription","Revisé el efecto sobre esta suscripción")}</span></label>
      <button type="button" className="button" disabled={!ack||busy||!!error} onClick={submit}>{pausing?tr("Confirm pause","Confirmar pausa"):tr("Confirm activation","Confirmar activación")}</button>
      <button type="button" className="button button--secondary" disabled={busy||!!error} onClick={()=>{setOpen(false);setAck(false);}}>{tr("Cancel review","Cancelar revisión")}</button>
      {error&&<ErrorNote title={tr("Subscription change not confirmed","Cambio de suscripción no confirmado")} detail={error}/>}
    </>}
  </div>;
}
