import { useCallback, useEffect, useRef, useState } from "react";
import { api, type ScheduleChangePage } from "@/lib/api";
import type { Translator } from "@/lib/i18n";
import { queueOwner, readToken } from "@/lib/session";

export function ScheduleChanges({online,refreshSignal,t,locale}:{
  online:boolean;refreshSignal:number;t:Translator;locale:string;
}){
  const [data,setData]=useState<ScheduleChangePage|null>(null);
  const [stale,setStale]=useState(false);
  const [busy,setBusy]=useState<string|null>(null);
  const [error,setError]=useState(false);
  const sequence=useRef(0),active=useRef(false);
  const load=useCallback(async()=>{
    const token=readToken(),owner=queueOwner(token);
    if(!token||!owner||active.current)return;
    const revision=++sequence.current;
    try{
      const result=await api.scheduleChanges(token);
      if(revision===sequence.current&&owner===queueOwner()&&token===readToken()){
        setData(result);setStale(false);
      }
    }catch{
      if(revision===sequence.current&&owner===queueOwner()&&token===readToken())setStale(true);
    }
  },[]);
  useEffect(()=>{
    if(!online){++sequence.current;setStale(true);return;}
    void load();
    const refresh=()=>{if(document.visibilityState==="visible")void load();};
    const timer=window.setInterval(refresh,60000);
    document.addEventListener("visibilitychange",refresh);
    return()=>{++sequence.current;window.clearInterval(timer);document.removeEventListener("visibilitychange",refresh);};
  },[online,refreshSignal,load]);
  async function acknowledge(id:string){
    const token=readToken(),owner=queueOwner(token);
    if(!online||stale||!token||!owner||active.current)return;
    active.current=true;++sequence.current;setBusy(id);setError(false);
    try{
      const result=await api.acknowledgeScheduleChange(token,id);
      if(result.notice_id!==id||!result.receipt_id)throw new Error("Receipt missing");
      if(owner===queueOwner()&&token===readToken())setData(old=>old?{...old,items:old.items.filter(item=>item.notice_id!==id)}:old);
    }catch{if(owner===queueOwner()&&token===readToken())setError(true);}
    finally{
      active.current=false;
      if(owner===queueOwner()&&token===readToken()){setBusy(null);void load();}
    }
  }
  if(!data?.items.length&&!stale&&!error&&!data?.more)return null;
  const date=(iso:string)=>new Date(iso).toLocaleString(locale,{dateStyle:"medium",timeStyle:"short"});
  return <section aria-label={t("scheduleChanges")} className="stack" style={{marginBottom:"var(--space-4)"}}>
    <h2 className="page__title">{t("scheduleChanges")}</h2>
    {stale&&<div className="note note--queued" role="status">{t("scheduleChangeStale")}</div>}
    {data&&data.items.length>0&&<p className="page__sub">{t("scheduleChangeHelp")}</p>}
    {data?.items.map(item=><div className="card" key={item.notice_id}>
      <strong>{t(item.kind==="assignment_replaced"?"scheduleReplaced":"scheduleReleased")}</strong>
      <p>{date(item.scheduled_start)} – {date(item.scheduled_end)}</p>
      <p className="page__sub">{t("scheduleChangeRecorded",{time:date(item.issued_at)})}</p>
      <button className="action action--secondary" type="button" disabled={!online||stale||busy!==null} onClick={()=>void acknowledge(item.notice_id)}>{t(busy===item.notice_id?"scheduleChangeAckBusy":"scheduleChangeAck")}</button>
    </div>)}
    {data?.more&&<p className="page__sub">{t("scheduleChangeMore")}</p>}
    {error&&<div className="note note--queued" role="alert">{t("scheduleChangeAckFailed")}</div>}
    <button className="action action--secondary" type="button" disabled={!online||busy!==null} onClick={()=>void load()}>{t("scheduleChangeRefresh")}</button>
  </section>;
}
