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
    if(form.get("ack")!=="yes")return fail();
    const result=await api.applyRotaAssignment(session.token,plan,{
      request_reference:String(form.get("request_reference")??""),snapshot_token:String(form.get("snapshot_token")??""),
      window_start:query.get("window_start")??"",window_end:query.get("window_end")??"",acknowledge_unfilled_exceptions:true,
    });
    query.set("assigned",String(result.assigned_visit_ids.length));
    query.set("batch",result.batch_id);
    return new NextResponse(null,{status:303,headers:{Location:`/clients/${id}/rota/assignments?${query}`}});
  }catch{return fail();}
}
