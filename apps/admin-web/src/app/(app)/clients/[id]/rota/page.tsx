import Link from "next/link";
import { Card, ErrorNote, InfoNote, SeverityBadge } from "@/components/ui";
import { ApiError, api, type GenerationState } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";
import { addCalendarDays, planDate } from "@/lib/plan-calendar";

export const dynamic = "force-dynamic";

const labels = {
  new:"rotaNew",existing:"rotaExisting",cancelled:"rotaCancelled",
  duration_changed:"rotaDurationChanged",conflict:"rotaConflict",
} as const;
const states:GenerationState[] = ["conflict","duration_changed","cancelled","new","existing"];

export default async function RotaReview({params,searchParams}:{
  params:Promise<{id:string}>;
  searchParams:Promise<{plan?:string;window_start?:string;window_end?:string;duration_minutes?:string;error?:string}>;
}) {
  const session = await getSession();
  if (!session) return null;
  const locale = await getLocale();
  const t = translatorFor(locale);
  const {id} = await params;
  const q = await searchParams;
  const root = `/clients/${id}/rota`;
  const duration = q.duration_minutes ?? "60";
  try {
    const [client,plans] = await Promise.all([api.client(session.token,id),api.carePlans(session.token,id)]);
    const plan = plans.find(p=>p.id===q.plan) ?? (!q.plan?plans[0]:undefined);
    const zone = String(plan?.visit_frequency_rule?.timezone ?? "UTC");
    const today = planDate(new Date(),zone), next = addCalendarDays(today,7);
    const start = q.window_start ?? today, end = q.window_end ?? next;
    const time = new Intl.DateTimeFormat(locale==="es"?"es-ES":"en-GB",{year:"numeric",month:"short",day:"numeric",hour:"numeric",minute:"2-digit",timeZone:zone,timeZoneName:"short"});
    const fmt = (value:string) => time.format(new Date(value));
    const canGenerate = ["owner_admin","scheduler"].includes(session.role);
    let preview = null;
    let error = "";
    if (plan) {
      try { preview = await api.generationPreview(session.token,plan.id,start,end,duration); }
      catch (e) { error = e instanceof ApiError ? e.message : t("rotaError"); }
    }
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("rotaTitle")}</h1><p className="page-subtitle">{client.legal_name} · {t("rotaSubtitle")} · {zone}</p></div>
        <div className="suggestion__actions">
          {plan && <Link className="button" href={`${root}/assignments?${new URLSearchParams({plan:plan.id,window_start:start,window_end:end})}`}>{t("assignmentTemplateLink")}</Link>}
          {plan && <Link className="button button--secondary" href={`${root}/edit?${new URLSearchParams({plan:plan.id,window_start:start,window_end:end})}`}>{locale==="es"?"Editar visitas por lote":"Bulk edit visits"}</Link>}
          <Link className="button button--secondary" href={`/clients/${id}`}>{t("rotaBack")}</Link>
        </div>
      </header>
      {q.error && <ErrorNote title={t("rotaPreviewChanged")} detail={q.error}/>}
      <Card title={t("rotaParameters")}>
        <form method="get" action={root} className="stack">
          <label className="field__label" htmlFor="rota-plan">{t("rotaSelectPlan")}</label>
          <select className="field__input" id="rota-plan" name="plan" defaultValue={plan?.id??""} required><option value="">—</option>{plans.map(p=><option key={p.id} value={p.id}>{p.effective_start} · {p.default_service_type_code??"—"} · {String(p.visit_frequency_rule?.rrule??"—")}</option>)}</select>
          <div className="rota-fields">
            <div><label className="field__label" htmlFor="rota-from">{t("from")}</label><input id="rota-from" name="window_start" type="date" defaultValue={start} required className="field__input"/></div>
            <div><label className="field__label" htmlFor="rota-to">{t("to")}</label><input id="rota-to" name="window_end" type="date" defaultValue={end} required className="field__input"/></div>
            <div><label className="field__label" htmlFor="rota-duration">{t("visitLengthMinutes")}</label><input id="rota-duration" name="duration_minutes" type="number" min="1" max="1440" defaultValue={duration} required className="field__input"/></div>
          </div>
          <button className="button button--secondary" type="submit">{t("rotaRefresh")}</button>
        </form>
        {plan && <p className="small muted" style={{overflowWrap:"anywhere"}}>{String(plan.visit_frequency_rule?.rrule??"—")} · {plan.effective_start} – {plan.effective_end??"—"}</p>}
      </Card>
      {error && <ErrorNote title={t("rotaError")} detail={error}/>}
      {preview && <>
        <div className="rota-metrics" aria-label={t("rotaReviewStatus")}>
          {(["new","existing","cancelled","duration_changed","conflict"] as GenerationState[]).map(state=><div key={state} className="rota-metric" data-rota-state={state} data-active={Boolean(preview.counts[state])}>
            <span className="small muted">{t(labels[state])}</span><strong>{preview.counts[state]??0}</strong>
          </div>)}
        </div>
        <Card title={t("rotaReviewStatus")}>
          {preview.blockers.length>0 && <><InfoNote title={t("rotaBlocked")}/><ul>{preview.blockers.map(code=><li key={code}>{t(code==="unknown_service_code"?"rotaUnknownCode":code==="overlapping_occurrences"?"rotaOverlap":"rotaUnknownBlocker")}</li>)}</ul></>}
          <p className="small muted">{t("rotaPreserve")}</p><p className="small muted">{t("rotaScope")}</p>
          {preview.items.length===0 && <p>{t("rotaNoOccurrences")}</p>}
          {states.map(state=>{
            const entries=preview.items.filter(item=>item.state===state);
            if (!entries.length) return null;
            return <details key={state} className="rota-group" open={state==="conflict"||state==="duration_changed"||state==="cancelled"||state==="new"}>
              <summary><span>{t(labels[state])}</span><strong>{entries.length}</strong></summary>
              <div className="rota-occurrences">
                {entries.map(item=><div key={item.start} className="rota-occurrence">
                  <div><strong>{fmt(item.start)}</strong><p className="small muted">{fmt(item.end)}</p></div>
                  <SeverityBadge severity={state==="conflict"||state==="duration_changed"?"warning":"neutral"}>{t(labels[state])}</SeverityBadge>
                  {item.existing_status && <p className="small muted">{t("rotaRecordedStatus")}: {item.existing_status}</p>}
                  {state==="duration_changed" && item.existing_end && <p className="small">{t("rotaRecordedEnd")}: {fmt(item.existing_end)}</p>}
                  {item.overlap_count>0 && <p className="small">{t("rotaOverlapCount")}: {item.overlap_count}</p>}
                  {item.planned_overlap && <p className="small">{t("rotaPlannedOverlap")}</p>}
                </div>)}
              </div>
            </details>;
          })}
        </Card>
        <Card title={t("rotaConfirm")}>
          {preview.blockers.length>0 ? <InfoNote title={t("rotaBlocked")}/> : !preview.counts.new ? <p>{t("rotaNoNew")}</p> : !canGenerate ? <p>{t("rotaReadOnly")}</p> : <form method="post" action="/api/care-plans/generate" className="stack">
            <input type="hidden" name="client_id" value={id}/>
            <input type="hidden" name="care_plan_id" value={preview.care_plan_id}/>
            <input type="hidden" name="window_start" value={preview.window_start}/>
            <input type="hidden" name="window_end" value={preview.window_end}/>
            <input type="hidden" name="duration_minutes" value={preview.duration_minutes}/>
            <input type="hidden" name="preview_token" value={preview.snapshot_token}/>
            <label className="handover-confirmation"><input type="checkbox" name="ack" value="yes" required/><span>{t("rotaConfirmAck")}</span></label>
            <button type="submit" className="button">{t("rotaConfirm")} ({preview.counts.new})</button>
          </form>}
        </Card>
      </>}
    </>;
  } catch {
    return <ErrorNote title={t("rotaError")}/>;
  }
}
