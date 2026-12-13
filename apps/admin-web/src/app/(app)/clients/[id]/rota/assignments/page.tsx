import { randomUUID } from "node:crypto";
import Link from "next/link";
import { Card, ErrorNote, InfoNote, SeverityBadge } from "@/components/ui";
import { RecoveryForm } from "@/components/RecoveryForm";
import { api, ApiError, type RotaAssignmentState } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";
import { addCalendarDays, planDate } from "@/lib/plan-calendar";

export const dynamic = "force-dynamic";

const weekdays=["assignmentMonday","assignmentTuesday","assignmentWednesday","assignmentThursday","assignmentFriday","assignmentSaturday","assignmentSunday"] as const;
const states={
  eligible:"assignmentTemplateEligible",preserved:"assignmentTemplatePreserved",outside_template:"assignmentTemplateOutside",
  no_rule:"assignmentTemplateNoRule",past:"assignmentTemplatePast",unknown_availability:"assignmentTemplateUnknown",
  unavailable:"assignmentTemplateUnavailable",compliance_blocked:"assignmentTemplateCompliance",
  overlapping_visit:"assignmentTemplateOverlap",batch_overlap:"assignmentTemplateBatchOverlap",client_overlap:"assignmentTemplateClientOverlap",
  missing_caregiver:"assignmentTemplateMissing",recorded_evv:"assignmentTemplateEVV",
} as const;
export default async function RecurringAssignments({params,searchParams}:{
  params:Promise<{id:string}>;
  searchParams:Promise<{plan?:string;window_start?:string;window_end?:string;version?:string;assigned?:string;before?:string;history?:string;batch?:string}>;
}) {
  const session=await getSession();
  if(!session) return null;
  const locale=await getLocale(), t=translatorFor(locale);
  const {id}=await params, q=await searchParams;
  const root=`/clients/${id}/rota/assignments`;
  const canWrite=["owner_admin","scheduler"].includes(session.role);
  try {
    const [client,plans,caregivers]=await Promise.all([api.client(session.token,id),api.carePlans(session.token,id),api.caregivers(session.token)]);
    const plan=plans.find(p=>p.id===q.plan)??(!q.plan?plans[0]:undefined);
    if(!plan)return <ErrorNote title={t("rotaSelectPlan")}/>;
    const zone=String(plan.visit_frequency_rule?.timezone??"UTC");
    const today=planDate(new Date(),zone), next=addCalendarDays(today,7);
    const start=q.window_start??today,end=q.window_end??next;
    const time=new Intl.DateTimeFormat(locale==="es"?"es-ES":"en-GB",{year:"numeric",month:"short",day:"numeric",hour:"numeric",minute:"2-digit",timeZone:zone,timeZoneName:"short"});
    const fmt=(v:string)=>time.format(new Date(v));
    const names=new Map(caregivers.map(c=>[c.id,c.legal_name]));
    const name=(value:string|null)=>value?(names.get(value)??value):t("assignmentTemplateBlank");
    const current=await api.rotaTemplate(session.token,plan.id);
    const query=new URLSearchParams({plan:plan.id,window_start:start,window_end:end});
    const here=root+"?"+query;
    const historical=q.history==="1"?await api.rotaTemplateHistory(session.token,plan.id,q.before):null;
    const batches=q.history==="batches"?await api.rotaAssignmentBatches(session.token,plan.id,q.before):null;
    const receipt=q.history==="batches"&&q.batch?await api.rotaAssignmentBatch(session.token,plan.id,q.batch):null;
    if(historical||batches){
      return <>
        <header className="page-header"><div><h1 className="page-title">{t(historical?"assignmentTemplateHistory":"assignmentBatchHistory")}</h1><p className="page-subtitle">{client.legal_name}</p></div><Link className="button button--secondary" href={here}>{t("assignmentBatchBack")}</Link></header>
        <div className="suggestion__actions"><Link className="button button--secondary" href={here+"&history=1"} aria-current={historical?"page":undefined}>{t("assignmentTemplateHistory")}</Link><Link className="button button--secondary" href={here+"&history=batches"} aria-current={batches?"page":undefined}>{t("assignmentBatchHistory")}</Link></div>
        {historical&&<Card title={t("assignmentTemplateHistory")}>
          {historical.items.map(item=><div className="suggestion" key={item.template_id}>
            <div className="suggestion__head"><strong>{t("assignmentTemplateVersion")} {item.version}</strong><span className="small muted">{fmt(item.recorded_at)}</span></div>
            <p className="small muted">{item.template.effective_start} – {item.template.effective_end}</p>
            <p style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{item.template.rationale}</p>
            <p className="small muted" style={{overflowWrap:"anywhere"}}>{item.recorded_by_user_id}</p>
            <dl className="assignment-summary">{item.template.rules.map(rule=><div key={rule.weekday}><dt>{t(weekdays[rule.weekday] ?? "assignmentTemplateNoRule")}</dt><dd>{name(rule.caregiver_id)}</dd></div>)}</dl>
          </div>)}
          <div className="suggestion__actions">{q.before&&<Link className="button button--secondary" href={here+"&history=1"}>{t("reconciliationNewestDecisions")}</Link>}{historical.next_before_version&&<Link className="button button--secondary" href={here+"&history=1&before="+historical.next_before_version}>{t("reconciliationEarlierDecisions")}</Link>}</div>
        </Card>}
        {batches&&<Card title={t("assignmentBatchHistory")}>
          {!batches.items.length&&<p>{t("assignmentBatchNone")}</p>}
          {batches.items.map(item=><div className="suggestion" key={item.batch_id}><div className="suggestion__head"><strong>#{item.sequence} · {t("assignmentTemplateVersion")} {item.template_version}</strong><span className="small muted">{fmt(item.recorded_at)}</span></div><p>{t("assignmentTemplateApplied")}: {item.assigned_visit_ids.length} · {t("assignmentTemplateSkipped")}: {item.skipped_count}</p><Link href={here+"&history=batches&batch="+item.batch_id}>{t("assignmentBatchOpen")}</Link></div>)}
          <div className="suggestion__actions">{q.before&&<Link className="button button--secondary" href={here+"&history=batches"}>{t("reconciliationNewestDecisions")}</Link>}{batches.next_before_sequence&&<Link className="button button--secondary" href={here+"&history=batches&before="+batches.next_before_sequence}>{t("reconciliationEarlierDecisions")}</Link>}</div>
        </Card>}
        {receipt&&<Card title={t("assignmentBatchReceipt")}><p className="small muted">{t("assignmentBatchHistorical")}</p><p>{t("assignmentBatchRecorded")} #{receipt.sequence} · {fmt(receipt.recorded_at)}</p><p className="small muted" style={{overflowWrap:"anywhere"}}>{receipt.recorded_by_user_id}</p><div className="rota-occurrences">{receipt.snapshot.items.map(item=><div className="rota-occurrence" key={item.visit_id}><div><strong>{fmt(item.start)}</strong><p className="small muted">{fmt(item.end)}</p></div><SeverityBadge severity={item.state==="eligible"||item.state==="preserved"?"neutral":"warning"}>{t(states[item.state])}</SeverityBadge><p className="small">{t("assignmentTemplatePreferred")}: {name(item.caregiver_id)}</p>{item.actual_caregiver_id&&<p className="small">{t("assignmentTemplateActual")}: {name(item.actual_caregiver_id)}</p>}{item.reason&&<p className="small muted">{item.reason}</p>}</div>)}</div></Card>}
      </>;
    }
    let preview=null,error="";
    if(current) {
      try {preview=await api.rotaAssignmentPreview(session.token,plan.id,start,end);}
      catch(e){error=e instanceof ApiError?e.message:t("assignmentTemplateError");}
    }
    const eligible=preview?.counts.eligible??0, skipped=(preview?.items.length??0)-eligible;
    const savedStart=current?.template.effective_start??(today>plan.effective_start?today:plan.effective_start);
    const savedEnd=current?.template.effective_end??(plan.effective_end&&plan.effective_end<next?plan.effective_end:next);
    const preference=new Map(current?.template.rules.map(r=>[r.weekday,r.caregiver_id])??[]);
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("assignmentTemplateTitle")}</h1><p className="page-subtitle">{client.legal_name} · {t("assignmentTemplateIntro")} · {zone}</p></div>
        <Link className="button button--secondary" href={`/clients/${id}/rota?${query}`}>{t("assignmentTemplateBack")}</Link>
      </header>
      {q.version&&/^\d+$/.test(q.version)&&<div role="status" className="notice"><SeverityBadge severity="good">{t("assignmentTemplateSaved")}</SeverityBadge><span>{t("assignmentTemplateVersion")} {q.version}</span></div>}
      {q.assigned&&/^\d+$/.test(q.assigned)&&<div role="status" className="notice"><span>{t("assignmentTemplateApplied")}: {q.assigned}</span>{q.batch&&<Link href={here+"&history=batches&batch="+encodeURIComponent(q.batch)}>{t("assignmentBatchOpen")}</Link>}</div>}
      <Card title={t("assignmentTemplateEdit")}>
        <div className="suggestion__actions">
          <SeverityBadge severity="neutral">{current?t("assignmentTemplateVersion")+" "+current.version:t("assignmentTemplateNone")}</SeverityBadge>
          {current&&<Link className="button button--secondary" href={here+"&history=1"}>{t("assignmentTemplateHistory")}</Link>}
          {current&&<Link className="button button--secondary" href={here+"&history=batches"}>{t("assignmentBatchHistory")}</Link>}
        </div>
        <p className="small muted">{t("assignmentTemplateHistoryNotice")}</p>
        {canWrite?<details className="stack" open={!current}>
          <summary>{t("assignmentTemplateEdit")}</summary>
          <RecoveryForm action="/api/care-plans/rota-template" destination="rota" errorMessage={t("assignmentTemplateError")} busyMessage={t("recoverySubmitting")}>
            <input type="hidden" name="client_id" value={id}/><input type="hidden" name="care_plan_id" value={plan.id}/>
            <input type="hidden" name="request_reference" value={randomUUID()}/><input type="hidden" name="expected_version" value={current?.version??0}/>
            <input type="hidden" name="window_start" value={start}/><input type="hidden" name="window_end" value={end}/>
            <div className="rota-fields">
              <div><label className="field__label" htmlFor="template-start">{t("from")} ({zone})</label><input className="field__input" name="effective_start" id="template-start" type="date" required defaultValue={savedStart} min={plan.effective_start} max={plan.effective_end??undefined}/></div>
              <div><label className="field__label" htmlFor="template-end">{t("to")} ({zone})</label><input className="field__input" name="effective_end" id="template-end" type="date" required defaultValue={savedEnd} min={plan.effective_start} max={plan.effective_end??undefined}/></div>
            </div>
            <div className="rota-weekly">
              {weekdays.map((day,index)=><div className="rota-weekday" key={day}><label className="field__label" htmlFor={"weekday-"+index}>{t(day)}</label><select id={"weekday-"+index} name={"weekday_"+index} className="field__input" defaultValue={preference.get(index)??""}><option value="">{t("assignmentTemplateBlank")}</option>{caregivers.map(c=><option key={c.id} value={c.id}>{c.legal_name} · {c.employment_status}</option>)}</select></div>)}
            </div>
            <label className="field__label" htmlFor="template-reason">{t("assignmentTemplateRationale")}</label>
            <textarea className="field__input" id="template-reason" name="rationale" required rows={3} maxLength={1000}/>
            <button className="button" type="submit">{t("assignmentTemplateSave")}</button>
          </RecoveryForm>
        </details>:<p className="small muted">{t("rotaReadOnly")}</p>}
        {current&&<details className="stack"><summary>{t("assignmentTemplateSummary")} · {current.template.effective_start} – {current.template.effective_end}</summary><div className="rota-weekly-summary">
          {weekdays.map((day,index)=><div key={day}><span className="small muted">{t(day)}</span><strong>{name(preference.get(index)??null)}</strong></div>)}
        </div></details>}
      </Card>
      {current&&<Card title={t("assignmentTemplateReview")}>
        <p className="small muted">{t("assignmentTemplateScope")}</p>
        <p className="small muted">{t("assignmentTemplateWindowLimit")}</p>
        <form method="get" action={root} className="stack">
          <input type="hidden" name="plan" value={plan.id}/>
          <div className="rota-fields"><div><label className="field__label" htmlFor="assignment-from">{t("from")}</label><input type="date" name="window_start" id="assignment-from" required defaultValue={start} className="field__input"/></div><div><label className="field__label" htmlFor="assignment-to">{t("to")}</label><input type="date" name="window_end" id="assignment-to" required defaultValue={end} className="field__input"/></div></div>
          <button className="button button--secondary" type="submit">{t("assignmentTemplatePreview")}</button>
        </form>
        {error&&<ErrorNote title={t("assignmentTemplateError")} detail={error}/>}
      </Card>}
      {preview&&<>
        <div className="rota-metrics rota-assignment-metrics"><div className="rota-metric" data-assignment-count="eligible"><span className="small muted">{t("assignmentTemplateEligible")}</span><strong>{eligible}</strong></div><div className="rota-metric" data-assignment-count="skipped"><span className="small muted">{t("assignmentTemplateSkipped")}</span><strong>{skipped}</strong></div><div className="rota-metric"><span className="small muted">{t("assignmentTemplateVersion")}</span><strong>{preview.template_version}</strong></div></div>
        <Card title={t("assignmentTemplateReview")}>
          {!preview.items.length&&<InfoNote title={t("assignmentTemplateNoVisits")}/>}
          {(Object.keys(states) as RotaAssignmentState[]).map(state=>{
            const items=preview!.items.filter(i=>i.state===state);
            if(!items.length)return null;
            return <details className="rota-group" key={state} open={state!=="preserved"}><summary><span>{t(states[state])}</span><strong>{items.length}</strong></summary><div className="rota-occurrences">{items.map(item=><div className="rota-occurrence" key={item.visit_id} data-assignment-state={state}>
              <div><strong>{fmt(item.start)}</strong><p className="small muted">{fmt(item.end)}</p></div>
              <SeverityBadge severity={state==="eligible"||state==="preserved"?"neutral":"warning"}>{t(states[state])}</SeverityBadge>
              <p className="small">{t("assignmentTemplatePreferred")}: {name(item.caregiver_id)}</p>
              {item.actual_caregiver_id&&<p className="small">{t("assignmentTemplateActual")}: {name(item.actual_caregiver_id)}</p>}
              {item.reason&&<p className="small muted">{item.reason}</p>}
              {item.conflicting_visit_id&&<p className="small muted" style={{overflowWrap:"anywhere"}}>{item.conflicting_visit_id}</p>}
            </div>)}</div></details>;
          })}
        </Card>
        <Card title={t("assignmentTemplateApply")}>
          {!eligible?<InfoNote title={t("assignmentTemplateNoEligible")}/>:!canWrite?<p>{t("rotaReadOnly")}</p>:<RecoveryForm action="/api/care-plans/rota-assignment" destination="rota" errorMessage={t("assignmentTemplateError")} busyMessage={t("recoverySubmitting")}>
            <input type="hidden" name="client_id" value={id}/><input type="hidden" name="care_plan_id" value={plan.id}/>
            <input type="hidden" name="request_reference" value={randomUUID()}/><input type="hidden" name="snapshot_token" value={preview.snapshot_token}/>
            <input type="hidden" name="window_start" value={preview.window_start}/><input type="hidden" name="window_end" value={preview.window_end}/>
            <label className="handover-confirmation"><input type="checkbox" name="ack" value="yes" required/><span>{t("assignmentTemplateAck")}</span></label>
            <button className="button" type="submit">{t("assignmentTemplateApply")} ({eligible})</button>
          </RecoveryForm>}
        </Card>
      </>}
    </>;
  }catch{return <ErrorNote title={t("assignmentTemplateError")}/>;}
}
