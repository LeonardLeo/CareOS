import Link from "next/link";
import { Card, ErrorNote, SeverityBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";
const statuses = {
  current: "correctionCurrent", all: "correctionAll", pending: "correctionPending",
  endorsed_for_external_review: "correctionEndorse", rejected: "correctionReject",
  superseded: "correctionSuperseded",
} as const;
type Status = keyof typeof statuses;

export default async function CorrectionRegisterPage({ searchParams }: {
  searchParams: Promise<{status?: string; reference?: string; offset?: string}>;
}) {
  const session = await getSession();
  if (!session) return null;
  const t = translatorFor(await getLocale());
  const query = await searchParams;
  const status = Object.prototype.hasOwnProperty.call(statuses, query.status ?? "") ? query.status as Status : "current";
  const reference = (query.reference ?? "").trim();
  const invalid = !!reference && !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(reference);
  const n = Number(query.offset ?? 0);
  const offset = Number.isSafeInteger(n) ? Math.max(0, Math.min(10000, n)) : 0;
  const href = (next: number) => "/exceptions/correction?" + new URLSearchParams({ status, reference, offset: String(next) });
  try {
    const result = invalid ? null : await api.correctionRegister(session.token, status, reference, offset);
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("correctionRegister")}</h1><p className="page-subtitle">{t("correctionNotice")}</p></div>
        <Link href="/exceptions" className="button button--secondary">{t("offlineReviewBack")}</Link>
      </header>
      <Card title={t("recoveryFilter")}>
        <form method="get" className="stack">
          <label htmlFor="correction-status" className="field__label">{t("recoveryFilter")}</label>
          <select name="status" id="correction-status" defaultValue={status} className="field__input">
            {Object.entries(statuses).map(([value, key]) => <option key={value} value={value}>{t(key)}</option>)}
          </select>
          <label htmlFor="correction-reference" className="field__label">{t("correctionReferenceSearch")}</label>
          <input id="correction-reference" name="reference" defaultValue={reference} maxLength={36} className="field__input" autoComplete="off" />
          <button className="button button--secondary" type="submit">{t("recoveryApply")}</button>
        </form>
      </Card>
      {invalid && <ErrorNote title={t("correctionInvalidReference")} />}
      {result && <Card title={t("correctionRegister")}>
        {result.items.length === 0 && <p className="muted">{t("correctionNoResults")}</p>}
        {result.items.map(item => <div className="suggestion" key={item.case_id}>
          <div className="suggestion__head">
            <div style={{minWidth:0, overflowWrap:"anywhere"}}>
              <Link href={`/exceptions/correction/${item.case_id}`} className="suggestion__name">{t("correctionRevision")} {item.revision} · {item.case_id}</Link>
              <p className="small muted">{t("correctionSource")}: {item.source_case_id}</p>
              <p className="small muted">{new Date(item.created_at).toISOString()}</p>
            </div>
            <SeverityBadge severity={item.review_status === "pending" ? "warning" : "neutral"}>{t(statuses[item.review_status])}</SeverityBadge>
          </div>
        </div>)}
        <div className="suggestion__actions">
          {offset > 0 && <Link className="button button--secondary" href={href(Math.max(0,offset-25))}>{t("recoveryPrevious")}</Link>}
          {result.has_more && offset < 10000 && <Link className="button button--secondary" href={href(offset+25)}>{t("recoveryNext")}</Link>}
        </div>
      </Card>}
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
