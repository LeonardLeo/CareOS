import { NextResponse } from "next/server";
import { api } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null,{status:401});
  const fail = () => new NextResponse(null,{status:409});
  try {
    const form = await request.formData();
    const id = String(form.get("case_id") ?? "");
    if (!/^[a-f0-9-]{36}$/i.test(id) || form.get("ack") !== "yes") return fail();
    await api.observeRecoveryDigest(session.token,id,{
      observation_reference:String(form.get("observation_reference") ?? ""),
      artifact_reference:String(form.get("artifact_reference") ?? ""),
      custody_sequence:Number(form.get("custody_sequence")),
      observed_sha256:String(form.get("observed_sha256") ?? "").trim(),
      rationale:String(form.get("rationale") ?? "").trim(),
      unverified_acknowledged:true,
    });
    return new NextResponse(null,{status:303,headers:{Location:`/exceptions/recovery/${id}`}});
  } catch {
    return fail();
  }
}
