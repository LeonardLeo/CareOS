import { NextResponse } from "next/server";
import { api, type RecoveryEventKind } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null, { status: 303, headers: { Location: "/login" } });
  const form = await request.formData();
  const id = String(form.get("case_id") ?? "");
  if (!/^[a-f0-9-]{36}$/i.test(id)) return new NextResponse(null, { status: 400 });
  const target = `/exceptions/recovery/${id}`;
  const redirect = (error = false) => new NextResponse(null, { status: 303, headers: { Location: target + (error ? "?event_error=1" : "") } });
  try {
    if (!["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role)) return redirect(true);
    await api.appendRecoveryEvent(session.token, id, {
      event_reference: String(form.get("event_reference") ?? ""),
      kind: String(form.get("kind") ?? "") as RecoveryEventKind,
      note: String(form.get("note") ?? "").trim(),
      artifact_reference: String(form.get("artifact_reference") ?? "").trim() || null,
      sha256: String(form.get("sha256") ?? "").trim() || null,
      custodian_reference: String(form.get("custodian_reference") ?? "").trim() || null,
      previous_custodian_reference: String(form.get("previous_custodian_reference") ?? "").trim() || null,
    });
    return redirect();
  } catch {
    return redirect(true);
  }
}
