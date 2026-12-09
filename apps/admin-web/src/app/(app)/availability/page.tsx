import Link from "next/link";
import { AvailabilityLeaveForm } from "@/components/availability-leave-form";
import { AvailabilitySeriesForm } from "@/components/availability-series-form";
import { Card, EmptyState, ErrorNote, SeverityBadge, Table } from "@/components/ui";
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
        {selected && canEdit && windows.length < 100 && (
          <Card title={t("seriesTitle")} subtitle={t("seriesSubtitle")}>
            <AvailabilitySeriesForm key={selected.id + expected} caregiverId={selected.id} windows={windows} locale={locale} />
          </Card>
        )}
        {selected && canEdit && (
          <Card title={t("leaveTitle")} subtitle={t("leaveSubtitle")}>
            <AvailabilityLeaveForm key={selected.id + expected} caregiverId={selected.id} windows={windows} locale={locale} />
          </Card>
        )}
        {selected && (
          <Card title={t("availabilityRecorded")} subtitle={selected.legal_name}>
            {windows.length === 0 ? (
              <EmptyState title={t("availabilityEmpty")} detail={t("availabilityEmptyDetail")} />
            ) : (
              <Table
                headers={[t("availabilityStart"), t("availabilityEnd"), t("colStatus"), ...(canEdit ? [""] : [])]}
                caption={t("availabilityRecorded")}
              >
                {windows.map((window, index) => (
                  <tr key={window.start}>
                    <td>{new Date(window.start).toISOString().slice(0, 16).replace("T", " ")}</td>
                    <td>{new Date(window.end).toISOString().slice(0, 16).replace("T", " ")}</td>
                    <td><SeverityBadge severity={window.available ? "good" : "warning"}>{t(window.available ? "availabilityAvailable" : "availabilityUnavailable")}</SeverityBadge></td>
                    {canEdit && (
                      <td>
                        <form method="post" action="/api/availability">
                          <input type="hidden" name="caregiver" value={selected.id} />
                          <input type="hidden" name="expected" value={expected} />
                          <input type="hidden" name="operation" value="remove" />
                          <input type="hidden" name="index" value={index} />
                          <button className="button button--secondary button--small" type="submit" aria-label={`${t("availabilityRemove")} ${window.start}`}>{t("availabilityRemove")}</button>
                        </form>
                      </td>
                    )}
                  </tr>
                ))}
              </Table>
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
      </>
    );
  } catch (error) {
    return <ErrorNote title={t("availabilityError")} detail={error instanceof ApiError ? error.message : undefined} />;
  }
}
