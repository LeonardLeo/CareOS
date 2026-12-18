import { NextResponse } from "next/server";
import { api } from "@/lib/api";
import { getSession } from "@/lib/session";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null, { status: 303, headers: { Location: "/login" } });
  const form = await request.formData();
  const visit = String(form.get("visit_id") ?? "");
  const caregiver = String(form.get("caregiver_id") ?? "");
  const expected = String(form.get("expected_caregiver_id") ?? "");
  const reason = String(form.get("reason") ?? "").trim();
  const destination = new URL(UUID.test(visit) ? `/assignment-risks/${visit}` : "/assignment-risks", request.url);

  try {
    if (!["owner_admin", "scheduler"].includes(session.role) ||
        ![visit, caregiver, expected].every((id) => UUID.test(id)) ||
        caregiver === expected || !reason || reason.length > 500 ||
        form.get("confirmed") !== "yes") {
      throw new Error("Invalid replacement request");
    }
    await api.replaceCaregiver(session.token, visit, caregiver, expected, reason);
    destination.searchParams.set("saved", "1");
  } catch {
    destination.searchParams.set("error", "1");
  }
  return new NextResponse(null, {
    status: 303,
    headers: { Location: destination.pathname + destination.search },
  });
}
