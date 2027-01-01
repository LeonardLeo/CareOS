import Link from "next/link";
import { Card, ErrorNote, SeverityBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";
const reasons = {
  account_unavailable: "recoveryAccount", unlinked_evidence: "recoveryUnlinked",
  delivery_refused: "recoveryRefused", other: "recoveryOther",
} as const;

export default async function RecoveryHistoryPage({ searchParams }: {
  searchParams: Promise<{ status?: string; reference?: string; offset?: string }>;
}) {
  const session = await getSession();
  if (!session) return null;
  const t = translatorFor(await getLocale());
  const query = await searchParams;
  const status = ["open", "closed", "all"].includes(query.status ?? "") ? query.status! : "all";
  const reference = (query.reference ?? "").trim();
  const numericOffset = Number(query.offset ?? 0);
  const offset = Number.isSafeInteger(numericOffset) ? Math.max(0, Math.min(10000, numericOffset)) : 0;
  const href = (next: number) => "/exceptions/recovery?" + new URLSearchParams({status, reference, offset: String(next)});
  try {
    const result = await api.recoveryCases(session.token, status, reference, offset);
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("recoveryHistory")}</h1><p className="page-subtitle">{t("recoveryNotice")}</p></div>
        <Link href="/exceptions" className="button button--secondary">{t("offlineReviewBack")}</Link>
      </header>
      <Card title={t("recoveryFilter")}>
        <form className="stack" method="get">
          <label htmlFor="status" className="field__label">{t("recoveryFilter")}</label>
          <select id="status" name="status" defaultValue={status} className="field__input">
            <option value="all">{t("recoveryAll")}</option>
            <option value="open">{t("recoveryOpenCases")}</option>
            <option value="closed">{t("recoveryClosedCases")}</option>
          </select>
          <label htmlFor="reference" className="field__label">{t("recoverySearch")}</label>
          <input id="reference" name="reference" defaultValue={reference} maxLength={80} className="field__input" autoComplete="off" />
          <button className="button button--secondary" type="submit">{t("recoveryApply")}</button>
        </form>
      </Card>
      <Card title={t("recoveryHistory")}>
        {result.items.length === 0 && <p className="muted">{t("recoveryNoResults")}</p>}
        {result.items.map(item => <div className="suggestion" key={item.case_id}>
          <div className="suggestion__head">
            <div><Link href={`/exceptions/recovery/${item.case_id}`} className="suggestion__name" style={{overflowWrap:"anywhere"}}>{item.office_reference}</Link>
              <p className="small muted">{t(reasons[item.reason])} · {new Date(item.recorded_at).toISOString()}</p></div>
            <SeverityBadge severity={item.resolved_at ? "neutral" : "warning"}>{t(item.resolved_at ? "recoveryStatusClosed" : "recoveryStatusOpen")}</SeverityBadge>
          </div>
        </div>)}
        <div className="suggestion__actions">
          {offset > 0 && <Link className="button button--secondary" href={href(Math.max(0, offset-25))}>{t("recoveryPrevious")}</Link>}
          {result.has_more && offset < 10000 && <Link className="button button--secondary" href={href(offset+25)}>{t("recoveryNext")}</Link>}
        </div>
      </Card>
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
