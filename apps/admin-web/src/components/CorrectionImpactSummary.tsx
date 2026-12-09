import Link from "next/link";
import { Card, InfoNote, SeverityBadge } from "@/components/ui";
import type { CorrectionImpactSnapshot } from "@/lib/api";
import type { Translator } from "@/lib/i18n";

const exposureLabels = {
  no_local_record: "impactNoRecord",
  local_record_no_transmission_evidence: "impactLocalOnly",
  possible_external_exposure: "impactPossibleExternal",
  acknowledged: "impactAcknowledged",
} as const;
const blockerLabels = {
  evidence_and_identity_not_independently_verified: "impactIdentity",
  correction_execution_authority_not_approved: "impactAuthority",
  payer_correction_rules_not_approved: "impactPayerRules",
  financial_impact_not_assessed: "impactFinancial",
  external_records_not_verified: "impactExternal",
  vendor_correction_protocol_not_validated: "impactVendorProtocol",
  no_current_reconciliation: "impactNoCurrent",
  no_selected_candidate: "impactNoCandidate",
  candidate_not_eligible: "impactIneligible",
  reconciliation_blocked: "impactReconciliationBlocked",
} as const;

export function CorrectionImpactSummary({item, t, locale, historical = false}: {
  item: CorrectionImpactSnapshot; t: Translator; locale: string; historical?: boolean;
}) {
  const date = new Intl.DateTimeFormat(locale === "es" ? "es-ES" : "en-GB", {
    dateStyle: "medium", timeStyle: "medium", timeZone: "UTC",
  });
  const number = new Intl.NumberFormat(locale === "es" ? "es-ES" : "en-GB", { maximumFractionDigits: 6 });
  const fmt = (value: string | null) => value ? date.format(new Date(value)) + " UTC" : t("impactUnknown");
  const duration = (value: number | null, signed = false) => value === null ? "—" : (signed && value > 0 ? "+" : "") + number.format(value) + " " + t("impactSeconds");
  const bool = (value: boolean | null) => t(value === null ? "impactUnknown" : value ? "impactYes" : "impactNo");
  const timing = item.timing;
  const evv = item.exposure;
  const facts = [
    [t("impactAttempts"), String(evv.transmission_attempts)],
    [t("impactLastTransmission"), fmt(evv.last_transmission_at)],
    [t("impactVendorRef"), bool(evv.vendor_reference_present)],
    [t("impactTransmittedSnapshot"), bool(evv.transmitted_snapshot_present)],
    [t("impactServiceState"), evv.service_state ?? t("impactUnknown")],
    [t("impactPayerType"), evv.payer_type ?? t("impactUnknown")],
    [t("impactServiceCode"), evv.service_type_code ?? t("impactUnknown")],
    [t("impactAuthorizationLink"), bool(evv.authorization_link_present)],
    [t("impactMapping"), bool(evv.aggregator_mapping_present)],
    [t("impactSubmissionValidated"), bool(evv.aggregator_submission_sandbox_validated)],
  ];
  const comparisons = [
    [t("correctionClockIn"), fmt(timing.recorded_clock_in), fmt(timing.proposed_clock_in), duration(timing.clock_in_delta_seconds, true)],
    [t("correctionClockOut"), fmt(timing.recorded_clock_out), fmt(timing.proposed_clock_out), duration(timing.clock_out_delta_seconds, true)],
    [t("impactDuration"), duration(timing.recorded_duration_seconds), duration(timing.proposed_duration_seconds), duration(timing.duration_delta_seconds, true)],
  ];
  return <>
    <Card title={t(historical ? "reconciliationHistoricalCandidate" : "impactCurrentSelection")}>
      <SeverityBadge severity={item.selected_case_id ? "neutral" : "warning"}>{t(item.selected_case_id ? "reconciliationSelected" : "impactNoSelection")}</SeverityBadge>
      <p className="small muted">{t("reconciliationLinked")}: {item.source_count}</p>
      {item.selected_case_id && <Link href={`/exceptions/correction/${item.selected_case_id}`}>{t("impactInspectSelection")}</Link>}
      {item.reconciliation_decision_id && <Link className="button button--secondary" href={`/exceptions/reconciliation/${item.visit_id}/history/${item.reconciliation_decision_id}`}>{t("reconciliationInspectDecision")}</Link>}
      {item.handoff_blockers.length > 0 && <ul>{item.handoff_blockers.map(code=><li key={code}>{t(blockerLabels[code as keyof typeof blockerLabels] ?? "reconciliationUnknownBlocker")}</li>)}</ul>}
    </Card>
    <Card title={t("impactTiming")}>
      {comparisons.map(([label, recorded, proposed, difference]) => <div key={label} className="suggestion">
        <strong>{label}</strong>
        <dl className="assignment-summary">
          <div style={{minWidth:0,overflowWrap:"anywhere"}}><dt className="small muted">{t("correctionRecordedTime")}</dt><dd>{recorded}</dd></div>
          <div style={{minWidth:0,overflowWrap:"anywhere"}}><dt className="small muted">{t("correctionProposedTime")}</dt><dd>{proposed}</dd></div>
          <div><dt className="small muted">{t("impactDifference")}</dt><dd>{difference}</dd></div>
        </dl>
      </div>)}
      <p className="small muted">{t("correctionDurationNotice")}</p>
    </Card>
    <Card title={t("impactExposure")}>
      <SeverityBadge severity={evv.exposure === "local_record_no_transmission_evidence" ? "neutral" : "warning"}>{t(exposureLabels[evv.exposure])}</SeverityBadge>
      <dl className="assignment-summary">
        {facts.map(([label,value])=><div key={label} style={{minWidth:0,overflowWrap:"anywhere"}}><dt className="small muted">{label}</dt><dd>{value}</dd></div>)}
      </dl>
      <p className="small muted">{t("impactMappingNotice")}</p>
    </Card>
    <Card title={t("impactExecutionBlocked")}>
      <InfoNote title={t("impactFinancial")} detail={t("impactFinancialNotice")} />
      <ul>{item.execution_blockers.map(code=><li key={code}>{t(blockerLabels[code as keyof typeof blockerLabels] ?? "reconciliationUnknownBlocker")}</li>)}</ul>
    </Card>
  </>;
}
