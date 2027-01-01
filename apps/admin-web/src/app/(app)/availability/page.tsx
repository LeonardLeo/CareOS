import Link from "next/link";
import { AvailabilityLeaveForm } from "@/components/availability-leave-form";
import { AvailabilitySeriesForm } from "@/components/availability-series-form";
import { Card, EmptyState, ErrorNote, SeverityBadge } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function AvailabilityPage({
  searchParams,
}: {
  searchParams: Promise<{ caregiver?: string; saved?: string; error?: string }>;
}) {
  const session = await getSession();
  if (!session) return null;
  const locale = await getLocale();
  const t = translatorFor(locale);
  const { caregiver: selectedId, saved, error } = await searchParams;
  const canEdit = ["owner_admin", "scheduler"].includes(session.role);

  try {
    const caregivers = await api.caregivers(session.token);
    const selected = caregivers.find((c) => c.id === selectedId) ?? caregivers[0];
    const availability = selected ? await api.availability(session.token, selected.id) : null;
    const windows = availability?.windows ?? [];
    const expected = JSON.stringify(windows);

    return (
      <>
        <header className="page-header">
          <div>
            <h1 className="page-title">{t("navAvailability")}</h1>
            <p className="page-subtitle">{t("availabilitySubtitle")}</p>
          </div>
          {canEdit && (
            <Link className="button button--secondary" href="/assignment-risks">
              {t("navAssignmentRisks")}
            </Link>
          )}
        </header>
        {saved && <p className="notice" role="status">{t("availabilitySaved")}</p>}
        {error && <ErrorNote title={t("availabilityError")} />}
        {!canEdit && <p className="muted">{t("availabilityReadOnly")}</p>}
        <Card title={t("availabilityRoster")}>
          {caregivers.length === 0 ? (
            <EmptyState title={t("availabilityEmpty")} />
          ) : (
            <form method="get" action="/availability" className="workforce-filter">
              <div className="field">
                <label className="field__label" htmlFor="caregiver">{t("colCaregiver")}</label>
                <select className="field__input" id="caregiver" name="caregiver" defaultValue={selected?.id}>
                  {caregivers.map((c) => <option key={c.id} value={c.id}>{c.legal_name}</option>)}
                </select>
              </div>
              <button className="button button--secondary" type="submit">{t("availabilitySelect")}</button>
            </form>
          )}
        </Card>
        {selected && <Link className="button button--secondary" href={"/schedule-changes?"+new URLSearchParams({caregiver:selected.id})}>{t("navScheduleChanges")}</Link>}
        {selected && (
          <Card title={t("availabilityRecorded")} subtitle={selected.legal_name}>
            {windows.length === 0 ? (
              <EmptyState title={t("availabilityEmpty")} detail={t("availabilityEmptyDetail")} />
            ) : (
              <ul className="availability-records" aria-label={t("availabilityRecorded")}>
                {windows.map((window, index) => (
                  <li key={window.start} className="availability-record" data-availability={window.available ? "available" : "unavailable"}>
                    <div className="availability-record__time">
                      <span className="muted small">{t("availabilityStart")}</span>
                      <strong>{new Date(window.start).toISOString().slice(0, 16).replace("T", " ")}</strong>
                    </div>
                    <div className="availability-record__time">
                      <span className="muted small">{t("availabilityEnd")}</span>
                      <strong>{new Date(window.end).toISOString().slice(0, 16).replace("T", " ")}</strong>
                    </div>
                    <div><SeverityBadge severity={window.available ? "good" : "warning"}>{t(window.available ? "availabilityAvailable" : "availabilityUnavailable")}</SeverityBadge></div>
                    {canEdit && (
                      <form method="post" action="/api/availability">
                        <input type="hidden" name="caregiver" value={selected.id} />
                        <input type="hidden" name="expected" value={expected} />
                        <input type="hidden" name="operation" value="remove" />
                        <input type="hidden" name="index" value={index} />
                        <button className="button button--secondary button--small" type="submit" aria-label={`${t("availabilityRemove")} ${window.start}`}>{t("availabilityRemove")}</button>
                      </form>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {canEdit && windows.length < 100 && (
              <form method="post" action="/api/availability" style={{ marginTop: "var(--space-4)" }}>
                <input type="hidden" name="caregiver" value={selected.id} />
                <input type="hidden" name="expected" value={expected} />
                <input type="hidden" name="operation" value="add" />
                <div className="grid-2">
                  <div className="field">
                    <label className="field__label" htmlFor="start">{t("availabilityStart")}</label>
                    <input className="field__input" type="datetime-local" name="start" id="start" required />
                  </div>
                  <div className="field">
                    <label className="field__label" htmlFor="end">{t("availabilityEnd")}</label>
                    <input className="field__input" type="datetime-local" name="end" id="end" required />
                  </div>
                </div>
                <div className="field">
                  <label className="field__label" htmlFor="available">{t("colStatus")}</label>
                  <select className="field__input" id="available" name="available">
                    <option value="true">{t("availabilityAvailable")}</option>
                    <option value="false">{t("availabilityUnavailable")}</option>
                  </select>
                </div>
                <button className="button" type="submit">{t("availabilityAdd")}</button>
              </form>
            )}
            {canEdit && windows.length >= 100 && <p className="muted">{t("availabilityLimit")}</p>}
          </Card>
        )}
        {selected && canEdit && (
          <Card title={t("availabilityManage")}>
            {windows.length < 100 && (
              <details id="weekly-pattern-panel" className="availability-tool">
                <summary>{t("seriesTitle")}</summary>
                <p className="muted small">{t("seriesSubtitle")}</p>
                <AvailabilitySeriesForm key={selected.id + expected} caregiverId={selected.id} windows={windows} locale={locale} />
              </details>
            )}
            <details id="leave-panel" className="availability-tool">
              <summary>{t("leaveTitle")}</summary>
              <p className="muted small">{t("leaveSubtitle")}</p>
              <AvailabilityLeaveForm key={selected.id + expected} caregiverId={selected.id} windows={windows} locale={locale} />
            </details>
          </Card>
        )}
      </>
    );
  } catch (error) {
    return <ErrorNote title={t("availabilityError")} detail={error instanceof ApiError ? error.message : undefined} />;
  }
}
