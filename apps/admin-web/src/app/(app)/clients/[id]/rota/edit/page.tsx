import Link from "next/link";
import { Card, ErrorNote } from "@/components/ui";
import { RotaEditWorkspace } from "@/components/RotaEditWorkspace";
import { api, ApiError } from "@/lib/api";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";
import { addCalendarDays, planDate } from "@/lib/plan-calendar";

export const dynamic="force-dynamic";
export default async function RotaEditPage({params,searchParams}:{
  params:Promise<{id:string}>;
  searchParams:Promise<{plan?:string;window_start?:string;window_end?:string;batch?:string;before?:string;mode?:string}>;
}){
  const session=await getSession();
  if(!session)return null;
  const locale=await getLocale(), es=locale==="es";
  const tr=(en:string,sp:string)=>es?sp:en;
  const {id}=await params,q=await searchParams,root=`/clients/${id}/rota/edit`;
  try{
    const [client,plans]=await Promise.all([api.client(session.token,id),api.carePlans(session.token,id)]);
    const plan=plans.find(p=>p.id===q.plan);
    if(!plan)return <ErrorNote title={tr("Select a valid care plan","Seleccione un plan válido")}/>;
    const zone=String(plan.visit_frequency_rule?.timezone??"UTC");
    const today=planDate(new Date(),zone),start=q.window_start??today,end=q.window_end??addCalendarDays(today,7);
    const query=new URLSearchParams({plan:plan.id,window_start:start,window_end:end});
    const replacementMode=q.mode==="replace",releaseMode=q.mode==="release-move";
    const modeQuery=new URLSearchParams(query);
    if(replacementMode)modeQuery.set("mode","replace");
    if(releaseMode)modeQuery.set("mode","release-move");
    const here=root+"?"+modeQuery;
    const history=await api.rotaEditHistory(session.token,plan.id,q.before);
    const receipt=q.batch?await api.rotaEditReceipt(session.token,plan.id,q.batch):null;
    const canWrite=["owner_admin","scheduler"].includes(session.role);
    const candidates=receipt?null:await api.rotaEditCandidates(session.token,plan.id,start,end);
    const caregivers=replacementMode||releaseMode||receipt?.snapshot.items.some(item=>item.replacement_caregiver_id||item.assignment_released)?await api.caregivers(session.token):[];
    const name=(id:string|null)=>caregivers.find(c=>c.id===id)?.legal_name??id??"—";
    const fmt=new Intl.DateTimeFormat(es?"es-ES":"en-GB",{timeZone:zone,year:"numeric",month:"short",day:"numeric",hour:"numeric",minute:"2-digit",timeZoneName:"short"});
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{tr("Bulk rota editing","Edición de turnos por lote")}</h1><p className="page-subtitle">{client.legal_name} · {zone}</p></div>
        <Link className="button button--secondary" href={`/clients/${id}/rota?${query}`}>{tr("Return to rota","Volver a los turnos")}</Link>
      </header>
      {receipt?<Card title={tr("Recorded edit receipt","Comprobante registrado")}>
        <p>#{receipt.sequence} · {receipt.request.rationale}</p>
        <p className="small muted">{tr("Historical snapshot, not current schedule.","Instantánea histórica, no el horario actual.")}</p>
        {receipt.snapshot.items.map(item=><div className="suggestion" key={item.visit_id}>
          <p>{fmt.format(new Date(item.start))} – {fmt.format(new Date(item.end))}</p>
          <p>{item.replacement_caregiver_id?name(item.caregiver_id)+" → "+name(item.replacement_caregiver_id):item.replacement_start&&item.replacement_end?fmt.format(new Date(item.replacement_start))+" – "+fmt.format(new Date(item.replacement_end)):tr("Cancelled","Cancelada")}</p>
          {item.assignment_released&&<p className="small muted" style={{overflowWrap:"anywhere"}}>{tr("Released caregiver","Cuidador liberado")}: {name(item.caregiver_id)} · {item.caregiver_id} · {tr("New visit unassigned","Nueva visita sin asignar")}</p>}
          {item.replacement_caregiver_id&&<p className="small muted" style={{overflowWrap:"anywhere"}}>{item.caregiver_id} → {item.replacement_caregiver_id} · {tr("Names from current roster; IDs are historical.","Nombres de la lista actual; los identificadores son históricos.")}</p>}
          <p className="small" style={{overflowWrap:"anywhere"}}>{receipt.changes.find(c=>c.visit_id===item.visit_id)?.replacement_visit_id??"—"}</p>
        </div>)}
        <Link href={here}>{tr("Return to editor","Volver al editor")}</Link>
      </Card>:<>
        <Card title={tr("Choose operation","Seleccione la operación")}>
          <div className="suggestion__actions">
            <Link className={"button"+(replacementMode||releaseMode?" button--secondary":"")} aria-current={!replacementMode&&!releaseMode?"page":undefined} href={root+"?"+query}>{tr("Cancel or move visits","Cancelar o mover visitas")}</Link>
            <Link className={"button"+(!replacementMode?" button--secondary":"")} aria-current={replacementMode?"page":undefined} href={root+"?"+query+"&mode=replace"}>{tr("Replace caregivers","Reemplazar cuidadores")}</Link>
            <Link className={"button"+(!releaseMode?" button--secondary":"")} aria-current={releaseMode?"page":undefined} href={root+"?"+query+"&mode=release-move"}>{tr("Move assigned visits","Mover visitas asignadas")}</Link>
          </div>
        </Card>
        <Card title={tr("Persisted visit window","Período de visitas guardadas")}>
          <form method="get" action={root} className="stack">
            <input type="hidden" name="plan" value={plan.id}/>
            {(replacementMode||releaseMode)&&<input type="hidden" name="mode" value={releaseMode?"release-move":"replace"}/>} 
            <div className="rota-fields"><div><label className="field__label" htmlFor="edit-from">{tr("From","Desde")}</label><input className="field__input" id="edit-from" type="date" name="window_start" defaultValue={start} required/></div>
              <div><label className="field__label" htmlFor="edit-to">{tr("To","Hasta")}</label><input className="field__input" id="edit-to" type="date" name="window_end" defaultValue={end} required/></div></div>
            <button className="button button--secondary" type="submit">{tr("Load visits","Cargar visitas")}</button>
          </form>
        </Card>
        {candidates&&<RotaEditWorkspace key={plan.id+start+end+String(replacementMode)+String(releaseMode)} releaseMode={releaseMode} replacementMode={replacementMode} caregivers={caregivers.map(c=>({id:c.id,legal_name:c.legal_name}))} plan={plan.id} items={candidates.items} zone={candidates.timezone} locale={locale} canWrite={canWrite} receiptUrl={here}/>}
      </>}
      <Card title={tr("Edit history","Historial de cambios")}>
        {!history.items.length&&<p>{tr("No recorded batches.","No hay lotes registrados.")}</p>}
        {history.items.map(item=><div className="suggestion" key={item.batch_id}><Link href={here+"&batch="+item.batch_id}>#{item.sequence} · {fmt.format(new Date(item.recorded_at))} · {item.count} {tr("visits","visitas")}</Link></div>)}
        {q.before&&<Link href={here}>{tr("Newest","Más recientes")}</Link>}
        {history.next_before_sequence&&<Link href={here+"&before="+history.next_before_sequence}>{tr("Earlier","Anteriores")}</Link>}
      </Card>
    </>;
  }catch(e){return <ErrorNote title={tr("Could not load rota editing","No se pudo cargar la edición")} detail={e instanceof ApiError?e.message:undefined}/>;}
}
