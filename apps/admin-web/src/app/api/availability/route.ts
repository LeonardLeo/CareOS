import { NextResponse } from "next/server";
import { api, type AvailabilityWindow } from "@/lib/api";
import { getSession } from "@/lib/session";
import { expandSeries, overlayUnavailable } from "@/lib/availability-series";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function utcInterval(value: FormDataEntryValue | null): string {
  const text = String(value ?? "");
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(text)) throw new Error("Invalid UTC time");
  const parsed = new Date(text + ":00Z");
  if (!Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0, 16) !== text) {
    throw new Error("Invalid UTC time");
  }
  return parsed.toISOString();
}

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return new NextResponse(null, { status: 303, headers: { Location: "/login" } });
  const form = await request.formData();
  const caregiver = String(form.get("caregiver") ?? "");
  const destination = new URL("/availability", request.url);
  if (UUID.test(caregiver)) destination.searchParams.set("caregiver", caregiver);

  try {
    if (!UUID.test(caregiver) || !["owner_admin", "scheduler"].includes(session.role)) throw new Error("Invalid request");
    const expected = JSON.parse(String(form.get("expected") ?? "")) as AvailabilityWindow[];
    if (!Array.isArray(expected) || expected.length > 100) throw new Error("Invalid snapshot");
    let windows: AvailabilityWindow[];
    const operation = form.get("operation");
    if (operation === "add") {
      if (expected.length >= 100 || !["true", "false"].includes(String(form.get("available")))) {
        throw new Error("Invalid interval");
      }
      windows = [...expected, {
        start: utcInterval(form.get("start")),
        end: utcInterval(form.get("end")),
        available: form.get("available") === "true",
      }];
    } else if (operation === "leave") {
      if (form.get("confirmed") !== "yes") throw new Error("Leave override not confirmed");
      windows = overlayUnavailable(utcInterval(form.get("start")), utcInterval(form.get("end")), expected);
    } else if (operation === "series") {
      const rawDays = form.getAll("weekday").map(String);
      if (rawDays.some((day) => !/^[0-6]$/.test(day)) ||
          !["true", "false"].includes(String(form.get("available")))) throw new Error("Invalid series");
      const generated = expandSeries({
        first: String(form.get("first") ?? ""),
        last: String(form.get("last") ?? ""),
        weekdays: rawDays.map(Number),
        start: String(form.get("start") ?? ""),
        end: String(form.get("end") ?? ""),
        available: form.get("available") === "true",
      }, expected);
      windows = [...expected, ...generated];
    } else if (operation === "remove") {
      const raw = String(form.get("index") ?? "");
      const index = Number(raw);
      if (!/^\d+$/.test(raw) || !Number.isInteger(index) || index < 0 || index >= expected.length) {
        throw new Error("Invalid interval index");
      }
      windows = expected.filter((_, i) => i !== index);
    } else {
      throw new Error("Invalid operation");
    }
    await api.replaceAvailability(session.token, caregiver, windows, expected);
    destination.searchParams.set("saved", "1");
  } catch {
    destination.searchParams.set("error", "1");
  }
  return new NextResponse(null, {
    status: 303,
    headers: { Location: destination.pathname + destination.search },
  });
}
