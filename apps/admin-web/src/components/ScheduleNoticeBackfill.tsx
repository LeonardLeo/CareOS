"use client";

import { useRef, useState } from "react";
import { ErrorNote, InfoNote } from "./ui";
import { useRouter } from "next/navigation";

interface Candidate {
  source_audit_id:string;visit_id:string;kind:"assignment_replaced"|"assignment_released";
  original_change_at:string;scheduled_start:string;scheduled_end:string;historical_only:true;
  time_basis:"source_audit"|"retained_visit";
}
interface Review {
  items:Candidate[];snapshot_token:string;unverifiable:number;created:number;
}
export function ScheduleNoticeBackfill({caregiver,locale}:{
  caregiver:string;locale:string;
}){
  const es=locale==="es",tr=(en:string,sp:string)=>es?sp:en;
  const [start,setStart]=useState(""),[end,setEnd]=useState("");
  const [review,setReview]=useState<Review|null>(null),[result,setResult]=useState<Review|null>(null);
  const [busy,setBusy]=useState(false),[ack,setAck]=useState(false),[error,setError]=useState("");
  const active=useRef(false),router=useRouter();
  const iso=(s:string)=>new Date(s+":00Z").toISOString();
  const date=(s:string)=>new Date(s).toLocaleString(es?"es-ES":"en-GB",{dateStyle:"medium",timeStyle:"short",timeZone:"UTC"})+" UTC";
  async function submit(apply:boolean){
    if(active.current||!start||!end||(apply&&(!review||!ack||!review.items.length)))return;
    active.current=true;setBusy(true);setError("");
    try{
      const response=await fetch("/api/schedule-changes/backfill",{
        method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({caregiver,start:iso(start),end:iso(end),...(apply?{expected_token:review!.snapshot_token}:{})}),
      });
      if(!response.ok){
        if(response.status===409||apply){setReview(null);setAck(false);}
        throw new Error(response.status===409?tr("History changed. Review again.","El historial cambió. Revise de nuevo."):tr("Request not confirmed. Review the current history before retrying. Use a completed interval of at most 31 days.","Solicitud no confirmada. Revise el historial antes de reintentar. Use un intervalo terminado de hasta 31 días."));
      }
      const data:Review=await response.json();
      if(apply){setResult(data);setReview(null);setAck(false);router.refresh();}
      else {setReview(data);setAck(false);setResult(null);}
    }catch(e){if(apply){setReview(null);setAck(false);}setError(e instanceof Error?e.message:tr("Request not confirmed","Solicitud no confirmada"));}
    finally{active.current=false;setBusy(false);}
  }
  return <details className="availability-tool">
    <summary>{tr("Reconstruct historical notices","Reconstruir avisos históricos")}</summary>
    <div className="stack" style={{marginTop:"var(--space-3)"}}>
      <InfoNote title={tr("History only, not delivery","Solo historial, no entrega")} detail={tr("Review missing records from the original assignment audit. Reconstruction never sends a notice or creates an acknowledgment. Contact the caregiver directly for urgent changes.","Revise registros faltantes de la auditoría original. La reconstrucción nunca envía avisos ni confirma lecturas. Contacte al cuidador directamente para cambios urgentes.")}/>
      <div className="grid-2">
        <div className="field"><label className="field__label" htmlFor="backfill-start">{tr("Interval start (UTC)","Inicio del intervalo (UTC)")}</label><input className="field__input" id="backfill-start" type="datetime-local" value={start} disabled={busy||!!review} onChange={e=>setStart(e.target.value)}/></div>
        <div className="field"><label className="field__label" htmlFor="backfill-end">{tr("Interval end (UTC, exclusive)","Fin del intervalo (UTC, exclusivo)")}</label><input className="field__input" id="backfill-end" type="datetime-local" value={end} disabled={busy||!!review} onChange={e=>setEnd(e.target.value)}/></div>
      </div>
      {!review&&<button type="button" className="button button--secondary" disabled={busy||!start||!end||start>=end} onClick={()=>void submit(false)}>{tr("Preview missing history","Previsualizar historial faltante")}</button>}
      {review&&<>
        <p role="status">{tr("Records eligible for reconstruction","Registros aptos para reconstrucción")}: {review.items.length} · {tr("Unverifiable source records","Registros no verificables")}: {review.unverifiable}</p>
        <div className="stack" style={{maxHeight:"28rem",overflowY:"auto"}}>
          {review.items.map(item=><div key={item.source_audit_id} className="suggestion">
            <strong>{item.kind==="assignment_replaced"?tr("Caregiver replaced","Cuidador reemplazado"):tr("Assignment released","Asignación liberada")}</strong>
            <p>{date(item.scheduled_start)} – {date(item.scheduled_end)}</p>
            <p className="small">{tr("Original change","Cambio original")}: {date(item.original_change_at)}</p>
            <p className="small">{item.time_basis==="source_audit"?tr("Times from original audit","Horario de la auditoría original"):tr("Times from retained visit; not a source snapshot","Horario de la visita conservada; no es una captura original")}</p>
            <p className="small muted" style={{overflowWrap:"anywhere"}}>{tr("Source audit","Auditoría original")}: {item.source_audit_id}</p>
          </div>)}
        </div>
        {!!review.items.length&&<>
          <label className="handover-confirmation"><input type="checkbox" checked={ack} disabled={busy} onChange={e=>setAck(e.target.checked)}/><span>{tr("I reviewed these records and understand they are historical only.","Revisé los registros y entiendo que son solo históricos.")}</span></label>
          <button className="button" type="button" disabled={busy||!ack} onClick={()=>void submit(true)}>{tr("Record reconstructed history","Registrar historial reconstruido")}</button>
        </>}
        <button type="button" className="button button--secondary" disabled={busy} onClick={()=>{setReview(null);setAck(false);}}>{tr("Change interval","Cambiar intervalo")}</button>
      </>}
      {result&&<p role="status">{tr("Historical records created","Registros históricos creados")}: {result.created}</p>}
      {error&&<ErrorNote title={tr("Reconstruction not confirmed","Reconstrucción no confirmada")} detail={error}/>}
    </div>
  </details>;
}
