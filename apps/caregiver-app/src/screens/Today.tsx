import { useState } from "react";
import { ScheduleChanges } from "@/components/ScheduleChanges";
import { AssignmentConfirmation } from "@/components/AssignmentConfirmation";
import type { MyVisit } from "@/lib/api";
import type { Translator } from "@/lib/i18n";
import type { OutboxAction } from "@/lib/outbox";
import { isSameLocalDay, splitByToday } from "@/lib/schedule";

/**
 * Today's schedule.
 *
 * Sorted by start time and nothing else, because the only question this screen answers is
 * "where am I going next". The next incomplete visit is the one loud card; completed visits
 * stay in the list rather than disappearing, so a caregiver can confirm what they have already
 * done without navigating anywhere.
 *
 * A queued action shows on its visit rather than only in the connection bar. The bar answers
 * "is anything unsent", this answers "is *this visit* unsent", and at the end of a shift the
 * second question is the one being asked.
 */
function timeOf(iso: string, locale: string): string {
  return new Date(iso).toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit" });
}

function stateOf(
  visit: MyVisit,
  queued: OutboxAction[],
): "queued" | "done" | "active" | "upcoming" {
  if (queued.some((a) =>
    a.visitId === visit.id && !a.reviewOnly
    && (a.assignmentEpoch ?? 0) === (visit.assignment_epoch ?? 0),
  )) return "queued";
  if (visit.clock_out_time) return "done";
  if (visit.clock_in_time) return "active";
  return "upcoming";
}

export function Today({
  visits,
  queued,
  cachedAt,
  online,
  onRefresh,
  onOpen,
  onSignOut,
  t,
  locale,
}: {
  visits: MyVisit[];
  queued: OutboxAction[];
  cachedAt: string | null;
  online: boolean;
  onRefresh: () => Promise<void>;
  onOpen: (visit: MyVisit) => void;
  onSignOut: () => void;
  t: Translator;
  locale: string;
}) {
  const [noticeRefresh,setNoticeRefresh]=useState(0);
  const { today: ordered } = splitByToday(visits);
  const upcoming = visits.filter((v) => !isSameLocalDay(v.scheduled_start) &&
    new Date(v.scheduled_start).getTime() > Date.now() &&
    ["assigned", "confirmed"].includes(v.status)).sort((a, b) => a.scheduled_start.localeCompare(b.scheduled_start));
  const nextId = ordered.find((v) => !v.clock_out_time)?.id ?? null;

  return (
    <>
      <header className="topbar">
        <div className="topbar__brand">
          {t("appName")}
          <span>{t("appSubtitle")}</span>
        </div>
        <button className="iconbutton" type="button" onClick={onSignOut}>
          {t("signOut")}
        </button>
      </header>

      <div className="page">
        <h1 className="page__title">{t("today")}</h1>
        {/* The date is shown whether or not the data is cached. How stale the schedule is and
            which day it covers are different questions, and the second one is the one a
            caregiver looking at a list of times needs answered. */}
        <p className="page__sub">
          {new Date().toLocaleDateString(locale, {
            weekday: "long",
            month: "long",
            day: "numeric",
          })}
          {cachedAt ? ` · ${t("scheduleFrom", { time: timeOf(cachedAt, locale) })}` : ""}
        </p>

        {cachedAt && (
          <div className="note note--queued" style={{ marginBottom: "var(--space-4)" }}>
            {t("showingCached")}
          </div>
        )}

        <button className="action action--secondary" type="button" onClick={() => {setNoticeRefresh(n=>n+1);void onRefresh();}} style={{ marginBottom: "var(--space-4)" }}>{t("refreshSchedule")}</button>
        <ScheduleChanges online={online} refreshSignal={noticeRefresh} t={t} locale={locale}/>
        {ordered.length === 0 ? (
          <div className="note">{t("noVisitsToday")}</div>
        ) : (
          <div className="stack">
            {ordered.map((visit) => {
              const state = stateOf(visit, queued);
              const modifier =
                state === "queued"
                  ? "visit--queued"
                  : state === "done"
                    ? "visit--done"
                    : visit.id === nextId
                      ? "visit--next"
                      : "";
              return (
                <button
                  key={visit.id}
                  className={`visit ${modifier}`}
                  type="button"
                  onClick={() => onOpen(visit)}
                >
                  <div className="visit__time">
                    {timeOf(visit.scheduled_start, locale)} – {timeOf(visit.scheduled_end, locale)}
                  </div>
                  <div className="visit__name">{visit.client.legal_name}</div>
                  <div className="visit__meta">
                    {visit.client.address ?? t("noAddress")}
                  </div>
                  <div className="visit__meta">
                    {state === "upcoming" && visit.status === "assigned" && <span className="chip chip--queued">{t("assignmentPending")}</span>}
                    {state === "upcoming" && visit.status === "confirmed" && <span className="chip chip--done">{t("assignmentConfirmed")}</span>}
                    {state === "queued" && <span className="chip chip--queued">{t("willSync")}</span>}
                    {state === "done" && <span className="chip chip--done">{t("visitComplete")}</span>}
                    {state === "active" && visit.clock_in_time && (
                      <span className="chip chip--done">
                        {t("clockedInAt", { time: timeOf(visit.clock_in_time, locale) })}
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        )}

        {/* Says the quiet part out loud: the app is holding days this screen is not showing.
            Without it, a caregiver whose today is empty cannot tell an empty day from an app
            that failed to load anything. */}
        {upcoming.length > 0 && (
          <section style={{ marginTop: "var(--space-4)" }}>
            <h2 className="page__title">{t("upcomingAssignments")}</h2>
            <div className="stack">
              {upcoming.map((visit) => (
                <div className="card" key={visit.id}>
                  <div className="card__label">{new Date(visit.scheduled_start).toLocaleDateString(locale, { weekday: "long", month: "short", day: "numeric" })}</div>
                  <div>{timeOf(visit.scheduled_start, locale)} – {timeOf(visit.scheduled_end, locale)}</div>
                  <strong>{visit.client.legal_name}</strong>
                  <AssignmentConfirmation visit={visit} online={online} onRefresh={onRefresh} t={t} />
                </div>
              ))}
            </div>
          </section>
        )}
      </div>
    </>
  );
}
