import { NextResponse } from "next/server";
import { api } from "@/lib/api";
import { getSession } from "@/lib/session";
export async function POST(request:Request) {
  const session=await getSession();
  if(!session)return new NextResponse(null,{status:401});
  const fail=()=>new NextResponse(null,{status:409});
  try {
    const form=await request.formData();
    const id=String(form.get("client_id")??""),plan=String(form.get("care_plan_id")??"");
    if(![id,plan].every(value=>/^[a-f0-9-]{36}$/i.test(value)))return fail();
    const plans=await api.carePlans(session.token,id);
    if(!plans.some(p=>p.id===plan))return fail();
    const query=new URLSearchParams({plan,window_start:String(form.get("window_start")??""),window_end:String(form.get("window_end")??"")});
    const rules=Array.from({length:7},(_,weekday)=>({weekday,caregiver_id:String(form.get("weekday_"+weekday)??"")})).filter(r=>r.caregiver_id);
    const result=await api.saveRotaTemplate(session.token,plan,{
      request_reference:String(form.get("request_reference")??""),expected_version:Number(form.get("expected_version")),
      effective_start:String(form.get("effective_start")??""),effective_end:String(form.get("effective_end")??""),
      rationale:String(form.get("rationale")??"").trim(),rules,
    });
    query.set("version",String(result.version));
    return new NextResponse(null,{status:303,headers:{Location:`/clients/${id}/rota/assignments?${query}`}});
  }catch{return fail();}
}
