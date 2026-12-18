import Link from "next/link";
import { Card, EmptyState, ErrorNote, Table } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

function bounded(value: string | undefined, fallback: number, min: number, max: number): number {
  const n = Number(value);
  return Number.isSafeInteger(n) && n >= min && n <= max ? n : fallback;
}

export default async function AssignmentRisksPage({
  searchParams,
}: {
  searchParams: Promise<{ offset?: string; horizon?: string }>;
}) {
  const session = await getSession();
  if (!session) return null;
  const t = translatorFor(await getLocale());
  if (!["owner_admin", "scheduler"].includes(session.role)) {
    return <ErrorNote title={t("riskNoAccess")} />;
  }
  const params = await searchParams;
  const offset = bounded(params.offset, 0, 0, 1_000_000);
  const horizon = bounded(params.horizon, 14, 1, 90);

  try {
    const [result, caregivers] = await Promise.all([
      api.assignmentRisks(session.token, offset, horizon),
      api.caregivers(session.token),
    ]);
    const names = new Map(caregivers.map((c) => [c.id, c.legal_name]));
    return (
      <>
        <header className="page-header">
          <div>
            <h1 className="page-title">{t("navAssignmentRisks")}</h1>
            <p className="page-subtitle">{t("riskSubtitle")}</p>
          </div>
          <Link className="button button--secondary" href="/scheduling">{t("navScheduling")}</Link>
        </header>
        <Card>
          <form method="get" action="/assignment-risks" className="workforce-filter">
            <div className="field">
              <label className="field__label" htmlFor="horizon">{t("riskHorizon")}</label>
              <input className="field__input" type="number" id="horizon" name="horizon" min={1} max={90} defaultValue={horizon} required />
            </div>
            <button className="button" type="submit">{t("riskReview")}</button>
          </form>
        </Card>
        <Card title={t("riskPage", { scanned: result.scanned, count: result.items.length })} subtitle={t("riskRefreshNotice")}>
          {result.items.length === 0 ? (
            <EmptyState title={t("riskEmpty")} detail={t("riskEmptyDetail")} />
          ) : (
            <Table headers={[t("colCaregiver"), t("availabilityStart"), t("availabilityEnd"), t("riskReason"), ""]} caption={t("navAssignmentRisks")}>
              {result.items.map((item) => (
                <tr key={item.visit_id}>
                  <td>{names.get(item.caregiver_id) ?? item.caregiver_id}</td>
                  <td>{new Date(item.scheduled_start).toISOString().slice(0, 16).replace("T", " ")}</td>
                  <td>{new Date(item.scheduled_end).toISOString().slice(0, 16).replace("T", " ")}</td>
                  <td>{item.reason}</td>
                  <td><div className="row">
                    <Link className="button button--small" href={`/assignment-risks/${item.visit_id}`}>{t("riskReviewReplacement")}</Link>
                    <Link className="button button--secondary button--small" href={`/availability?caregiver=${item.caregiver_id}`}>{t("riskReviewAvailability")}</Link>
                  </div></td>
                </tr>
              ))}
            </Table>
          )}
          <div className="row" style={{ marginTop: "var(--space-4)" }}>
            {offset > 0 && <Link className="button button--secondary" href={`/assignment-risks?horizon=${horizon}&offset=${Math.max(0, offset - 50)}`}>{t("riskPrevious")}</Link>}
            {result.next_offset !== null && <Link className="button button--secondary" href={`/assignment-risks?horizon=${horizon}&offset=${result.next_offset}`}>{t("riskNext")}</Link>}
          </div>
        </Card>
      </>
    );
  } catch (error) {
    return <ErrorNote title={t("riskCouldNotLoad")} detail={error instanceof ApiError ? error.message : undefined} />;
  }
}
