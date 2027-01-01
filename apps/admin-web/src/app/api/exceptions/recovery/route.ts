import { NextResponse } from "next/server";
import { api, type OfflineRecoveryReport } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null, { status: 303, headers: { Location: "/login" } });
  const fail = () => new NextResponse(null, { status: 303, headers: { Location: "/exceptions/recovery/new?error=1" } });
  if (!["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role)) return fail();
  try {
    const form = await request.formData();
    const reason = String(form.get("reason") ?? "");
    if (form.get("unverified_acknowledged") !== "yes" ||
        !["account_unavailable", "unlinked_evidence", "delivery_refused", "other"].includes(reason)) return fail();
    const report = await api.createOfflineRecovery(session.token, {
      office_reference: String(form.get("office_reference") ?? "").trim(),
      visit_id: String(form.get("visit_id") ?? "").trim() || null,
      device_action_reference: String(form.get("device_action_reference") ?? "").trim() || null,
      reason: reason as OfflineRecoveryReport["reason"],
      note: String(form.get("note") ?? "").trim(),
      unverified_acknowledged: true,
    });
    return new NextResponse(null, { status: 303, headers: { Location: `/exceptions/recovery/${encodeURIComponent(report.case_id)}` } });
  } catch {
    // Do not place report data or API validation messages in a URL.
    return fail();
  }
}
