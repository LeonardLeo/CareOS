"use client";

import { useRef, useState } from "react";
import type { RotaEditCandidate, RotaEditPreview, RotaEditReceipt, RotaEditRequest } from "@/lib/api";
import { Card, ErrorNote, InfoNote } from "./ui";

export function RotaEditWorkspace({plan,items,zone,locale,canWrite,receiptUrl}:{
  plan:string;items:RotaEditCandidate[];zone:string;locale:string;canWrite:boolean;receiptUrl:string;
}) {
  const es=locale==="es";
  const tr=(en:string,sp:string)=>es?sp:en;
  const fmt=new Intl.DateTimeFormat(es?"es-ES":"en-GB",{
    timeZone:zone,year:"numeric",month:"short",day:"numeric",hour:"numeric",minute:"2-digit",timeZoneName:"short",
  });
  const show=(value:string)=>fmt.format(new Date(value));
  const [selected,setSelected]=useState<Record<string,{mode:"cancel"|"move";minutes:string}>>({});
  const [rationale,setRationale]=useState("");
  const [preview,setPreview]=useState<RotaEditPreview|null>(null);
  const [reviewed,setReviewed]=useState<RotaEditRequest|null>(null);
  const [reference,setReference]=useState("");
  const [ack,setAck]=useState(false);
  const [receipt,setReceipt]=useState<RotaEditReceipt|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const active=useRef(false);
  const locked=busy||receipt!==null;
  const count=Object.keys(selected).length;
  const blockerLabels:Record<string,string>={
    recorded_evv:tr("Recorded EVV","EVV registrado"),
    protected_status:tr("Assigned or protected visit","Visita asignada o protegida"),
    past:tr("Already started","Ya iniciada"),
    protected_reference:tr("Protected reference","Referencia protegida"),
    outside_plan:tr("Outside plan dates or in the past","Fuera del plan o en el pasado"),
    same_start:tr("Unchanged start","Inicio sin cambios"),
    overlap:tr("Overlapping or existing occurrence","Ocurrencia existente o superpuesta"),
    recurrence_slot:tr("Reserved recurring occurrence","Ocurrencia recurrente reservada"),
  };
  const blocker=(code:string|null)=>blockerLabels[code??""]??code??tr("Eligible","Elegible");
  function invalidate(){setPreview(null);setReviewed(null);setAck(false);setError("");}
  function toggle(id:string,checked:boolean){
    invalidate();
    setSelected(old=>{
      const next={...old};
      if(checked)next[id]={mode:"cancel",minutes:"60"};else delete next[id];
      return next;
    });
  }
  function update(id:string,value:{mode:"cancel"|"move";minutes:string}){
    invalidate();setSelected(old=>({...old,[id]:value}));
  }
  async function send(operation:"preview"|"apply",payload:unknown){
    const response=await fetch("/api/care-plans/rota-edit",{
      method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",
      body:JSON.stringify({plan,operation,payload}),
    });
    const result=await response.json();
    if(!response.ok)throw new Error(result.message??tr("Request failed","Solicitud fallida"));
    return result;
  }
  async function review(){
    if(active.current||!count||count>50||!rationale.trim())return;
    active.current=true;setBusy(true);invalidate();
    try {
      const edits=items.filter(item=>selected[item.visit_id]).map(item=>{
        const edit=selected[item.visit_id];
        if(!edit)throw new Error(tr("Selection changed; review again.","La selección cambió; revise de nuevo."));
        const minutes=Number(edit.minutes);
        if(edit.mode==="move"&&(!Number.isInteger(minutes)||minutes===0||Math.abs(minutes)>44640))
          throw new Error(tr("Use a nonzero whole-minute shift within 31 days.","Use un cambio de minutos enteros distinto de cero dentro de 31 días."));
        return {visit_id:item.visit_id,replacement_start:edit.mode==="cancel"?null:
          new Date(Date.parse(item.start)+minutes*60000).toISOString()};
      });
      const body={edits,rationale:rationale.trim()};
      const result:RotaEditPreview=await send("preview",body);
      setReviewed(body);setPreview(result);setReference(crypto.randomUUID());
    }catch(e){setError(e instanceof Error?e.message:tr("Review failed","Falló la revisión"));}
    finally{active.current=false;setBusy(false);}
  }
  async function apply(){
    if(active.current||!preview?.can_apply||!reviewed||!ack||!reference||receipt)return;
    active.current=true;setBusy(true);setError("");
    try{
      const result:RotaEditReceipt=await send("apply",{
        ...reviewed,request_reference:reference,snapshot_token:preview.snapshot_token,
        acknowledge_cancellation:true,
      });
      setReceipt(result);
    }catch(e){setError(e instanceof Error?e.message:tr("Apply failed","No se aplicaron los cambios"));}
    finally{active.current=false;setBusy(false);}
  }
  return <>
    <Card title={tr("Select visits to edit","Seleccione las visitas a editar")}>
      <p className="small muted">{tr("Only future unassigned visits may be changed. Moving a visit cancels the original and creates an unassigned replacement of the same duration. Offsets are elapsed minutes, not wall-clock arithmetic.","Solo se pueden cambiar visitas futuras sin asignar. Mover una visita cancela la original y crea otra sin asignar de igual duración. Los cambios son minutos transcurridos, no horas locales.")}</p>
      {!items.length&&<InfoNote title={tr("No persisted visits in this window.","No hay visitas guardadas en este período.")}/>}
      <fieldset disabled={locked||!canWrite} style={{border:0,padding:0,margin:0,minWidth:0}} className="stack">
        {items.map(item=>{
          const edit=selected[item.visit_id];
          return <div className="suggestion" key={item.visit_id} data-edit-visit={item.visit_id}>
            <label className="handover-confirmation">
              <input type="checkbox" checked={!!edit} disabled={!!item.blocked||(!edit&&count>=50)} onChange={e=>toggle(item.visit_id,e.target.checked)}/>
              <span>{show(item.start)} – {show(item.end)}</span>
            </label>
            <p className="small muted">{blocker(item.blocked)}</p>
            {edit&&<div className="rota-fields">
              <div><label className="field__label" htmlFor={"edit-"+item.visit_id}>{tr("Action","Acción")}</label>
                <select className="field__input" id={"edit-"+item.visit_id} value={edit.mode} onChange={e=>update(item.visit_id,{...edit,mode:e.target.value==="move"?"move":"cancel"})}>
                  <option value="cancel">{tr("Cancel","Cancelar")}</option><option value="move">{tr("Move","Mover")}</option>
                </select></div>
              {edit.mode==="move"&&<div><label className="field__label" htmlFor={"shift-"+item.visit_id}>{tr("Shift by minutes (+ later, − earlier)","Cambio en minutos (+ después, − antes)")}</label>
                <input className="field__input" id={"shift-"+item.visit_id} type="number" min="-44640" max="44640" step="1" value={edit.minutes} onChange={e=>update(item.visit_id,{...edit,minutes:e.target.value})}/></div>}
            </div>}
          </div>;
        })}
        <label className="field__label" htmlFor="edit-rationale">{tr("Reason for changes","Motivo de los cambios")}</label>
        <textarea className="field__input" id="edit-rationale" value={rationale} maxLength={1000} rows={3} onChange={e=>{invalidate();setRationale(e.target.value);}}/>
        <button type="button" className="button" disabled={!count||!rationale.trim()||locked} onClick={review}>{tr("Review selected visits","Revisar visitas seleccionadas")} ({count}/50)</button>
      </fieldset>
      {!canWrite&&<InfoNote title={tr("Read-only access","Acceso de solo lectura")}/>}
      {error&&<ErrorNote title={tr("Edit not completed","Cambio no completado")} detail={error}/>}
      {busy&&<p role="status">{tr("Processing…","Procesando…")}</p>}
    </Card>
    {preview&&!receipt&&<Card title={tr("Review exact changes","Revise los cambios exactos")}>
      {preview.items.map(item=><div className="suggestion" key={item.visit_id}>
        <p>{show(item.start)} – {show(item.end)}</p>
        <strong>{item.replacement_start&&item.replacement_end?show(item.replacement_start)+" – "+show(item.replacement_end):tr("Cancel without replacement","Cancelar sin reemplazo")}</strong>
        <p className="small muted">{blocker(item.blocked)}</p>
      </div>)}
      {!preview.can_apply?<InfoNote title={tr("Resolve every blocked row before applying.","Resuelva todas las filas bloqueadas antes de aplicar.")}/>:<>
        <label className="handover-confirmation"><input type="checkbox" checked={ack} disabled={busy} onChange={e=>setAck(e.target.checked)}/><span>{tr("I reviewed all changes. Originals will be cancelled and any replacements will be unassigned.","Revisé todos los cambios. Las originales se cancelarán y los reemplazos quedarán sin asignar.")}</span></label>
        <button type="button" className="button" disabled={!ack||busy} onClick={apply}>{tr("Apply reviewed edits","Aplicar cambios revisados")}</button>
      </>}
    </Card>}
    {receipt&&<Card title={tr("Edits recorded","Cambios registrados")}>
      <p role="status">{receipt.changes.length} {tr("visits changed","visitas modificadas")}</p>
      <a href={receiptUrl+"&batch="+encodeURIComponent(receipt.batch_id)}>{tr("Inspect recorded receipt","Ver comprobante registrado")}</a>
    </Card>}
  </>;
}
