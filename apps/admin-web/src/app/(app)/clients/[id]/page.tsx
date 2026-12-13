/**
 * Client detail: create a care plan, then generate its recurring visits.
 *
 * The recurrence rule is an iCalendar RRULE, which is what `care_plan.visit_frequency_rule`
 * holds. Presets cover the common home-care patterns; the raw field stays editable because
 * real schedules are irregular and a fixed dropdown would force agencies to lie about them.
 */

import Link from "next/link";
import { Card, ErrorNote, SeverityBadge, formatDate } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function ClientDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ plan?: string; generated?: string; error?: string }>;
}) {
  const session = await getSession();
  if (!session) return null;
  const t = translatorFor(await getLocale());
  const { id } = await params;
  const { plan: planId, generated, error } = await searchParams;

  try {
    const [client, carePlans] = await Promise.all([
      api.client(session.token, id),
      api.carePlans(session.token, id),
    ]);
    // Prefer the plan named in the URL (just created), otherwise the client's most recent
    // one — so returning to this page later still offers visit generation.
    const activePlanId = carePlans.some(p=>p.id===planId) ? planId! : carePlans[0]?.id ?? null;
    const today = new Date().toISOString().slice(0, 10);
    const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
    const inAMonth = new Date(Date.now() + 30 * 86400000).toISOString().slice(0, 10);

    return (
      <>
        <header className="page-header">
          <div>
            <h1 className="page-title">{client.legal_name}</h1>
            <p className="page-subtitle">
              {client.service_state} · {client.primary_payer_type.replace(/_/g, " ")} · added{" "}
              {formatDate(client.created_at)}
            </p>
          </div>
          <Link className="button button--secondary" href="/clients">
            {t("backToClients")}
          </Link>
        </header>

        {generated && (
          <div className="notice">
            <SeverityBadge severity="good">{t("generated")}</SeverityBadge>
            <span>
              {generated} visit{generated === "1" ? "" : "s"} created. They are unfilled until
              a caregiver is assigned — see the scheduling board.
            </span>
          </div>
        )}
        {error && <ErrorNote title={t("couldNotCompleteStep")} detail={error} />}

        <div className="grid-2">
          <Card
            title={t("step1CarePlan")}
            subtitle={
              carePlans.length
                ? t("existingPlans", { count: carePlans.length })
                : t("authorizedTasksAndRecurrence")
            }
          >
            <form method="post" action="/api/care-plans">
              <input type="hidden" name="client_id" value={client.id} />

              <div className="field">
                <label className="field__label" htmlFor="rrule">
                  {t("recurrence")}
                </label>
                <select className="field__input" id="rrule" name="rrule">
                  <option value="FREQ=DAILY;COUNT=30">{t("recurDaily30")}</option>
                  <option value="FREQ=WEEKLY;BYDAY=MO,WE,FR;COUNT=24">
                    {t("recurMwf24")}
                  </option>
                  <option value="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;COUNT=40">
                    {t("recurWeekdays40")}
                  </option>
                  <option value="FREQ=WEEKLY;BYDAY=SA,SU;COUNT=16">{t("recurWeekends16")}</option>
                </select>
              </div>

              <div className="row" style={{ gap: "var(--space-4)", alignItems: "flex-start" }}>
                <div className="field" style={{ flex: 1 }}>
                  <label className="field__label" htmlFor="start_hour">
                    {t("startHour")}
                  </label>
                  <input
                    className="field__input"
                    id="start_hour"
                    name="start_hour"
                    type="number"
                    min="0"
                    max="23"
                    defaultValue="9"
                  />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label className="field__label" htmlFor="effective_start">
                    {t("effectiveFrom")}
                  </label>
                  <input
                    className="field__input"
                    id="effective_start"
                    name="effective_start"
                    type="date"
                    defaultValue={today}
                  />
                </div>
              </div>

              <div className="field">
                <label className="field__label" htmlFor="service_code">
                  {t("serviceCode")}
                </label>
                <input
                  className="field__input"
                  id="service_code"
                  name="service_code"
                  defaultValue="T1019"
                />
                <p className="small muted">
                  {t("serviceCodeHint")}
                </p>
              </div>

              <div className="field">
                <label className="field__label" htmlFor="task_label">
                  {t("authorizedTask")}
                </label>
                <input
                  className="field__input"
                  id="task_label"
                  name="task_label"
                  defaultValue="Assist with bathing"
                />
              </div>

              <div className="field">
                <label className="field__label" htmlFor="task_credential">
                  {t("credentialTaskRequires")}
                </label>
                <input
                  className="field__input"
                  id="task_credential"
                  name="task_credential"
                  defaultValue="HHA"
                />
                <p className="small muted">
                  {t("credentialTaskHint")}
                </p>
              </div>

              <div className="field">
                <label className="field__label" htmlFor="timezone">{t("planTimezone")}</label>
                <select className="field__input" id="timezone" name="timezone" defaultValue="UTC">
                  {["UTC", "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "America/Phoenix", "America/Anchorage", "Pacific/Honolulu"].map(zone => <option key={zone} value={zone}>{zone}</option>)}
                </select>
                <p className="small muted">{t("planTimezoneHint")}</p>
              </div>
              <button className="button" type="submit">
                {t("createCarePlan")}
              </button>
            </form>
          </Card>

          <Card
            title={t("step2GenerateVisits")}
            subtitle={t("generateVisitsSubtitle")}
          >
            {!activePlanId ? (
              <p className="small muted">
                {t("createCarePlanFirst")}
              </p>
            ) : (
              <form method="get" action={`/clients/${client.id}/rota`}>
                <div className="field">
                  <label className="field__label" htmlFor="rota-plan">{t("rotaSelectPlan")}</label>
                  <select id="rota-plan" name="plan" className="field__input" defaultValue={activePlanId}>
                    {carePlans.map(p=><option key={p.id} value={p.id}>{p.effective_start} · {p.default_service_type_code ?? "—"} · {String(p.visit_frequency_rule?.rrule ?? "—")}</option>)}
                  </select>
                </div>

                <div className="row" style={{ gap: "var(--space-4)", alignItems: "flex-start" }}>
                  <div className="field" style={{ flex: 1 }}>
                    <label className="field__label" htmlFor="window_start">
                      {t("from")}
                    </label>
                    <input
                      className="field__input"
                      id="window_start"
                      name="window_start"
                      type="date"
                      defaultValue={tomorrow}
                    />
                  </div>
                  <div className="field" style={{ flex: 1 }}>
                    <label className="field__label" htmlFor="window_end">
                      {t("to")}
                    </label>
                    <input
                      className="field__input"
                      id="window_end"
                      name="window_end"
                      type="date"
                      defaultValue={inAMonth}
                    />
                  </div>
                </div>

                <div className="field">
                  <label className="field__label" htmlFor="duration_minutes">
                    {t("visitLengthMinutes")}
                  </label>
                  <input
                    className="field__input"
                    id="duration_minutes"
                    name="duration_minutes"
                    type="number"
                    min="15"
                    max="1440"
                    step="15"
                    defaultValue="90"
                  />
                </div>

                <button className="button" type="submit">
                  {t("rotaPreview")}
                </button>
                <p className="small muted" style={{ marginTop: "var(--space-3)" }}>{t("rotaPreserve")}</p>
              </form>
            )}
          </Card>
        </div>
      </>
    );
  } catch (err) {
    const message = err instanceof ApiError ? err.message : t("couldNotLoadClient");
    return (
      <>
        <header className="page-header">
          <h1 className="page-title">{t("clientLabel")}</h1>
        </header>
        <ErrorNote title={message} />
      </>
    );
  }
}
