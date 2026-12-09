import { NextResponse } from "next/server";
import { api } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null, { status: 401 });
  const fail = () => new NextResponse(null, { status: 409 });
  try {
    const form = await request.formData();
    const id = String(form.get("case_id") ?? "");
    if (!/^[a-f0-9-]{36}$/i.test(id) || form.get("review_only_acknowledged") !== "yes") return fail();
    const result = await api.supersedeCorrection(session.token, id, {
      proposal: {
        request_reference: String(form.get("request_reference") ?? ""),
        proposed_clock_in: String(form.get("proposed_clock_in") ?? "").trim(),
        proposed_clock_out: String(form.get("proposed_clock_out") ?? "").trim(),
        reason: String(form.get("reason") ?? "").trim(),
        review_only_acknowledged: true,
      },
      supersession_reason: String(form.get("supersession_reason") ?? "").trim(),
    });
    return new NextResponse(null, { status: 303, headers: { Location: `/exceptions/correction/${result.case_id}` } });
  } catch {
    return fail();
  }
}
