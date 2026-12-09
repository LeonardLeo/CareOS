import { NextResponse } from "next/server";
import { api, type ReconciliationDecision } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null, { status: 401 });
  const fail = () => new NextResponse(null, { status: 409 });
  try {
    const form = await request.formData();
    const id = String(form.get("visit_id") ?? "");
    if (!/^[a-f0-9-]{36}$/i.test(id) || form.get("review_only_acknowledged") !== "yes") return fail();
    const choice = String(form.get("candidate") ?? "");
    if (!choice) return fail();
    const outcome: ReconciliationDecision["outcome"] = choice === "none" ? "no_candidate_selected" : "selected_for_external_review";
    await api.recordReconciliation(session.token, id, {
      request_reference: String(form.get("request_reference") ?? ""),
      snapshot_token: String(form.get("snapshot_token") ?? ""),
      outcome,
      selected_case_id: choice === "none" ? null : choice,
      rationale: String(form.get("rationale") ?? "").trim(),
      review_only_acknowledged: true,
    });
    return new NextResponse(null, { status: 303, headers: { Location: `/exceptions/reconciliation/${id}` } });
  } catch {
    return fail();
  }
}
