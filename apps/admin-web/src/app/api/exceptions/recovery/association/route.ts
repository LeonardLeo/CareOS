import { NextResponse } from "next/server";
import { api, type RecoveryAssociationDecision } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null,{status:401});
  const fail = () => new NextResponse(null,{status:409});
  try {
    const form = await request.formData();
    const id = String(form.get("case_id") ?? "");
    const requestId = String(form.get("request_id") ?? "");
    if (!/^[a-f0-9-]{36}$/i.test(id) || form.get("ack") !== "yes") return fail();
    const rationale = String(form.get("rationale") ?? "").trim();
    if (requestId) {
      await api.decideRecoveryAssociation(session.token,id,{
        request_id:requestId,
        outcome:String(form.get("outcome") ?? "") as RecoveryAssociationDecision["outcome"],
        rationale, unverified_acknowledged:true,
      });
    } else {
      await api.requestRecoveryAssociation(session.token,id,{
        request_reference:String(form.get("request_reference") ?? ""),
        visit_id:String(form.get("visit_id") ?? "").trim(),
        rationale, unverified_acknowledged:true,
      });
    }
    return new NextResponse(null,{status:303,headers:{Location:`/exceptions/recovery/${id}`}});
  } catch {
    return fail();
  }
}
