import { NextResponse } from "next/server";
import { api } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null, { status: 401 });
  const fail = () => new NextResponse(null, { status: 409 });
  try {
    const form = await request.formData();
    const id = String(form.get("visit_id") ?? "");
    if (!/^[a-f0-9-]{36}$/i.test(id) || form.get("review_only_acknowledged") !== "yes") return fail();
    await api.recordCorrectionImpact(session.token, id, {
      request_reference: String(form.get("request_reference") ?? ""),
      snapshot_token: String(form.get("snapshot_token") ?? ""),
      rationale: String(form.get("rationale") ?? "").trim(),
      review_only_acknowledged: true,
    });
    return new NextResponse(null, { status: 303, headers: { Location: `/exceptions/impact/${id}` } });
  } catch {
    return fail();
  }
}
