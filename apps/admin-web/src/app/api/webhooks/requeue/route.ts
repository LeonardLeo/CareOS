import { NextResponse } from "next/server";
import { ApiError, apiFetch } from "@/lib/api";
import { getSession } from "@/lib/session";

const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export async function POST(request:Request) {
  const headers={"Cache-Control":"no-store"};
  const fail=(status:number)=>NextResponse.json({status},{status,headers});
  const session=await getSession();
  if(!session)return fail(401);
  if(session.role!=="owner_admin")return fail(403);
  const site=request.headers.get("sec-fetch-site");
  if((site!==null&&site!=="same-origin")||
     !request.headers.get("content-type")?.startsWith("application/json"))return fail(403);
  try{
    const raw=await request.text();
    if(raw.length>4096)return fail(413);
    const {subscription,delivery,payload}=JSON.parse(raw);
    if(typeof subscription!=="string"||!uuid.test(subscription)||
       typeof delivery!=="string"||!uuid.test(delivery)||!payload||typeof payload!=="object")
      return fail(400);
    const result=await apiFetch(`/v1/webhooks/${subscription}/deliveries/${delivery}/requeue`,{
      token:session.token,method:"POST",body:payload,
    });
    return NextResponse.json(result,{status:201,headers});
  }catch(e){return fail(e instanceof ApiError?e.status:400);}
}
