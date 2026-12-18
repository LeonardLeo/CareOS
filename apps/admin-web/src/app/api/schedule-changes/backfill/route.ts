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
    const {caregiver,start,end,expected_token}=JSON.parse(raw);
    if(typeof caregiver!=="string"||!uuid.test(caregiver)||
       typeof start!=="string"||typeof end!=="string"||
       (expected_token!==undefined&&(typeof expected_token!=="string"||!/^[a-f0-9]{64}$/.test(expected_token))))
      return fail(400);
    const result=await apiFetch(`/v1/caregivers/${caregiver}/schedule-changes/backfill`,{
      token:session.token,method:"POST",body:{start,end,...(expected_token?{expected_token}:{})},
    });
    return NextResponse.json(result,{headers});
  }catch(e){return fail(e instanceof ApiError?e.status:400);}
}
