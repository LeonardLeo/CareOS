import { randomUUID } from "node:crypto";
import Link from "next/link";
import { Card, InfoNote, SeverityBadge } from "@/components/ui";
import { RecoveryForm } from "@/components/RecoveryForm";
import type { OfflineRecoveryCase } from "@/lib/api";
import type { Translator } from "@/lib/i18n";

export function RecoveryAssociationPanel({item,t,role,userId}: {
  item: OfflineRecoveryCase; t: Translator; role: string; userId: string;
}) {
  const association = item.association;
  const fmt = (value: string) => new Date(value).toISOString().replace("T", " ").replace(/\.\d{3}Z$/, " UTC");
  const writer = ["owner_admin","scheduler","clinical_supervisor"].includes(role);
  const reviewer = ["owner_admin","clinical_supervisor"].includes(role) && association?.requested_by_user_id !== userId;
  const pending = association && !association.decision;
  const historical = item.association_hold?.status === "pending" || item.association_hold?.status === "withdrawn";
  const status = historical ? "holdOriginalHistorical" : association?.decision?.outcome === "confirmed" ? "associationConfirmed" : association?.decision?.outcome === "rejected" ? "associationRejected" : "associationPending";
  return <Card title={t("associationTitle")}>
    <p className="small muted">{t("associationNotice")}</p>
    {association && <Link className="button button--secondary" href={`/exceptions/recovery/${item.case_id}/history?kind=association`}>{t("associationHistory")}</Link>}
    {item.effective_visit_id && !association && <p style={{overflowWrap:"anywhere"}}>{t("associationEffective")}: {item.effective_visit_id}</p>}
    {association && <>
      <SeverityBadge severity={pending || historical ? "warning" : "neutral"}>{t(status)}</SeverityBadge>
      <dl className="assignment-summary">
        <div style={{overflowWrap:"anywhere"}}><dt>{t("associationCandidate")}</dt><dd>{association.request.visit_id}</dd></div>
        <div><dt>{t("associationCandidateStart")}</dt><dd>{fmt(association.candidate_scheduled_start)}</dd></div>
        <div><dt>{t("associationCandidateEnd")}</dt><dd>{fmt(association.candidate_scheduled_end)}</dd></div>
        <div style={{overflowWrap:"anywhere"}}><dt>{t("recoveryRecordedBy")}</dt><dd>{association.requested_by_user_id}</dd></div>
      </dl>
      <p style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{association.request.rationale}</p>
      {!historical && association.candidate_current && <Link href={`/exceptions/reconciliation/${association.request.visit_id}`}>{t("reconciliationTitle")}</Link>}
      {association.decision && <><p style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{association.decision.rationale}</p><p className="small muted" style={{overflowWrap:"anywhere"}}>{t("associationDecisionBy")}: {association.decided_by_user_id} · {association.decided_at && fmt(association.decided_at)}</p></>}
      {pending && !association.candidate_current && <InfoNote title={t("associationChanged")} />}
      {pending && !item.resolved_at && (reviewer ? <RecoveryForm action="/api/exceptions/recovery/association" errorMessage={t("associationError")} busyMessage={t("recoverySubmitting")}>
        <input type="hidden" name="case_id" value={item.case_id} />
        <input type="hidden" name="request_id" value={association.request_id} />
        <label className="field__label" htmlFor="association-outcome">{t("associationOutcome")}</label>
        <select id="association-outcome" name="outcome" required className="field__input">
          <option value="">—</option>
          {association.candidate_current && <option value="confirmed">{t("associationConfirm")}</option>}
          <option value="rejected">{t("associationReject")}</option>
        </select>
        <label className="field__label" htmlFor="association-decision-reason">{t("associationReason")}</label>
        <textarea className="field__input" name="rationale" id="association-decision-reason" required maxLength={1000} rows={3}/>
        <label><input type="checkbox" name="ack" value="yes" required/> {t("associationAck")}</label>
        <button className="button" type="submit">{t("associationDecide")}</button>
      </RecoveryForm> : <p>{t("associationIndependent")}</p>)}
    </>}
    {writer && !item.resolved_at && !item.effective_visit_id && !pending && !item.association_hold && <RecoveryForm action="/api/exceptions/recovery/association" errorMessage={t("associationError")} busyMessage={t("recoverySubmitting")}>
      <input type="hidden" name="case_id" value={item.case_id} />
      <input type="hidden" name="request_reference" value={randomUUID()} />
      <label className="field__label" htmlFor="association-candidate">{t("associationCandidate")}</label>
      <input className="field__input" id="association-candidate" name="visit_id" required maxLength={36} pattern="[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}" autoComplete="off" />
      <label className="field__label" htmlFor="association-reason">{t("associationReason")}</label>
      <textarea className="field__input" name="rationale" id="association-reason" required maxLength={1000} rows={3}/>
      <label><input type="checkbox" name="ack" value="yes" required/> {t("associationAck")}</label>
      <button className="button" type="submit">{t("associationRequest")}</button>
    </RecoveryForm>}
  </Card>;
}
