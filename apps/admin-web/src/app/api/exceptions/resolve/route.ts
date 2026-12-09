import { NextResponse } from "next/server";
import { ApiError, api, type RecoveryDisposition } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null, { status: 303, headers: { Location: "/login" } });

  const form = await request.formData();
  const id = String(form.get("exception_id") ?? "");
  const note = String(form.get("note") ?? "").trim() || null;
  const disposition = String(form.get("recovery_disposition") ?? "") || undefined;

  try {
    await api.resolveException(session.token, id, note, disposition as RecoveryDisposition | undefined);
    return new NextResponse(null, { status: 303, headers: { Location: "/exceptions?resolved=1" } });
  } catch (error) {
    const message = error instanceof ApiError ? error.message : "Could not resolve.";
    return new NextResponse(null, { status: 303, headers: { Location: `/exceptions?error=${encodeURIComponent(message)}` } });
  }
}
