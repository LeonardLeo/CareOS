import { NextResponse } from "next/server";
import { ApiError, apiFetch } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request:Request) {
  const headers={"Cache-Control":"no-store"};
  const error=(status:number,message:string)=>NextResponse.json({message},{status,headers});
  const session=await getSession();
  if(!session)return error(401,"Authentication required.");
  const site=request.headers.get("sec-fetch-site");
  if((site!==null&&site!=="same-origin") ||
      !request.headers.get("content-type")?.startsWith("application/json"))
    return error(403,"Same-origin JSON request required.");
  try {
    const raw=await request.text();
    if(raw.length>64000)return error(413,"Request too large.");
    const {plan,operation,payload}=JSON.parse(raw);
    if(typeof plan!=="string"||!/^[a-f0-9-]{36}$/i.test(plan)||
       !["preview","apply"].includes(operation)||!payload||typeof payload!=="object")
      return error(400,"Invalid edit request.");
    const result=await apiFetch(`/v1/care-plans/${plan}/rota-edit-${operation}`,{
      token:session.token,method:"POST",body:payload,
    });
    return NextResponse.json(result,{status:operation==="apply"?201:200,headers});
  }catch(e){
    return e instanceof ApiError?error(e.status,e.message):error(400,"Could not process edit.");
  }
}
