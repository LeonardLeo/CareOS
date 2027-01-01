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
    if(raw.length>2048)return fail(413);
    const {subscription,status,expected_status,expected_consecutive_failures}=JSON.parse(raw);
    if(typeof subscription!=="string"||!uuid.test(subscription)||
       !["active","paused"].includes(status)||!["active","paused","disabled"].includes(expected_status)||
       !Number.isSafeInteger(expected_consecutive_failures)||expected_consecutive_failures<0)
      return fail(400);
    const result=await apiFetch<{status:string;consecutive_failures:number}>(`/v1/webhooks/${subscription}`,{
      token:session.token,method:"PATCH",body:{status,expected_status,expected_consecutive_failures},
    });
    return NextResponse.json({status:result.status,consecutive_failures:result.consecutive_failures},{headers});
  }catch(e){return fail(e instanceof ApiError?e.status:400);}
}
