import { NextResponse } from "next/server";
import { ApiError, api } from "@/lib/api";
import { getSession } from "@/lib/session";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return NextResponse.redirect(new URL("/login", request.url), { status: 303 });

  const form = await request.formData();
  const carePlanId = String(form.get("care_plan_id") ?? "");
  const clientId = String(form.get("client_id") ?? "");

  const previewToken = String(form.get("preview_token") ?? "");
  const windowStart = String(form.get("window_start") ?? "");
  const windowEnd = String(form.get("window_end") ?? "");
  const duration = String(form.get("duration_minutes") ?? "60");
  if (![carePlanId,clientId].every(id=>/^[a-f0-9-]{36}$/i.test(id))) return new NextResponse(null,{status:400});
  if (!/^[a-f0-9]{64}$/.test(previewToken) || form.get("ack") !== "yes") return new NextResponse(null,{status:400});
  try {
    // Prevent a stale or unrelated client selection from being committed by this web route.
    const plans = await api.carePlans(session.token,clientId);
    if (!plans.some(p=>p.id===carePlanId)) return new NextResponse(null,{status:404});
    const visits = await api.generateVisits(session.token, carePlanId, {
      preview_token:previewToken,
      window_start:windowStart,
      window_end:windowEnd,
      duration_minutes:Number(duration),
    });
    return NextResponse.redirect(
      new URL(`/clients/${clientId}?plan=${carePlanId}&generated=${visits.length}`, request.url),
      { status: 303 },
    );
  } catch (error) {
    // An unconfigured service code lands here with a message naming the code, the state and
    // the remediation — which is what the person filling the form needs.
    const message = error instanceof ApiError ? error.message : "Could not generate visits.";
    return NextResponse.redirect(
      new URL(
        `/clients/${clientId}/rota?${new URLSearchParams({plan:carePlanId,window_start:windowStart,window_end:windowEnd,duration_minutes:duration,error:message})}`,
        request.url,
      ),
      { status: 303 },
    );
  }
}
