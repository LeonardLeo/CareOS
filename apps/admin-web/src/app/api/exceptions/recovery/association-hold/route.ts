import { NextResponse } from "next/server";
import { api, type AssociationHoldDecision } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null,{status:401});
  const fail = () => new NextResponse(null,{status:409});
  try {
    const form = await request.formData();
    const id = String(form.get("case_id") ?? "");
    const holdId = String(form.get("hold_id") ?? "");
    if (!/^[a-f0-9-]{36}$/i.test(id) || form.get("ack") !== "yes") return fail();
    const rationale = String(form.get("rationale") ?? "").trim();
    if (holdId) await api.decideAssociationHold(session.token,id,{
      hold_id:holdId, outcome:String(form.get("outcome") ?? "") as AssociationHoldDecision["outcome"],
      rationale, review_only_acknowledged:true,
    });
    else await api.requestAssociationHold(session.token,id,{
      request_reference:String(form.get("request_reference") ?? ""), rationale, review_only_acknowledged:true,
    });
    return new NextResponse(null,{status:303,headers:{Location:`/exceptions/recovery/${id}`}});
  } catch {
    return fail();
  }
}
