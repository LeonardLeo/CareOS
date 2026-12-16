import Link from "next/link";
import { ScheduleNoticeBackfill } from "@/components/ScheduleNoticeBackfill";
import { Card, EmptyState, ErrorNote, InfoNote, SeverityBadge } from "@/components/ui";
import { api, apiFetch } from "@/lib/api";
import { getSession } from "@/lib/session";
import { getLocale } from "@/lib/locale";

export const dynamic="force-dynamic";
interface Notice {
  notice_id:string;visit_id:string;kind:"assignment_replaced"|"assignment_released";
  scheduled_start:string;scheduled_end:string;issued_at:string;
  receipt_id:string|null;acknowledged_at:string|null;historical_only:boolean;original_change_at:string|null;
  source_audit_id:string|null;time_basis:"source_audit"|"retained_visit"|null;
}
export default async function ScheduleChangePage({searchParams}:{
  searchParams:Promise<{caregiver?:string;filter?:string;before_at?:string;before_id?:string}>;
}){
  const session=await getSession();
  if(!session)return null;
  const locale=await getLocale(),es=locale==="es",tr=(en:string,sp:string)=>es?sp:en;
  if(!["owner_admin","scheduler","clinical_supervisor","auditor"].includes(session.role))return <ErrorNote title={tr("Access restricted","Acceso restringido")}/>;
  const q=await searchParams,filter=q.filter==="all"?"all":"unread";
  const date=(iso:string)=>new Date(iso).toLocaleString(es?"es-ES":"en-GB",{dateStyle:"medium",timeStyle:"short",timeZone:"UTC"})+" UTC";
  try{
    const caregivers=await api.caregivers(session.token);
    const selected=q.caregiver?caregivers.find(c=>c.id===q.caregiver):caregivers[0];
    const cursor:Record<string,string>=q.before_at&&q.before_id?{before_at:q.before_at,before_id:q.before_id}:{};
    const link=(id:string,mode:string,extra:Record<string,string>={})=>"/schedule-changes?"+new URLSearchParams({caregiver:id,filter:mode,...extra});
    const page=selected?await apiFetch<{items:Notice[];more:boolean}>(`/v1/caregivers/${selected.id}/schedule-changes?${new URLSearchParams({unread_only:String(filter==="unread"),...cursor})}`,{token:session.token}):null;
    const last=page?.items.at(-1);
    return <>
      <header className="page-header"><div><h1 className="page-title">{tr("Schedule change notices","Avisos de cambios de horario")}</h1><p className="page-subtitle">{tr("Caregiver acknowledgment register","Registro de lectura de cuidadores")}</p></div>{selected&&<a className="button button--secondary" href={link(selected.id,filter,cursor)}>{tr("Refresh register","Actualizar registro")}</a>}</header>
      <InfoNote title={tr("Follow up on unread changes","Seguimiento de cambios sin leer")} detail={tr("Issued does not mean received. Contact the caregiver directly when a change is urgent. Acknowledgment confirms reading, not acceptance of a new assignment.","Emitido no significa recibido. Contacte directamente al cuidador si el cambio es urgente. La lectura no confirma una nueva asignación.")}/>
      <Card title={tr("Choose caregiver","Seleccione cuidador")}>
        {caregivers.length?<form method="get" action="/schedule-changes" className="workforce-filter">
          <input type="hidden" name="filter" value={filter}/>
          <div className="field"><label className="field__label" htmlFor="notice-caregiver">{tr("Caregiver","Cuidador")}</label><select className="field__input" name="caregiver" id="notice-caregiver" defaultValue={selected?.id??""} required>
            {!selected&&<option value="">{tr("Select caregiver","Seleccione cuidador")}</option>}
            {caregivers.map(c=><option key={c.id} value={c.id}>{c.legal_name}</option>)}
          </select></div>
          <button className="button button--secondary" type="submit">{tr("View notices","Ver avisos")}</button>
        </form>:<EmptyState title={tr("No caregivers","No hay cuidadores")}/>}
      </Card>
      {selected&&session.role==="owner_admin"&&<Card title={tr("Historical records","Registros históricos")}><ScheduleNoticeBackfill key={selected.id} caregiver={selected.id} locale={locale}/></Card>}
      {selected&&page&&<Card title={selected.legal_name} subtitle={tr("Historical changes; up to 50 records per page.","Cambios históricos; hasta 50 registros por página.")}>
        <div className="suggestion__actions">
          <Link className={"button"+(filter==="unread"?"":" button--secondary")} aria-current={filter==="unread"?"page":undefined} href={link(selected.id,"unread")}>{tr("Unread","Sin leer")}</Link>
          <Link className={"button"+(filter==="all"?"":" button--secondary")} aria-current={filter==="all"?"page":undefined} href={link(selected.id,"all")}>{tr("All notices","Todos los avisos")}</Link>
        </div>
        {!page.items.length&&<EmptyState title={tr("No notices match this filter","No hay avisos para este filtro")}/>}
        {page.items.map(row=><div className="suggestion" key={row.notice_id} data-schedule-notice={row.notice_id}>
          <p><SeverityBadge severity={row.acknowledged_at||row.historical_only?"neutral":"warning"}>{row.historical_only?tr("Reconstructed history","Historial reconstruido"):row.acknowledged_at?tr("Acknowledged","Lectura confirmada"):tr("Not acknowledged","Lectura pendiente")}</SeverityBadge></p>
          <strong>{row.kind==="assignment_replaced"?tr("Caregiver replaced","Cuidador reemplazado"):tr("Assignment released","Asignación liberada")}</strong>
          <p>{date(row.scheduled_start)} – {date(row.scheduled_end)}</p>
          <p className="small">{row.historical_only?tr("Reconstructed","Reconstruido"):tr("Issued","Emitido")}: {date(row.issued_at)}</p>
          {row.original_change_at&&<p className="small">{tr("Original change","Cambio original")}: {date(row.original_change_at)}</p>}
          {row.historical_only&&<p className="small">{row.time_basis==="source_audit"?tr("Times from original audit","Horario de la auditoría original"):row.time_basis==="retained_visit"?tr("Times from retained visit; not a source snapshot","Horario de la visita conservada; no es una captura original"):tr("Time source not recorded","Fuente del horario no registrada")}</p>}
          {row.historical_only&&row.source_audit_id&&<p className="small muted" style={{overflowWrap:"anywhere"}}>{tr("Source audit","Auditoría original")}: {row.source_audit_id}</p>}
          {row.acknowledged_at&&<p className="small">{tr("Acknowledged","Lectura confirmada")}: {date(row.acknowledged_at)}</p>}
          <p className="small muted" style={{overflowWrap:"anywhere"}}>{tr("Original visit reference","Referencia original de visita")}: {row.visit_id}</p>
          {row.receipt_id&&<p className="small muted" style={{overflowWrap:"anywhere"}}>{tr("Receipt","Comprobante")}: {row.receipt_id}</p>}
        </div>)}
        <div className="suggestion__actions">
          {q.before_at&&<Link href={link(selected.id,filter)}>{tr("Newest notices","Avisos más recientes")}</Link>}
          {page.more&&last&&<Link href={link(selected.id,filter,{before_at:last.issued_at,before_id:last.notice_id})}>{tr("Older notices","Avisos anteriores")}</Link>}
        </div>
      </Card>}
    </>;
  }catch{return <ErrorNote title={tr("Could not load schedule change history","No se pudo cargar el historial de cambios")}/>;}
}
