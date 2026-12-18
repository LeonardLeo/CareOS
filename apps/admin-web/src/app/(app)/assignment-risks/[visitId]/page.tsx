import Link from "next/link";
import { ScoreBar } from "@/components/charts";
import { Card, EmptyState, ErrorNote, FactorList, SeverityBadge } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const utc = (iso: string) => new Date(iso).toISOString().slice(0, 16).replace("T", " ");

export default async function ReplacementPage({
  params,
  searchParams,
}: {
  params: Promise<{ visitId: string }>;
  searchParams: Promise<{ error?: string; saved?: string }>;
}) {
  const session = await getSession();
  if (!session) return null;
  const t = translatorFor(await getLocale());
  if (!["owner_admin", "scheduler"].includes(session.role)) {
    return <ErrorNote title={t("riskNoAccess")} />;
  }
  const { visitId } = await params;
  const { error, saved } = await searchParams;
  if (!UUID.test(visitId)) return <ErrorNote title={t("replacementUnavailable")} />;

  try {
    const [visit, caregivers] = await Promise.all([
      api.visit(session.token, visitId),
      api.caregivers(session.token),
    ]);
    const current = caregivers.find((c) => c.id === visit.caregiver_id);
    const canReplace = Boolean(
      visit.caregiver_id &&
      ["assigned", "confirmed"].includes(visit.status) &&
      new Date(visit.scheduled_start).getTime() > Date.now()
    );
    const alternatives = canReplace && !saved
      ? (await api.suggestions(session.token, visitId)).filter((c) => c.caregiver_id !== visit.caregiver_id)
      : [];

    return (
      <>
        <header className="page-header">
          <div>
            <h1 className="page-title">{t("replacementTitle")}</h1>
            <p className="page-subtitle">{t("replacementSubtitle")}</p>
          </div>
          <Link className="button button--secondary" href="/assignment-risks">{t("replacementBack")}</Link>
        </header>
        {error && <ErrorNote title={t("replacementError")} />}
        {saved && <p className="notice" role="status">{t("replacementSaved")}</p>}
        <Card title={t("replacementCurrent")} subtitle={current?.legal_name ?? visit.caregiver_id ?? undefined}>
          <dl className="assignment-summary">
            <div><dt className="muted small">{t("availabilityStart")}</dt>
            <dd>{utc(visit.scheduled_start)}</dd></div>
            <div><dt className="muted small">{t("availabilityEnd")}</dt>
            <dd>{utc(visit.scheduled_end)}</dd></div>
            <div><dt className="muted small">{t("replacementStatus")}</dt>
            <dd><SeverityBadge severity="neutral">{visit.status}</SeverityBadge></dd></div>
            <div><dt className="muted small">{t("replacementVisit")}</dt>
            <dd className="small" style={{ overflowWrap: "anywhere" }}>{visit.id}</dd></div>
          </dl>
        </Card>
        {!saved && (
          <Card title={t("replacementAlternatives")}>
            {!canReplace ? <EmptyState title={t("replacementUnavailable")} /> :
              alternatives.length === 0 ? <EmptyState title={t("replacementEmpty")} detail={t("replacementEmptyDetail")} /> :
              <div style={{ margin: "calc(var(--space-4) * -1)" }}>
                {alternatives.map((candidate) => (
                  <div className="suggestion" key={candidate.caregiver_id}>
                    <div className="suggestion__head">
                      <div className="suggestion__name">{candidate.caregiver_name}</div>
                      <ScoreBar score={candidate.score} segments={candidate.factors.map((f) => f.weight)} t={t} />
                    </div>
                    <FactorList factors={candidate.factors} />
                    {candidate.warnings.map((warning, i) => (
                      <p key={i} className="suggestion__warning">{warning}</p>
                    ))}
                    <form method="post" action="/api/visits/replace" style={{ marginTop: "var(--space-4)" }}>
                      <input type="hidden" name="visit_id" value={visit.id} />
                      <input type="hidden" name="caregiver_id" value={candidate.caregiver_id} />
                      <input type="hidden" name="expected_caregiver_id" value={visit.caregiver_id ?? ""} />
                      <div className="field">
                        <label className="field__label" htmlFor={`reason-${candidate.caregiver_id}`}>{t("replacementReason")}</label>
                        <textarea className="field__input" id={`reason-${candidate.caregiver_id}`} name="reason" required maxLength={500} rows={2} />
                      </div>
                      <label className="handover-confirmation">
                        <input type="checkbox" name="confirmed" value="yes" required />
                        <span>{t("replacementConfirm")}</span>
                      </label>
                      <button className="button" type="submit">{t("replacementAction", { name: candidate.caregiver_name })}</button>
                    </form>
                  </div>
                ))}
              </div>}
          </Card>
        )}
      </>
    );
  } catch (err) {
    return <ErrorNote title={t("replacementError")} detail={err instanceof ApiError ? err.message : undefined} />;
  }
}
