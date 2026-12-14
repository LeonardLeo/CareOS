import Link from "next/link";
import { Card, EmptyState, ErrorNote, InfoNote, SeverityBadge } from "@/components/ui";
import { WebhookRecovery } from "@/components/WebhookRecovery";
import { WebhookSubscriptionControl } from "@/components/WebhookSubscriptionControl";
import { apiFetch } from "@/lib/api";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";
import { endpointLabel, recoveryFields, type Delivery, type Subscription } from "@/lib/webhooks";

export const dynamic="force-dynamic";
const statuses=["abandoned","failing","pending","delivered","all"] as const;
export default async function WebhookPage({searchParams}:{
  searchParams:Promise<{subscription?:string;status?:string;delivery?:string;before_at?:string;before_id?:string}>;
}){
  const session=await getSession();
  if(!session)return null;
  const locale=await getLocale(),es=locale==="es",tr=(en:string,sp:string)=>es?sp:en;
  if(!["owner_admin","auditor"].includes(session.role))return <ErrorNote title={tr("Access restricted","Acceso restringido")}/>;
  const q=await searchParams;
  const status=statuses.find(v=>v===q.status)??"abandoned";
  const labels:Record<string,string>={
    abandoned:tr("Exhausted","Agotadas"),failing:tr("Retrying","Reintentando"),
    pending:tr("Queued","En cola"),delivered:tr("Delivered","Entregadas"),
    all:tr("All","Todas"),active:tr("Active","Activa"),paused:tr("Paused","Pausada"),
    disabled:tr("Disabled","Desactivada"),
  };
  const fmt=new Intl.DateTimeFormat(es?"es-ES":"en-GB",{dateStyle:"medium",timeStyle:"short",timeZone:"UTC"});
  const when=(v:string|null)=>v?fmt.format(new Date(v))+" UTC":"—";
  try{
    const subscriptions=await apiFetch<Subscription[]>("/v1/webhooks",{token:session.token});
    const selected=q.subscription?subscriptions.find(s=>s.id===q.subscription):subscriptions[0];
    const link=(id:string,filter:string,extra:Record<string,string>={})=>"/webhooks?"+new URLSearchParams({subscription:id,status:filter,...extra});
    const exact=q.delivery;
    const cursor:Record<string,string>=q.before_at&&q.before_id?{before_at:q.before_at,before_id:q.before_id}:{};
    const params=new URLSearchParams(exact?{delivery_id:exact,limit:"1"}:{limit:"51",...(status==="all"?{}:{status}),...cursor});
    const fetched=selected?await apiFetch<Delivery[]>(`/v1/webhooks/${selected.id}/deliveries?${params}`,{token:session.token}):[];
    const rows=fetched.slice(0,50),last=rows.at(-1);
    const older=!exact&&fetched.length>50&&last?{before_at:last.created_at,before_id:last.id}:null;
    return <>
      <header className="page-header"><div><h1 className="page-title">{tr("Notification delivery","Entrega de notificaciones")}</h1><p className="page-subtitle">{tr("Integration monitoring and reviewed recovery","Supervisión de integraciones y recuperación revisada")}</p></div>{selected&&<a className="button button--secondary" href={link(selected.id,status,exact?{delivery:exact}:cursor)}>{tr("Reload current status","Recargar estado actual")}</a>}</header>
      <InfoNote title={tr("Delivery is at least once","Entrega al menos una vez")} detail={tr("A receiver must deduplicate using the original delivery ID. Recovery does not guarantee acceptance.","El receptor debe deduplicar con el ID original. La recuperación no garantiza la aceptación.")}/>
      <div className="webhook-operations">
      <Card title={tr("Subscriptions","Suscripciones")} subtitle={tr("Destination host only; credentials and URL parameters are not displayed.","Solo servidor de destino; no se muestran credenciales ni parámetros.")}>
        {!subscriptions.length&&<EmptyState title={tr("No subscriptions configured","No hay suscripciones configuradas")}/>}
        {subscriptions.map(sub=><div className="suggestion" key={sub.id} data-webhook-subscription={sub.id}>
          <Link href={link(sub.id,status)} aria-current={selected?.id===sub.id?"page":undefined} style={{overflowWrap:"anywhere"}}>{endpointLabel(sub.url)}</Link>
          <p><SeverityBadge severity={sub.status==="active"?"neutral":"warning"}>{labels[sub.status]??sub.status}</SeverityBadge> · {sub.events.length} {tr("events","eventos")}</p>
          <p className="small muted">{tr("Consecutive failures","Fallos consecutivos")}: {sub.consecutive_failures} · {tr("Last success","Último éxito")}: {when(sub.last_success_at)}</p>
          {selected?.id===sub.id&&session.role==="owner_admin"&&<WebhookSubscriptionControl key={sub.id+sub.status+sub.consecutive_failures} id={sub.id} status={sub.status} failures={sub.consecutive_failures} locale={locale}/>}
        </div>)}
      </Card>
      {selected&&<Card title={exact?tr("Selected delivery","Entrega seleccionada"):tr("Delivery history","Historial de entregas")} subtitle={exact?tr("Current status of this exact delivery, not a historical snapshot.","Estado actual de esta entrega, no una instantánea histórica."):tr("Up to 50 records per page, newest first. Status can change while browsing.","Hasta 50 registros por página, los más recientes primero. El estado puede cambiar.")}>
        <div className="suggestion__actions">{statuses.map(v=><Link className={"button button--small"+(!exact&&status===v?"":" button--secondary")} aria-current={!exact&&v===status?"page":undefined} key={v} href={link(selected.id,v)}>{labels[v]}</Link>)}</div>
        {exact&&<Link href={link(selected.id,"all")}>{tr("Return to delivery history","Volver al historial de entregas")}</Link>}
        {!rows.length&&<EmptyState title={exact?tr("Delivery not found in this subscription","Entrega no encontrada en esta suscripción"):tr("No deliveries match this filter","No hay entregas para este filtro")}/>}
        {rows.map(row=><div className="suggestion" key={row.id} data-webhook-delivery={row.id}>
          <p><SeverityBadge severity={row.status==="abandoned"||row.status==="failing"?"warning":"neutral"}>{labels[row.status]}</SeverityBadge></p>
          <strong style={{overflowWrap:"anywhere"}}>{row.event}</strong>
          <p className="small muted" style={{overflowWrap:"anywhere"}}>{row.id}</p>
          <p>{tr("Current cycle attempts","Intentos del ciclo actual")}: {row.attempts} · HTTP {row.last_response_status??"—"}</p>
          <p className="small">{tr("Last attempt","Último intento")}: {when(row.last_attempt_at)}</p>
          <p className="small">{tr("Next attempt","Próximo intento")}: {when(row.next_attempt_at)}</p>
          <WebhookRecovery key={[row.id,row.status,row.attempts,row.recovery_blocked,row.recovery_receipt?.receipt_id].join(":")} delivery={recoveryFields(row)} locale={locale} canWrite={session.role==="owner_admin"}/>
        </div>)}
        {!exact&&<div className="suggestion__actions">
          {q.before_at&&<Link className="button button--secondary" href={link(selected.id,status)}>{tr("Newest deliveries","Entregas más recientes")}</Link>}
          {older&&<Link className="button button--secondary" href={link(selected.id,status,older)}>{tr("Older deliveries","Entregas anteriores")}</Link>}
        </div>}
      </Card>}
      </div>
    </>;
  }catch{return <ErrorNote title={tr("Could not load notification operations","No se pudieron cargar las notificaciones")}/>;}
}
