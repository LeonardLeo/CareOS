import { NextResponse } from "next/server";
import { api, type CorrectionDecision } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null, { status: 401 });
  const fail = () => new NextResponse(null, { status: 409 });
  try {
    const form = await request.formData();
    const id = String(form.get("case_id") ?? "");
    if (!/^[a-f0-9-]{36}$/i.test(id) || form.get("review_only_acknowledged") !== "yes") return fail();
    const result = await api.decideCorrection(session.token, id, {
      outcome: String(form.get("outcome") ?? "") as CorrectionDecision["outcome"],
      note: String(form.get("note") ?? "").trim(),
      review_only_acknowledged: true,
    });
    return new NextResponse(null, { status: 303, headers: { Location: `/exceptions/correction/${result.case_id}` } });
  } catch {
    return fail();
  }
}
