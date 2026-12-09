import { randomUUID } from "node:crypto";
import Link from "next/link";
import { Card, InfoNote, SeverityBadge } from "@/components/ui";
import { RecoveryForm } from "@/components/RecoveryForm";
import { LocalDigestInput } from "@/components/LocalDigestInput";
import type { RecoveryIntegrityView } from "@/lib/api";
import type { Translator } from "@/lib/i18n";

export function RecoveryIntegrityPanel({view,caseId,closed,t,role,userId}: {
  view: RecoveryIntegrityView; caseId:string; closed:boolean; t:Translator; role:string; userId:string;
}) {
  return <Card title={t("integrityTitle")}>
    <p className="small muted">{t("integrityNotice")}</p>
    {view.artifacts.some(a=>a.latest_observation) && <Link className="button button--secondary" href={`/exceptions/recovery/${caseId}/history?kind=integrity`}>{t("integrityHistory")}</Link>}
    {view.referral_blocked && <InfoNote title={t("integrityReferralBlocked")} detail={t("integrityReferralNotice")} />}
    {view.truncated && <InfoNote title={t("integrityLimit")} />}
    {view.artifacts.length === 0 && <p className="muted">{t("integrityNoArtifacts")}</p>}
    {view.artifacts.map((artifact,index)=>{
      const observation = artifact.latest_observation;
      const eligible = ["owner_admin","clinical_supervisor"].includes(role) && ![artifact.registered_by_user_id,artifact.latest_custody_actor_id].includes(userId);
      const status = artifact.mismatch_recorded ? "integrityMismatch" : !observation ? "integrityMissing" : !artifact.observation_current ? "integrityStale" : "integrityMatch";
      return <div className="suggestion" key={artifact.artifact_reference}>
        <div className="suggestion__head"><strong style={{overflowWrap:"anywhere"}}>{artifact.artifact_reference}</strong><SeverityBadge severity={status === "integrityMatch" ? "neutral" : "warning"}>{t(status)}</SeverityBadge></div>
        <dl className="assignment-summary" style={{overflowWrap:"anywhere"}}>
          <div><dt>{t("integritySequence")}</dt><dd>{artifact.custody_sequence}</dd></div>
          <div><dt>{t("recoveryCustodian")}</dt><dd>{artifact.latest_custodian_reference}</dd></div>
          <div><dt>{t("recoveryDigest")}</dt><dd>{artifact.reported_sha256}</dd></div>
          {observation && <div><dt>{t("integrityObserved")}</dt><dd>{observation.observation.observed_sha256}</dd></div>}
        </dl>
        {observation && <><p style={{overflowWrap:"anywhere",whiteSpace:"pre-wrap"}}>{observation.observation.rationale}</p><p className="small muted" style={{overflowWrap:"anywhere"}}>{observation.recorded_by_user_id} · {new Date(observation.recorded_at).toISOString()}</p></>}
        {!closed && !view.truncated && (eligible ? <details className="stack">
          <summary>{t("integrityRecord")}</summary>
          <RecoveryForm action="/api/exceptions/recovery/integrity" errorMessage={t("integrityError")} busyMessage={t("recoverySubmitting")}>
            <input type="hidden" name="case_id" value={caseId}/>
            <input type="hidden" name="artifact_reference" value={artifact.artifact_reference}/>
            <input type="hidden" name="custody_sequence" value={artifact.custody_sequence}/>
            <input type="hidden" name="observation_reference" value={randomUUID()}/>
            <LocalDigestInput id={"observed-digest-"+index} labels={{observed:t("integrityObserved"),compute:t("integrityCompute"),help:t("integrityComputeHelp"),failed:t("integrityComputeFailed"),busy:t("integrityComputing")}}/>
            <label className="field__label" htmlFor={"integrity-rationale-"+index}>{t("integrityRationale")}</label>
            <textarea className="field__input" id={"integrity-rationale-"+index} name="rationale" required maxLength={1000} rows={3}/>
            <label><input type="checkbox" name="ack" value="yes" required/> {t("integrityAck")}</label>
            <button type="submit" className="button">{t("integrityRecord")}</button>
          </RecoveryForm>
        </details> : <p className="small muted">{t("integrityDifferentActor")}</p>)}
      </div>;
    })}
  </Card>;
}
