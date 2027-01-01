import { useState } from "react";
import { api, type MyVisit } from "@/lib/api";
import type { Translator } from "@/lib/i18n";
import { readToken } from "@/lib/session";

export function AssignmentConfirmation({
  visit, online, onRefresh, t,
}: {
  visit: MyVisit;
  online: boolean;
  onRefresh: () => Promise<void>;
  t: Translator;
}) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [confirmedRevision, setConfirmedRevision] = useState<string | null>(null);

  if (visit.status === "confirmed" ||
      (confirmedRevision !== null && confirmedRevision === visit.updated_at)) {
    return <div className="note note--done" role="status">{t("assignmentConfirmed")}</div>;
  }
  if (visit.status !== "assigned" || new Date(visit.scheduled_end).getTime() <= Date.now()) {
    return null;
  }
  const revision = visit.updated_at;
  const canConfirm = online && Boolean(revision);

  async function confirm() {
    const token = readToken();
    if (!token || !revision || busy || !online) return;
    setBusy(true);
    setFailed(false);
    try {
      await api.confirmVisit(token, visit.id, revision);
      setConfirmedRevision(revision);
      await onRefresh();
    } catch {
      setFailed(true);
      await onRefresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="note note--queued" style={{ marginTop: "var(--space-3)" }}>
      <div className="note__title">{t("assignmentPending")}</div>
      <p className="small">{t("confirmationHelp")}</p>
      {!canConfirm && <p className="small">{t("confirmationNeedsConnection")}</p>}
      {failed && <p className="small" role="alert">{t("confirmationFailed")}</p>}
      <button className="action action--secondary" type="button" disabled={!canConfirm || busy}
        style={{ marginTop: "var(--space-3)" }} onClick={() => void confirm()}>
        {busy ? t("confirmingAssignment") : t("confirmAssignment")}
      </button>
    </div>
  );
}
