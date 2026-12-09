/**
 * English and Spanish strings for the admin app.
 *
 * `02_Product_Requirements_Document.md` requires English and Spanish at MVP, and
 * `09_UX_Design_and_User_Flows.md` design principle 6 warns specifically against hardcoded
 * string concatenation. So every entry is a whole sentence keyed by meaning, and anything
 * variable is interpolated by named token — never assembled from fragments, because Spanish
 * will not agree with English on word order, gender, or pluralization.
 *
 * The same shape as the caregiver app's `i18n.ts` on purpose. Two apps with two different
 * translation idioms is how one of them stops being maintained.
 *
 * **The Spanish here is shipping copy, not placeholder.** A dictionary half-filled with
 * English strings marked "TODO" renders as an app that switches language mid-screen, which is
 * worse than one that only speaks English. Two things keep that from happening quietly: `ES` is
 * annotated `Record<StringKey, string>`, so a key added here and forgotten there is a compile
 * error, and `npm run i18n:check` — wired into CI — fails on user-facing text that never
 * reached this file at all. `missingKeys()` and `identicalToEnglish()` are exported for a
 * runtime check; nothing calls them today, and the compiler covers the first of the two.
 *
 * Scheduling and compliance vocabulary is chosen for a US home-care agency whose bilingual
 * staff are usually speakers of Latin American Spanish, so "horario" rather than "agenda" for
 * a work schedule, and "cuidador" rather than "cuidadora" as the neutral job title used in
 * the caregiver app already.
 */

export type Locale = "en" | "es";

export const LOCALES: readonly Locale[] = ["en", "es"] as const;

export const LOCALE_LABEL: Record<Locale, string> = {
  // Each in its own language: someone looking for Spanish is looking for the word "Español",
  // not for "Spanish" written in a language they are trying to leave.
  en: "English",
  es: "Español",
};

const EN = {
    appName: "CareOS",
    appSubtitle: "Agency admin",

    // --- Navigation and shell
    navDashboard: "Dashboard",
    navScheduling: "Scheduling",
    navClients: "Clients",
    navExceptions: "Exceptions",
    navRecruiting: "Recruiting",
    navCredentialing: "Credentialing",
    navAvailability: "Availability",
    navAssignmentRisks: "Assignment risks",
    availabilitySubtitle: "Record confirmed availability and unavailable periods in UTC. Gaps between intervals are unknown, not unavailable.",
    availabilityRoster: "Choose a caregiver",
    availabilitySelect: "View availability",
    availabilityRecorded: "Recorded intervals",
    availabilityEmpty: "No availability recorded",
    availabilityEmptyDetail: "Confirm directly with the caregiver before assigning visits.",
    availabilityStart: "Start (UTC)",
    availabilityEnd: "End (UTC)",
    availabilityAvailable: "Available",
    availabilityUnavailable: "Unavailable",
    availabilityAdd: "Add interval",
    availabilityManage: "Availability tools",
    seriesTitle: "Weekly availability pattern",
    seriesSubtitle: "Create dated intervals for up to 90 days. All times are UTC. Existing records are preserved.",
    seriesFirst: "First date (UTC)",
    seriesStart: "Daily start (UTC)",
    seriesEnd: "Daily end (UTC)",
    scheduleVisitDetails: "Visit details",
    scheduleVisibleVisits: "{count} visits in this window",
    scheduleNoPayer: "No payer recorded",
    scheduleUnknownCaregiver: "Assigned caregiver",
    seriesLast: "Last date (UTC)",
    seriesWeekdays: "Repeat on",
    seriesOvernight: "An end time earlier than the start continues into the next day. Equal times are not allowed.",
    seriesOverlap: "This pattern overlaps recorded availability. Adjust the pattern or remove the conflicting intervals.",
    seriesInvalid: "Choose a valid date range of up to 90 days and at least one matching weekday, with different start and end times.",
    seriesPreviewCount: "Intervals to add: {count}",
    seriesPreviewRange: "First start: {first}. Last end: {last} (UTC).",
    seriesPreviewEmpty: "Select dates and weekdays to preview the intervals.",
    seriesSave: "Save weekly intervals",
    leaveTitle: "Record leave or an absence",
    leaveSubtitle: "Override availability for a specific period. Review the effect before saving.",
    leaveStart: "Absence starts (UTC)",
    leaveEnd: "Absence ends (UTC)",
    leaveInvalid: "Enter a valid absence period ending after it starts.",
    leavePreview: "{affected} existing intervals affected; {total} intervals after saving.",
    leavePreserved: "Availability outside the absence is preserved. Any assigned visits remain in place for review.",
    leaveConfirm: "I understand this replaces availability within the selected absence period.",
    leaveSave: "Record absence",
    availabilityRemove: "Remove interval",
    availabilitySaved: "Availability updated. Existing assignments were not changed.",
    availabilityError: "Could not update availability. Check the interval or reload before retrying.",
    availabilityReadOnly: "This account has read-only access.",
    availabilityLimit: "Maximum 100 intervals. Remove old intervals before adding more.",
    riskSubtitle: "Review upcoming assigned visits against current assignment checks. This review never cancels visits or blocks clock-in or clock-out.",
    riskHorizon: "Review horizon (days)",
    riskReview: "Review",
    riskPage: "{scanned} assignments scanned on this page. {count} flagged.",
    riskEmpty: "No assignment failures found on this page",
    riskEmptyDetail: "Other pages may contain failures. Unknown availability and travel feasibility still need confirmation.",
    riskReason: "Reason",
    riskPrevious: "Previous page",
    riskNext: "Next page",
    riskReviewAvailability: "Review availability",
    riskReviewReplacement: "Review replacement",
    replacementTitle: "Replace caregiver",
    replacementSubtitle: "Review eligible alternatives before changing this assignment. Existing care remains assigned until a replacement is saved.",
    replacementCurrent: "Current assignment",
    replacementAlternatives: "Eligible alternatives",
    replacementReason: "Reason for replacement",
    replacementConfirm: "I have confirmed availability, travel and the care handover.",
    replacementAction: "Replace with {name}",
    replacementUnavailable: "This visit cannot be reassigned here.",
    replacementEmpty: "No eligible alternative found",
    replacementEmptyDetail: "The existing assignment has not changed. Review coverage with the care team.",
    replacementSaved: "Replacement saved. Confirm the updated handover with the care team.",
    replacementError: "Replacement was not saved. Review the current assignment and try again.",
    replacementBack: "Back to assignment risks",
    replacementVisit: "Visit reference",
    replacementStatus: "Visit status",
    riskRefreshNotice: "Results reflect the current schedule; changes between pages can affect the review.",
    riskCouldNotLoad: "Could not load assignment risks.",
    riskNoAccess: "Your role does not have access to assignment risks.",
    navCompliance: "Compliance",
    navUsers: "Users",
    navGroupOverview: "Overview",
    navGroupOperations: "Operations",
    navGroupWorkforce: "Workforce",
    navGroupAdmin: "Admin",
    navMain: "Main",
    navMenu: "Menu",
    pendingConfirmationTitle: "Awaiting caregiver confirmation",
    pendingConfirmationSubtitle: "Upcoming assigned visits in the displayed seven-day window. Confirmation is not proof of care or eligibility.",
    pendingConfirmationEmpty: "No upcoming assignments awaiting confirmation",
    pendingConfirmationAction: "Review assignment",
    recoveryHistory: "Recovery case history",
    recoverySearch: "Find by exact office reference",
    recoveryFilter: "Case status",
    recoveryAll: "All reports",
    recoveryOpenCases: "Open reports",
    recoveryClosedCases: "Closed reports",
    recoveryApply: "Apply filters",
    recoveryNoResults: "No matching recovery reports",
    recoveryPrevious: "Previous page",
    recoveryNext: "Next page",
    recoveryDisposition: "Administrative disposition",
    recoveryExternalFollowup: "External follow-up arranged",
    recoveryUnavailable: "Evidence unavailable",
    recoveryDuplicate: "Duplicate report",
    recoveryCorrection: "Referred for separate correction review",
    recoveryLegacyClosure: "Legacy closure — disposition not recorded",
    recoveryTimeline: "Investigation and custody log",
    recoveryEventAdd: "Record investigation event",
    recoveryEventKind: "Event type",
    recoveryPreservation: "Preservation requested",
    recoveryArtifact: "External artifact registered",
    recoveryTransfer: "External transfer recorded",
    recoveryInvestigation: "Investigation note",
    recoveryArtifactRef: "External artifact reference",
    recoveryDigest: "Reported SHA-256 digest",
    recoveryCustodian: "External custodian reference",
    recoveryPreviousCustodian: "Previous custodian reference (transfer only)",
    recoveryCustodyNotice: "Record only metadata from an approved external process. CareOS does not store the file, verify its digest, or authenticate its provenance.",
    recoveryEventError: "Event not confirmed. Your entries are still here; retry unchanged if delivery is uncertain.",
    recoverySubmitting: "Submitting…",
    recoveryNoEvents: "No investigation events recorded.",
    recoveryTruncated: "Showing the latest 200 events. Earlier entries remain in the audit trail.",
    recoveryStatusOpen: "Open",
    recoveryStatusClosed: "Closed",
    correctionRegister: "Correction register",
    correctionCurrent: "Current revisions",
    correctionAll: "All revisions",
    correctionSuperseded: "Superseded",
    correctionRevision: "Revision",
    correctionReferenceSearch: "Find by exact correction or source case ID",
    correctionNoResults: "No matching correction proposals",
    correctionPrevious: "Previous revision",
    correctionReplacement: "Replacement revision",
    correctionSupersede: "Create replacement proposal",
    correctionSupersessionReason: "Reason for replacing this proposal (required)",
    correctionSupersessionNotice: "The previous proposal and any decision remain in history. The replacement requires a new independent review and does not apply a correction.",
    correctionHistorical: "Historical decision — not a current endorsement",
    correctionSourceHistory: "All revisions of this source",
    correctionInvalidReference: "Enter a valid case UUID.",
    correctionTitle: "Independent EVV correction review",
    correctionRequest: "Request separate correction review",
    correctionOpen: "Open correction review",
    correctionNotice: "A proposal and its review do not change accepted EVV, payment, claims or vendor transmission. Endorsement means external review only.",
    correctionIn: "Proposed clock-in (UTC)",
    correctionOut: "Proposed clock-out (UTC)",
    correctionTimeHelp: "Enter an ISO 8601 timestamp with timezone, e.g. 2026-01-05T09:00:00Z.",
    correctionReason: "Reason and supporting reference (required)",
    correctionConfirm: "I understand this is a review-only proposal or decision, not an EVV correction.",
    correctionBaseline: "Accepted record at proposal time",
    correctionProposed: "Proposed care times — unverified",
    correctionScheduledStart: "Scheduled start",
    correctionScheduledEnd: "Scheduled end",
    correctionAcceptedIn: "Recorded clock-in",
    correctionAcceptedOut: "Recorded clock-out",
    correctionTransmission: "Transmission status",
    correctionDecision: "Independent decision",
    correctionEndorse: "Endorse for external review only",
    correctionReject: "Reject proposal",
    correctionDecisionNote: "Decision rationale (required)",
    correctionSubmitDecision: "Record independent decision",
    correctionPending: "Awaiting independent review",
    correctionSelfReview: "A different authorized staff member must decide this proposal.",
    correctionError: "Submission not confirmed. Check the source case, time values and permissions; a changed baseline cannot be endorsed. Your entries remain here while this page is open.",
    correctionSource: "Source evidence case",
    correctionRequester: "Requested by",
    correctionReviewer: "Reviewed by",
    correctionVisitStatus: "Visit status",
    correctionAssignedCaregiver: "Assigned caregiver at proposal time",
    correctionIdentityNotice: "These proposed times do not establish who provided care. Review the original evidence and any assignment conflict separately.",
    correctionNoEVV: "No accepted EVV record",
    recoveryTitle: "Assisted offline evidence recovery",
    recoveryNew: "Record recovery report",
    recoveryOpen: "Open recovery report",
    recoveryNotice: "This records a staff report only. It does not recover device data, identify a caregiver, accept visit times, or change payment.",
    recoveryReference: "Office case reference",
    recoveryReferenceHelp: "Use a stable internal ticket reference (8–80 letters, numbers, dots, underscores or hyphens). Reuse it if delivery is uncertain.",
    recoveryDeviceReference: "Device action reference (if known)",
    recoveryVisit: "Visit UUID (if independently identified)",
    recoveryReason: "Reason assistance is needed",
    recoveryAccount: "Account unavailable",
    recoveryUnlinked: "Unlinked legacy evidence",
    recoveryRefused: "Delivery refused",
    recoveryOther: "Other",
    recoveryNote: "Recovery context and next steps",
    recoveryNoteHelp: "Record only the minimum necessary. Do not enter passwords, coordinates, medical details or client names.",
    recoveryConfirm: "I understand this is an unverified staff report, not accepted evidence.",
    recoveryRecordedBy: "Staff member who recorded the report",
    recoveryRecordedAt: "Recorded at",
    recoveryError: "Report not confirmed. Check the details and reuse the same office reference when retrying.",
    recoveryUnknown: "Not established",
    recoveryOutcome: "Documented outcome (required)",
    recoveryCloseNotice: "Close only after recording the next step or outcome. Closing does not establish recovery or change accepted EVV.",
    recoveryClose: "Document outcome and close report",
    recoveryClosed: "Report closed administratively. This does not establish recovery or change accepted EVV.",
    offlineReviewTitle: "Disputed offline care evidence",
    offlineReviewAction: "Review submitted evidence",
    offlineReviewNotice: "A review receipt does not establish that care was delivered. The current assignment and EVV record are unchanged.",
    offlineReviewCaptured: "Reported capture time (UTC)",
    offlineReviewReceived: "Server received (UTC)",
    offlineReviewReference: "Review receipt",
    offlineReviewVisit: "Visit reference",
    offlineReviewCaregiver: "Submitting caregiver",
    offlineReviewEpoch: "Reported assignment generation",
    offlineReviewReceivedEpoch: "Server generation when received",
    offlineReviewEpochUnknown: "Not recorded",
    offlineReviewEpochExplanation: "Different generations indicate a changed assignment. They do not verify that care was provided.",
    offlineReviewMethod: "Reported capture method",
    offlineReviewLocation: "Reported coordinates",
    offlineReviewReason: "Reported location exception",
    offlineReviewClockIn: "Clock-in claim",
    offlineReviewClockOut: "Clock-out claim",
    offlineReviewClose: "Record review and close case",
    offlineReviewBack: "Back to exceptions",
    offlineReviewReadOnly: "Read-only review",
    offlineReviewClosed: "Review closed. This does not change accepted EVV.",
    workforceRiskLabel: "Assignment eligibility changed",
    workforceConfirmationLabel: "Confirmation due",
    workforceReviewNotice: "This warning is checked periodically. It will return if the underlying issue remains.",
    workforceOpenVisit: "Review visit",
    queueLimited: "Showing {shown} of {total} open exceptions, most urgent first.",
    skipToContent: "Skip to content",
    signOut: "Sign out",
    language: "Language",
    changeLanguage: "Change language",

    // --- Roles
    roleOwnerAdmin: "Owner / Admin",
    roleScheduler: "Scheduler",
    roleClinicalSupervisor: "Clinical Supervisor",
    roleCaregiver: "Caregiver",
    roleBillingRcm: "Billing / RCM",
    roleAuditor: "Auditor",

    // --- Sign in
    signIn: "Sign in",
    signInTitle: "Sign in to CareOS",
    email: "Email",
    password: "Password",
    signingIn: "Signing in…",
    signInFailed: "That email and password did not match. Please try again.",
    signInDisabled: "This account has been disabled. Contact your agency administrator.",
    signInUnavailable: "Could not sign in. Please try again.",
    mfaNotice:
      "Multi-factor authentication is required for owner, scheduler, clinical supervisor and billing roles before production use.",

    // --- Dashboard
    dashboardTitle: "Dashboard",
    coverageTitle: "Coverage",
    coverageCaption: "Assigned visits as a share of scheduled visits",
    openExceptions: "Open exceptions",
    unfilledVisits: "Unfilled visits",
    expiringCredentials: "Expiring credentials",
    activeCaregivers: "Active caregivers",
    last30Days: "Last 30 days",


    // --- Dashboard
    dashboardSubtitle: "Operational health across your agency.",
    needsAttention: "Needs attention",
    nothingNeedsAction: "Nothing needs action today",
    itemsNeedAction: "items need action",
    allClearDetail:
      "Every shift is covered, no credential has lapsed, and every caregiver is screened.",
    countUnfilled: "{count} unfilled",
    countExpiredCredential_one: "{count} expired credential",
    countExpiredCredential_other: "{count} expired credentials",
    countUnscreened: "{count} unscreened",
    coverageSubtitle: "Upcoming visits with a caregiver assigned",
    shiftsCovered: "Shifts covered",
    shiftsCoveredCaption:
      "A visit without a caregiver at its start time becomes a missed visit — and, for Medicaid clients, an EVV compliance exception.",
    caregiversCleared: "Caregivers cleared to work",
    caregiversClearedCaption:
      "Only caregivers with a cleared OIG/GSA exclusion check may be scheduled for publicly-funded visits.",
    scheduledVisits: "Scheduled visits",
    last14DaysPlotted: "Last 14 days plotted",
    expiringIn60Days: "Expiring in 60 days",
    unfilledNext72h: "Unfilled, next 72h",
    shiftsNeedingCaregiver: "Shifts needing a caregiver",
    next72SoonestFirst: "Next 72 hours, soonest first",
    openBoard: "Open board",
    everyShiftAssigned: "Every upcoming shift is assigned",
    nothingNext72: "Nothing needs attention in the next 72 hours.",
    unfilledNext72Caption: "Unfilled shifts, next 72 hours",
    credentialsNeedingRenewal: "Credentials needing renewal",
    expiredBlockAssignment: "Expired credentials block assignment immediately",
    viewAll: "View all",
    noCredentialsExpiring60: "No credentials expiring in the next 60 days",
    credentialsExpiring60Caption: "Credentials expiring within 60 days",
    colWhen: "When",
    colService: "Service",
    colCaregiver: "Caregiver",
    colCredential: "Credential",
    colExpires: "Expires",
    colStatus: "Status",
    noServiceCode: "No code",
    fill: "Fill",
    daysCount: "{count} days",
    sevenDays: "7 days",
    couldNotLoadDashboard: "Could not load the dashboard.",
    checkApiReachable: "Check that the CareOS API is running and reachable at CAREOS_API_URL.",

    // --- Scheduling
    schedulingTitle: "Scheduling",
    schedulingSubtitle: "Unfilled shifts over the next two weeks, most urgent first.",
    caregiverAssignedNote: "The caregiver has been assigned to that visit.",
    couldNotAssign: "That caregiver could not be assigned",
    next7Days: "Next 7 days",
    next7DaysSubtitle:
      "Each mark is a visit, positioned by time of day. Clusters of unfilled visits show up as vertical runs.",
    unfilledShifts: "Unfilled shifts",
    soonestFirst: "Soonest first",
    noUnfilledShifts: "No unfilled shifts",
    everyVisitAssigned2Weeks: "Every visit in the next two weeks has a caregiver assigned.",
    unfilledShifts2WeeksCaption: "Unfilled shifts in the next two weeks",
    selectUnfilledShift: "Select an unfilled shift",
    selectShiftDetail: "Ranked caregivers and the reasoning behind each score will appear here.",
    nobodyCanTakeVisit: "No eligible candidates found",
    nobodyCanTakeDetail:
      "Check for overlapping bookings, missing qualifications and screening restrictions. Caregiver availability is not verified by this search.",
    suggestions: "Suggestions",
    onlyCompliantListed: "{when} · listed caregivers passed the configured assignment checks. Confirm availability and travel before assigning.",
    factorsConsidered: "{count} factors considered",
    assignNamed: "Assign {name}",
    couldNotLoadScheduling: "Could not load scheduling data.",

    gapQueue: "Unfilled visits",
    noGaps: "Every scheduled visit has a caregiver assigned.",
    suggestedCaregivers: "Suggested caregivers",
    assign: "Assign",
    assigning: "Assigning…",
    assigned: "Assigned",
    whyThisSuggestion: "Why this caregiver",
    matchScore: "Match score",
    timeline: "Schedule",
    unassigned: "Unassigned",

    // --- Clients
    clientsTitle: "Clients",
    newClientSubtitle:
      "Date of birth and street address are encrypted before they are stored. Coordinates are held separately and coarsely, because the visit geofence rule computes against them.",
    clientDetails: "Client details",
    streetAddress: "Street address",
    latitude: "Latitude",
    longitude: "Longitude",
    serviceStateHint: "Selects the EVV aggregator and the compliance rule set that apply.",
    primaryPayer: "Primary payer",
    payerMedicaidWaiver: "Medicaid waiver",
    payerMedicareAdvantage: "Medicare Advantage",
    payerPrivatePay: "Private pay",
    payerOther: "Other",
    primaryPayerHint:
      "Publicly-funded payers require a cleared OIG/GSA exclusion check before any caregiver can be assigned.",

    newClient: "New client",
    createClient: "Create client",
    creating: "Creating…",
    clientName: "Legal name",
    clientDob: "Date of birth",
    clientAddress: "Address",
    serviceState: "Service state",
    payerType: "Payer type",
    carePlans: "Care plans",
    backToClients: "Back to clients",
    generated: "Generated",
    couldNotCompleteStep: "Could not complete that step",
    step1CarePlan: "1. Care plan",
    step2GenerateVisits: "2. Generate visits",
    existingPlans_one: "{count} existing plan — creating another adds to them",
    existingPlans_other: "{count} existing plans — creating another adds to them",
    authorizedTasksAndRecurrence: "Authorized tasks and how often visits recur",
    recurrence: "Recurrence",
    recurDaily30: "Daily, 30 visits",
    recurMwf24: "Mon / Wed / Fri, 24 visits",
    recurWeekdays40: "Weekdays, 40 visits",
    recurWeekends16: "Weekends, 16 visits",
    startHour: "Start hour",
    effectiveFrom: "Effective from",
    serviceCode: "Service code",
    serviceCodeHint:
      "Must exist in the reference table for this state and payer. Codes vary by state and waiver program, so an unconfigured code is rejected with an explanation rather than silently accepted.",
    authorizedTask: "Authorized task",
    credentialTaskRequires: "Credential this task requires",
    credentialTaskHint:
      "Used by shift matching: a caregiver without a valid credential of this type is not suggested.",
    createCarePlan: "Create care plan",
    generateVisitsSubtitle: "Materialize the recurrence into concrete, assignable visits",
    createCarePlanFirst:
      "Create a care plan first. Its recurrence rule is what visits are generated from.",
    from: "From",
    to: "To",
    visitLengthMinutes: "Visit length (minutes)",
    safeToRerun:
      "Safe to re-run: visits already generated for the same start time are not duplicated.",
    couldNotLoadClient: "Could not load this client.",
    clientLabel: "Client",

    noCarePlans: "No care plan yet. A visit cannot be scheduled without one.",
    authorizedTasks: "Authorized tasks",
    generateVisits: "Generate visits",
    noClients: "No clients yet.",

    clientsSubtitle:
      "People your agency serves. Each needs a care plan before visits can be generated.",
    addClient: "Add client",
    created: "Created",
    clientAddedNext: "Client added. Create a care plan next so visits can be generated.",
    carePlan: "Care plan",
    couldNotSaveClient: "Could not save that client",
    roster: "Roster",
    noClientsYet: "No clients yet",
    noClientsDetail:
      "Add a client, give them a care plan, then generate their recurring visits.",
    clientRoster: "Client roster",
    clientCount_one: "{count} client",
    clientCount_other: "{count} clients",
    colName: "Name",
    colState: "State",
    colPayer: "Payer",
    colAdded: "Added",
    couldNotLoadClients: "Could not load clients.",

    // --- Exceptions
    exceptionsTitle: "Compliance exceptions",
    exceptionsSubtitle:
      "Open findings from the rules engine and the EVV transmission worker. Critical items block billing or mean a caregiver cannot legally work the visit.",
    resolved: "Resolved",
    exceptionClosedNote: "That exception has been closed and the action recorded in the audit log.",
    markResolved: "Mark resolved",
    couldNotResolveException: "Could not resolve that exception",
    open: "Open",
    critical: "Critical",
    blocksBillingOrScheduling: "Requires prompt review; not every critical report blocks billing or scheduling",
    warning: "Warning",
    info: "Info",
    queue: "Queue",
    queueSubtitle:
      "Most severe first, then oldest first — an exception that has sat for a week outranks one raised an hour ago",
    noOpenExceptions: "No open compliance exceptions",
    noOpenExceptionsDetail:
      "Every visit's EVV record, credentials and screening are in order. This queue is empty most of the time — that is the intended state, not a missing page.",
    whatWasDone: "What was done? (optional)",
    resolutionNote: "Resolution note",
    couldNotLoadExceptions: "Could not load the exception queue.",

    noExceptions: "No open exceptions.",
    resolve: "Resolve",
    resolving: "Resolving…",
    resolution: "How was this resolved?",
    raisedOn: "Raised {date}",
    severity: "Severity",

    outOf100MatchScore: "out of 100 match score",
    noVisits: "No visits",
    unfilled: "Unfilled",
    // --- Recruiting
    recruitingSubtitle: "Pipeline health and applicant ranking.",
    funnelSubtitle:
      "Counts are cumulative — someone hired also passed screening — so conversion measures progression, not who is sitting in a stage.",
    jobPostings: "Job postings",
    noJobPostings: "No job postings yet",
    createOneToCollect: "Create one to start collecting applicants.",
    rankingSubtitle:
      "Ranked on certification match, proximity to open shifts, and availability. Protected attributes are never used.",
    noApplicantsForPosting: "No applicants yet for this posting",
    any: "Any",
    notRanked: "Not ranked",
    rankingShadowSubtitle:
      "Scored on certification match, proximity to open shifts, and availability. Protected attributes are never used. Scores are recorded and not shown during the shadow period.",
    rankingShadowTitle: "AI ranking is not being shown",
    rankingShadowBody:
      "Scores are being computed and recorded, and deliberately not displayed, until a bias audit has run on this agency's own hiring outcomes. Applicants below are in the order they applied.",
    couldNotLoadRecruiting: "Could not load recruiting data.",

    recruitingTitle: "Recruiting",
    postingCount: "{count} total",
    colTitle: "Title",
    colRequiredCredentials: "Required credentials",
    viewing: "Viewing",
    viewApplicants: "View applicants",
    applicantsFor: "Applicants — {posting}",
    viaSource: "via {source}",
    claimsCredentials: " · claims {credentials}",
    rankedByModel:
      "Ranked by model {version}. Scores are advisory — hiring decisions remain with your team.",

    funnel: "Applicant funnel",
    applicants: "Applicants",
    stage: "Stage",
    noApplicants: "No applicants yet.",

    // --- Credentialing
    credentialingTitle: "Credentialing",
    expiringSoon: "Expiring soon",
    within7Days: "Within 7 days",
    within30Days: "Within 30 days",
    within60Days: "Within 60 days",
    expired: "Expired",
    noExpiring: "No credentials are expiring in the next 60 days.",

    complianceSubtitle: "Review cadence from the compliance requirements. {outstanding} of {total} need attention.",
    reviewStanding: "Review standing",
    reviewStandingSubtitle: "A review that has never been performed is listed, not omitted",
    colOutcome: "Outcome",
    never: "Never",
    eventTriggered: "Event-triggered",
    current: "Current",
    beforeGoingLive: "Before going live",
    beforeGoingLiveBody:
      "Healthcare-compliance counsel must review the EVV and HIPAA implementation before Phase 1 launch, and the AI hiring bias audit must be run on real outcomes before ranking influences hiring decisions. Run the audit with {command}; it records its outcome here automatically.",
    couldNotLoadCompliance: "Could not load compliance data.",
    reviewHealthcareCounsel: "Healthcare compliance counsel review",
    reviewConsentLawState: "State consent-law review (ambient documentation)",
    reviewBillingCodingConsultant: "Certified billing / coding consultant review",
    reviewAiHiringBiasAudit: "AI hiring bias audit",
    reviewCmsPpsRuleReview: "CMS Home Health PPS rule review",
    reviewEvvVendorReview: "State EVV vendor assignment review",
    reviewNewStateEntry: "New state entry check",
    reviewSecurityPenetrationTest: "Security penetration test",
    // --- Credentialing
    credentialingSubtitle:
      "Renewal queue. A caregiver whose credential has expired cannot be assigned to a visit.",
    expiringWithin7: "Expiring within 7 days",
    expiringWithin30: "Expiring within 30 days",
    expiringWithin60: "Expiring within 60 days",
    noExpiredCredentials: "No expired credentials",
    nothingExpiringThisWeek: "Nothing expiring this week",
    nothingExpiringThisMonth: "Nothing expiring this month",
    nothingOn60DayHorizon: "Nothing on the 60-day horizon",
    blockingAssignmentNow: "Blocking assignment right now",
    couldNotLoadCredentialing: "Could not load credentialing data.",
    colExpiryDate: "Expiry date",

    // --- Compliance
    complianceTitle: "Compliance reviews",
    reviewType: "Review",
    lastPerformed: "Last performed",
    nextDue: "Next due",
    overdue: "Overdue",
    neverPerformed: "Never performed",

    // --- Users
    usersTitle: "Users",
    usersSubtitle:
      "Everyone who can sign in to this agency, and what each of them can reach.",
    invited: "Invited",
    canSignInNow: "They can sign in now with the password you set.",
    updated: "Updated",
    roleChangedNote: "Role changed, and the change is recorded in the audit log.",
    accessEnded: "Access ended",
    accessEndedNote:
      "Every device they were signed in on stops working on its next request, and cached client details are cleared.",
    mfaNotEnrolled: "MFA not enrolled",
    saveRole: "Save role",
    everyoneWithAccess: "Everyone with access",
    everyoneWithAccessSubtitle:
      "Role decides what each person can reach; ending sessions does not delete the account",
    noUsersYet: "No users yet",
    reasonRecorded: "Reason (recorded)",
    inviteSomeone: "Invite someone",
    theySignInWithPassword: "They sign in with the password you set here",
    sendInvitation: "Send invitation",
    ownerAdminOnly: "Owner / Admin only",
    canSeeNotChange: "Your role can see who has access but not change it.",
    initialPasswordHint:
      "At least 12 characters. Shown rather than hidden so you can pass it on without a typo — they should change it after signing in.",
    couldNotLoadUsers: "Could not load users",

    inviteUser: "Invite user",
    inviting: "Inviting…",
    role: "Role",
    changeRole: "Change role",
    endSessions: "End all sessions",
    endSessionsPrompt: "Why are you ending this user's sessions?",
    endingSessions: "Ending sessions…",
    // --- Security and MFA
    navSecurity: "Security",
    securityTitle: "Security",
    securitySubtitle:
      "Multi-factor authentication for this account. Owner/Admin, Scheduler, Clinical Supervisor and Billing/RCM are required to use it.",
    mfaRequiredBadge: "Required",
    mfaRequiredNote:
      "Your role requires multi-factor authentication. Set it up here to use the rest of CareOS.",
    mfaEnrolledBadge: "Enrolled",
    mfaEnrolledNote: "Multi-factor authentication is on for this account.",
    authenticatorApp: "Authenticator app",
    authenticatorAppSubtitle: "Any TOTP app — Google Authenticator, 1Password, Authy",
    mfaStartExplainer:
      "You will get a secret to add to your authenticator app, and ten recovery codes to keep somewhere safe.",
    mfaStart: "Set up authenticator",
    mfaReplace: "Replace authenticator",
    mfaReplaceExplainer:
      "Pairing a new device replaces the one you have now, along with your recovery codes. Enter a code from your current authenticator — or one of your recovery codes — to confirm it is you.",
    mfaCurrentCodeLabel: "Code from your current authenticator",
    mfaScanExplainer:
      "Scan this code with your authenticator app — or add the secret below by hand — then enter the six-digit code it shows.",
    mfaQrLabel: "QR code for enrolling an authenticator app",
    mfaSecretLabel: "Secret",
    mfaUriLabel: "Setup link (for password managers)",
    mfaCodeLabel: "Six-digit code",
    mfaConfirm: "Confirm and finish",
    recoveryCodes: "Recovery codes",
    recoveryCodesSubtitle: "For signing in when you do not have your phone",
    recoveryCodesPending: "Recovery codes appear when you start setting up an authenticator.",
    recoveryCodesWarning:
      "Save these now. Each one works once, and they are not shown again. Without them, a lost phone means an administrator has to reset your account.",
    shownOnce: "Shown once",
    signInCodeLabel: "Six-digit code",
    signInCodePrompt: "Enter the code from your authenticator app.",
    disableAccount: "Disable account",
    enableAccount: "Enable account",
    accountDisabled: "Account disabled",
    accountEnabled: "Account enabled",
    accountDisabledNote:
      "They are signed out everywhere and cannot sign in again until the account is enabled.",
    accountEnabledNote: "They can sign in again. Sessions ended earlier stay ended.",
    disabledBecause: "Disabled: {reason}",
    disableReasonLabel: "Reason for disabling {email}",
    endSessionsReasonLabel: "Reason for ending {email}'s sessions",
    roleForUser: "Role for {email}",
    sessionsEndedAt:
      "Sessions ended {when}. They can sign in again — this ends sessions, it does not disable the account.",
    usersOverview_one:
      "{count} account, {live} able to sign in. Ending sessions signs someone out everywhere; disabling the account also stops them signing back in.",
    usersOverview_other:
      "{count} accounts, {live} able to sign in. Ending sessions signs someone out everywhere; disabling the account also stops them signing back in.",
    you: "you",
    initialPassword: "Initial password",
    fullName: "Full name",

    // --- Sign up
    signUp: "Create an account",
    signUpNudge: "New to CareOS?",
    signUpTitle: "Set up your agency",
    haveAccount: "Already have an account?",
    stepOf: "Step {current} of {total}",
    stepAgencyLabel: "Agency",
    stepServiceLabel: "Services",
    stepAccountLabel: "Your account",
    stepAgencyTitle: "Which agency is this?",
    stepAgencySubtitle:
      "The legal name on your licence, and the states you deliver care in. The states decide which EVV aggregator and which compliance rules apply to you, so they are not a preference.",
    stepServiceTitle: "What do you deliver, and who pays for it?",
    stepServiceSubtitle:
      "Both shape the compliance rules applied to every visit. Publicly-funded payers require a cleared OIG/GSA exclusion check before a caregiver can be assigned.",
    stepAccountTitle: "Your owner account",
    stepAccountSubtitle:
      "This is the first account in your agency, and the only one that can invite the rest of your team.",
    agencyLegalName: "Legal name",
    agencyLegalNameHint: "As it appears on your state licence, not a trading name.",
    statesLegend: "States you deliver care in",
    statesHint:
      "Two-letter codes. Choose every state you operate in — each one has its own EVV aggregator and its own rules. You can change this later in your agency settings.",
    serviceLinesLegend: "Service lines",
    serviceLinesHint: "Choose every line you are licensed for.",
    serviceLineHomeCare: "Home care",
    serviceLineHomeHealth: "Home health",
    serviceLineHospice: "Hospice",
    payerTypesLegend: "Payer types you accept",
    payerTypesHint:
      "Medicaid and Medicare visits are subject to EVV and to exclusion screening. Private pay is not.",
    ownerEmailLabel: "Work email",
    ownerEmailHint:
      "You will sign in with this. Use an address you can reach — it is how you get back into the account.",
    ownerPasswordLabel: "Password",
    ownerPasswordHint:
      "At least 12 characters. Your role requires an authenticator app as well, which you will set up straight after this.",
    confirmPasswordLabel: "Repeat password",
    reviewTitle: "What you are creating",
    continueStep: "Continue",
    backStep: "Back",
    createAgencyAction: "Create agency",
    signUpFailedTitle: "Could not create your agency",
    signUpErrorEmailTaken:
      "That email address already has a CareOS account. Sign in instead, or use another address.",
    signUpErrorInvalid: "Check the highlighted fields and try again.",
    signUpErrorPasswordMismatch: "The two passwords did not match.",
    signUpErrorPasswordShort: "Use at least 12 characters.",
    signUpErrorNoStates: "Choose at least one state.",
    signUpErrorNoServiceLines: "Choose at least one service line.",
    signUpErrorNoPayers: "Choose at least one payer type.",
    signUpErrorNoName: "Enter your agency's legal name.",
    signUpErrorRateLimited:
      "Too many sign-ups from this network. Wait a few minutes and try again.",
    signUpErrorUnavailable:
      "CareOS could not be reached. Nothing was created — please try again.",
    signUpErrorExpired: "That took a while, so we cleared the form. Please start again.",
    welcomeTitle: "Your agency is set up",
    welcomeBody:
      "One step left before you can use the rest of CareOS: your role requires an authenticator app. Set it up below, then invite your team from the Users screen.",

    // --- Agency suspended
    agencySuspendedTitle: "This agency's CareOS access is suspended",
    agencySuspendedBody:
      "Nobody at your agency can sign in, including the caregiver app. Contact CareOS support to resolve it.",

    // --- Platform operator console
    platformAppSubtitle: "CareOS operations",
    platformSignInTitle: "CareOS operator sign-in",
    platformSignInSubtitle:
      "For CareOS staff. Agencies sign in at the ordinary address — this console holds no agency's records.",
    platformSignInFailed: "That email and password did not match. Please try again.",
    platformSignInDisabled: "This operator account has been disabled.",
    platformNavFleet: "Agencies",
    platformNavOperators: "Operators",
    platformNavAudit: "Access log",
    platformNavSecurity: "Security",
    platformFleetTitle: "Agencies",
    platformFleetSubtitle:
      "Every agency on CareOS, worst first. Counts and status only — this console can reach no client, caregiver, or visit record.",
    platformScopeTitle: "What this console can see",
    platformScopeBody:
      "Operational counts and status per agency, and nothing else. The database role behind these screens holds no permission on any table containing patient or caregiver information, so a query for one fails rather than returning a row. Every screen you open is recorded in the access log.",
    platformTotalAgencies: "Agencies",
    platformSuspendedAgencies: "Suspended",
    platformCriticalExceptions: "Open critical exceptions",
    platformRejectedEvv: "Agencies with rejected EVV",
    platformStalledEvv: "Agencies with EVV waiting to send",
    platformColAgency: "Agency",
    platformColStates: "States",
    platformColPeople: "People",
    platformColSchedule: "Next 7 days",
    platformColEvv: "EVV",
    platformColExceptions: "Exceptions",
    platformColCredentials: "Credentials",
    platformColActivity: "Last sign-in",
    platformStatusActive: "Active",
    platformStatusSuspended: "Suspended",
    platformNoAgencies: "No agencies yet",
    platformNoAgenciesDetail: "The first agency to sign up will appear here.",
    platformOpenAgency: "Open",
    platformAgencySubtitle: "Operational state for one agency, and the two actions CareOS can take.",
    platformBackToFleet: "Back to agencies",
    platformSectionPeople: "People",
    platformSectionSchedule: "Schedule",
    platformSectionEvv: "EVV transmission",
    platformSectionCompliance: "Compliance",
    platformUsersActive: "Users able to sign in",
    platformUsersMissingMfa: "Privileged users without MFA",
    platformOwnerAdmins: "Owner/admins",
    platformCaregiversActive: "Active caregivers",
    platformClientsActive: "Active clients",
    platformVisitsNext7: "Visits scheduled",
    platformVisitsUnfilled: "Unfilled",
    platformEvvPending: "Waiting to send",
    platformEvvTransmitted: "Sent, not acknowledged",
    platformEvvAcknowledged: "Acknowledged",
    platformEvvRejected: "Rejected",
    platformEvvOldestPending: "Oldest waiting since {when}",
    platformEvvNothingPending: "Nothing waiting to send",
    platformCredentialsExpired: "Expired credentials",
    platformCredentialsExpiring: "Expiring within 30 days",
    platformExceptionsCritical: "Critical",
    platformExceptionsWarning: "Warning",
    platformExceptionsInfo: "Info",
    platformSuspendTitle: "Suspend this agency",
    platformSuspendBody:
      "Nobody at the agency will be able to sign in, every token already issued stops working, and caregivers cannot clock in. The reason you give is shown to them and written into their own audit trail.",
    platformSuspendReasonLabel: "Reason (shown to the agency)",
    platformSuspendAction: "Suspend agency",
    platformReinstateTitle: "Reinstate this agency",
    platformReinstateBody:
      "Access is restored immediately. The note is recorded in both audit trails alongside the original reason.",
    platformReinstateNoteLabel: "Note (recorded)",
    platformReinstateAction: "Reinstate agency",
    platformSuspendedSince: "Suspended {when}",
    platformSuspendedBecause: "Reason: {reason}",
    platformSuspendedNotice: "The agency has been suspended and told why.",
    platformReinstatedNotice: "The agency is back in service.",
    platformActionFailed: "That action could not be completed",
    platformOperatorsTitle: "CareOS operators",
    platformOperatorsSubtitle:
      "Who can open this console. Platform admins can suspend an agency; support can only read.",
    platformNoOperators: "No operators yet",
    platformNoOperatorsDetail:
      "The first operator is created with database access, not from this screen.",
    platformOperatorRoleAdmin: "Platform admin",
    platformOperatorRoleSupport: "Platform support",
    platformAddOperator: "Add an operator",
    platformAddOperatorSubtitle: "They sign in with the password you set, then must enrol an authenticator.",
    platformOperatorName: "Display name",
    platformOperatorPasswordHint:
      "At least 16 characters. This account can see every agency's operational state.",
    platformCreateOperator: "Create operator",
    platformOperatorCreated: "Operator added",
    platformOperatorCreatedNote: "They can sign in now and must enrol an authenticator first.",
    platformOperatorDisabled: "Operator disabled",
    platformOperatorDisabledNote: "Their sessions stopped working on the next request they made.",
    platformOperatorEnabled: "Operator enabled",
    platformOperatorEnabledNote: "Sessions ended earlier stay ended.",
    platformDisableOperator: "Disable",
    platformEnableOperator: "Enable",
    platformOperatorAdminOnly: "Platform admins only",
    platformOperatorReadOnlyNote: "Your role can see who has access but not change it.",
    platformMfaNotEnrolled: "Authenticator not set up",
    platformNeverSignedIn: "Never signed in",
    platformLastSignIn: "Last signed in {when}",
    platformAuditTitle: "Access log",
    platformAuditSubtitle:
      "Every action and every screen an operator opened, newest first. Readable by both roles on purpose: a log only its authors can read is one nobody independent checks.",
    platformAuditEmpty: "Nothing recorded yet",
    platformColWhen: "When",
    platformColWho: "Who",
    platformColAction: "Action",
    platformColSubject: "Subject",
    platformSecuritySubtitle:
      "Multi-factor authentication for your operator account. It is required — there is no setting that turns it off.",
    platformMfaRequiredNote:
      "Set up an authenticator to use the console. Until you do, this is the only screen you can reach.",
    platformCouldNotLoad: "Could not load the operator console.",
    platformSystem: "CareOS",

    // --- Shared
    loading: "Loading…",
    none: "None",
    save: "Save",
    cancel: "Cancel",
    back: "Back",
    somethingWentWrong: "Something went wrong. Please try again.",
} as const;

export type StringKey = keyof typeof EN;

/**
 * The base name of a pluralized entry — `clientCount` for `clientCount_one` / `_other`.
 *
 * Derived from the keys rather than declared, so a new plural pair becomes callable without a
 * second list to keep in step, and a base name with no `_other` variant is a type error at the
 * call site instead of an `undefined` on screen.
 */
export type PluralKey = keyof typeof EN extends infer K
  ? K extends `${infer Base}_other`
    ? Base
    : never
  : never;

/** Anything `translate` will accept. */
export type TranslatableKey = StringKey | PluralKey;

/**
 * Spanish, typed as `Record<StringKey, string>`.
 *
 * That annotation is the guard: a key added to `EN` and forgotten here is a **compile error**,
 * not something a reviewer has to notice or a runtime check has to catch after the fact. It is
 * the same idea as the API refusing to boot when a route has no access declaration — the
 * failure lands at the moment the mistake is made, and CI already runs `tsc`.
 */
const ES: Record<StringKey, string> = {
    appName: "CareOS",
    appSubtitle: "Administración de agencia",

    navDashboard: "Panel",
    navScheduling: "Horarios",
    navClients: "Clientes",
    navExceptions: "Excepciones",
    navRecruiting: "Contratación",
    navCredentialing: "Credenciales",
    navAvailability: "Disponibilidad",
    navAssignmentRisks: "Riesgos de asignación",
    availabilitySubtitle: "Registre los períodos de disponibilidad confirmada y de indisponibilidad en UTC. Los intervalos sin datos son desconocidos, no indisponibles.",
    availabilityRoster: "Seleccione un cuidador",
    availabilitySelect: "Ver disponibilidad",
    availabilityRecorded: "Intervalos registrados",
    availabilityEmpty: "No hay disponibilidad registrada",
    availabilityEmptyDetail: "Confirme directamente con el cuidador antes de asignar visitas.",
    availabilityStart: "Inicio (UTC)",
    availabilityEnd: "Fin (UTC)",
    availabilityAvailable: "Disponible",
    availabilityUnavailable: "No disponible",
    availabilityAdd: "Añadir intervalo",
    availabilityManage: "Herramientas de disponibilidad",
    seriesTitle: "Patrón semanal de disponibilidad",
    seriesSubtitle: "Cree intervalos fechados para un máximo de 90 días. Todas las horas son UTC. Se conservan los registros existentes.",
    seriesFirst: "Primera fecha (UTC)",
    seriesStart: "Inicio diario (UTC)",
    seriesEnd: "Fin diario (UTC)",
    scheduleVisitDetails: "Detalles de las visitas",
    scheduleVisibleVisits: "{count} visitas en este período",
    scheduleNoPayer: "Sin pagador registrado",
    scheduleUnknownCaregiver: "Cuidador asignado",
    seriesLast: "Última fecha (UTC)",
    seriesWeekdays: "Repetir los días",
    seriesOvernight: "Una hora de fin anterior al inicio continúa al día siguiente. Las horas iguales no se permiten.",
    seriesOverlap: "El patrón se superpone con la disponibilidad registrada. Ajuste el patrón o elimine los intervalos en conflicto.",
    seriesInvalid: "Elija un rango válido de hasta 90 días y al menos un día de la semana coincidente, con horas de inicio y fin diferentes.",
    seriesPreviewCount: "Intervalos que se añadirán: {count}",
    seriesPreviewRange: "Primer inicio: {first}. Último fin: {last} (UTC).",
    seriesPreviewEmpty: "Seleccione fechas y días para previsualizar los intervalos.",
    seriesSave: "Guardar intervalos semanales",
    leaveTitle: "Registrar permiso o ausencia",
    leaveSubtitle: "Sustituya la disponibilidad durante un período concreto. Revise el efecto antes de guardar.",
    leaveStart: "Inicio de ausencia (UTC)",
    leaveEnd: "Fin de ausencia (UTC)",
    leaveInvalid: "Introduzca un período válido de ausencia que termine después de su inicio.",
    leavePreview: "{affected} intervalos existentes afectados; {total} intervalos después de guardar.",
    leavePreserved: "Se conserva la disponibilidad fuera de la ausencia. Las visitas asignadas se mantienen para revisión.",
    leaveConfirm: "Entiendo que esto sustituye la disponibilidad durante el período de ausencia seleccionado.",
    leaveSave: "Registrar ausencia",
    availabilityRemove: "Eliminar intervalo",
    availabilitySaved: "Disponibilidad actualizada. Las asignaciones existentes no cambiaron.",
    availabilityError: "No se pudo actualizar la disponibilidad. Revise el intervalo o vuelva a cargar la página.",
    availabilityReadOnly: "Esta cuenta solo tiene acceso de lectura.",
    availabilityLimit: "Máximo de 100 intervalos. Elimine los antiguos antes de añadir más.",
    riskSubtitle: "Revise las próximas visitas asignadas según las comprobaciones actuales. Esta revisión nunca cancela visitas ni impide registrar la entrada o salida.",
    riskHorizon: "Horizonte de revisión (días)",
    riskReview: "Revisar",
    riskPage: "{scanned} asignaciones revisadas en esta página. {count} con incidencias.",
    riskEmpty: "No se detectaron fallos de asignación en esta página",
    riskEmptyDetail: "Otras páginas pueden contener incidencias. Confirme la disponibilidad desconocida y la viabilidad del traslado.",
    riskReason: "Motivo",
    riskPrevious: "Página anterior",
    riskNext: "Página siguiente",
    riskReviewAvailability: "Revisar disponibilidad",
    riskReviewReplacement: "Revisar reemplazo",
    replacementTitle: "Reemplazar cuidador",
    replacementSubtitle: "Revise las alternativas aptas antes de cambiar la asignación. La atención sigue asignada hasta guardar el reemplazo.",
    replacementCurrent: "Asignación actual",
    replacementAlternatives: "Alternativas aptas",
    replacementReason: "Motivo del reemplazo",
    replacementConfirm: "He confirmado la disponibilidad, el traslado y el traspaso de la atención.",
    replacementAction: "Reemplazar por {name}",
    replacementUnavailable: "Esta visita no se puede reasignar aquí.",
    replacementEmpty: "No se encontraron alternativas aptas",
    replacementEmptyDetail: "La asignación actual no ha cambiado. Revise la cobertura con el equipo de atención.",
    replacementSaved: "Reemplazo guardado. Confirme el nuevo traspaso con el equipo de atención.",
    replacementError: "No se guardó el reemplazo. Revise la asignación actual y vuelva a intentarlo.",
    replacementBack: "Volver a los riesgos de asignación",
    replacementVisit: "Referencia de visita",
    replacementStatus: "Estado de la visita",
    riskRefreshNotice: "Los resultados reflejan el horario actual; los cambios entre páginas pueden afectar a la revisión.",
    riskCouldNotLoad: "No se pudieron cargar los riesgos de asignación.",
    riskNoAccess: "Su función no tiene acceso a los riesgos de asignación.",
    navCompliance: "Cumplimiento",
    navUsers: "Usuarios",
    navGroupOverview: "Resumen",
    navGroupOperations: "Operaciones",
    navGroupWorkforce: "Personal",
    navGroupAdmin: "Administración",
    navMain: "Principal",
    navMenu: "Menú",
    pendingConfirmationTitle: "Pendiente de confirmación del cuidador",
    pendingConfirmationSubtitle: "Próximas visitas asignadas en los siete días mostrados. La confirmación no demuestra la atención ni la aptitud.",
    pendingConfirmationEmpty: "No hay próximas asignaciones pendientes de confirmación",
    pendingConfirmationAction: "Revisar asignación",
    recoveryHistory: "Historial de casos de recuperación",
    recoverySearch: "Buscar por referencia exacta de oficina",
    recoveryFilter: "Estado del caso",
    recoveryAll: "Todos los informes",
    recoveryOpenCases: "Informes abiertos",
    recoveryClosedCases: "Informes cerrados",
    recoveryApply: "Aplicar filtros",
    recoveryNoResults: "No hay informes coincidentes",
    recoveryPrevious: "Página anterior",
    recoveryNext: "Página siguiente",
    recoveryDisposition: "Resultado administrativo",
    recoveryExternalFollowup: "Seguimiento externo acordado",
    recoveryUnavailable: "Evidencia no disponible",
    recoveryDuplicate: "Informe duplicado",
    recoveryCorrection: "Remitido para revisión de corrección independiente",
    recoveryLegacyClosure: "Cierre anterior — resultado no registrado",
    recoveryTimeline: "Registro de investigación y custodia",
    recoveryEventAdd: "Registrar evento de investigación",
    recoveryEventKind: "Tipo de evento",
    recoveryPreservation: "Preservación solicitada",
    recoveryArtifact: "Artefacto externo registrado",
    recoveryTransfer: "Transferencia externa registrada",
    recoveryInvestigation: "Nota de investigación",
    recoveryArtifactRef: "Referencia del artefacto externo",
    recoveryDigest: "Hash SHA-256 declarado",
    recoveryCustodian: "Referencia de custodio externo",
    recoveryPreviousCustodian: "Referencia del custodio anterior (solo transferencia)",
    recoveryCustodyNotice: "Registre solo metadatos de un proceso externo autorizado. CareOS no guarda el archivo, verifica su hash ni autentica su procedencia.",
    recoveryEventError: "Evento no confirmado. Los datos siguen aquí; reintente sin cambios si la entrega es incierta.",
    recoverySubmitting: "Enviando…",
    recoveryNoEvents: "No se han registrado eventos de investigación.",
    recoveryTruncated: "Se muestran los últimos 200 eventos. Los anteriores permanecen en el registro de auditoría.",
    recoveryStatusOpen: "Abierto",
    recoveryStatusClosed: "Cerrado",
    correctionRegister: "Registro de correcciones",
    correctionCurrent: "Revisiones vigentes",
    correctionAll: "Todas las revisiones",
    correctionSuperseded: "Sustituida",
    correctionRevision: "Revisión",
    correctionReferenceSearch: "Buscar por ID exacto de corrección o caso original",
    correctionNoResults: "No hay propuestas coincidentes",
    correctionPrevious: "Revisión anterior",
    correctionReplacement: "Revisión sustituta",
    correctionSupersede: "Crear propuesta sustituta",
    correctionSupersessionReason: "Motivo para sustituir esta propuesta (obligatorio)",
    correctionSupersessionNotice: "La propuesta y decisión anteriores permanecen en el historial. La sustitución requiere una nueva revisión independiente y no aplica una corrección.",
    correctionHistorical: "Decisión histórica — no es un aval vigente",
    correctionSourceHistory: "Todas las revisiones de este caso",
    correctionInvalidReference: "Introduzca un UUID de caso válido.",
    correctionTitle: "Revisión independiente de corrección EVV",
    correctionRequest: "Solicitar revisión de corrección independiente",
    correctionOpen: "Abrir revisión de corrección",
    correctionNotice: "Una propuesta y su revisión no cambian el EVV aceptado, pagos, reclamaciones ni transmisiones. El aval solo permite revisión externa.",
    correctionIn: "Entrada propuesta (UTC)",
    correctionOut: "Salida propuesta (UTC)",
    correctionTimeHelp: "Introduzca una fecha ISO 8601 con zona horaria, p. ej. 2026-01-05T09:00:00Z.",
    correctionReason: "Motivo y referencia de apoyo (obligatorio)",
    correctionConfirm: "Entiendo que esto es solo una propuesta o decisión de revisión, no una corrección EVV.",
    correctionBaseline: "Registro aceptado al presentar la propuesta",
    correctionProposed: "Horas de atención propuestas — sin verificar",
    correctionScheduledStart: "Inicio programado",
    correctionScheduledEnd: "Fin programado",
    correctionAcceptedIn: "Entrada registrada",
    correctionAcceptedOut: "Salida registrada",
    correctionTransmission: "Estado de transmisión",
    correctionDecision: "Decisión independiente",
    correctionEndorse: "Avalar solo para revisión externa",
    correctionReject: "Rechazar propuesta",
    correctionDecisionNote: "Justificación de la decisión (obligatoria)",
    correctionSubmitDecision: "Registrar decisión independiente",
    correctionPending: "Pendiente de revisión independiente",
    correctionSelfReview: "Otro miembro autorizado del personal debe decidir esta propuesta.",
    correctionError: "Envío no confirmado. Revise el caso, las horas y permisos; no se puede avalar una base modificada. Los datos permanecen mientras esta página esté abierta.",
    correctionSource: "Caso de evidencia original",
    correctionRequester: "Solicitado por",
    correctionReviewer: "Revisado por",
    correctionVisitStatus: "Estado de visita",
    correctionAssignedCaregiver: "Cuidador asignado al presentar la propuesta",
    correctionIdentityNotice: "Las horas propuestas no establecen quién prestó atención. Revise la evidencia original y cualquier conflicto de asignación por separado.",
    correctionNoEVV: "Sin registro EVV aceptado",
    recoveryTitle: "Recuperación asistida de evidencia sin conexión",
    recoveryNew: "Registrar informe de recuperación",
    recoveryOpen: "Abrir informe de recuperación",
    recoveryNotice: "Esto solo registra un informe del personal. No recupera datos del dispositivo, identifica al cuidador, acepta horas de visita ni modifica pagos.",
    recoveryReference: "Referencia del caso en la oficina",
    recoveryReferenceHelp: "Use una referencia interna estable (8–80 letras, números, puntos, guiones bajos o guiones). Reutilícela si no se confirma la entrega.",
    recoveryDeviceReference: "Referencia de acción del dispositivo (si se conoce)",
    recoveryVisit: "UUID de visita (si se identificó de forma independiente)",
    recoveryReason: "Motivo de la asistencia",
    recoveryAccount: "Cuenta no disponible",
    recoveryUnlinked: "Evidencia anterior sin vincular",
    recoveryRefused: "Entrega rechazada",
    recoveryOther: "Otro",
    recoveryNote: "Contexto de recuperación y próximos pasos",
    recoveryNoteHelp: "Registre solo lo necesario. No incluya contraseñas, coordenadas, detalles médicos ni nombres de clientes.",
    recoveryConfirm: "Entiendo que es un informe del personal sin verificar, no evidencia aceptada.",
    recoveryRecordedBy: "Personal que registró el informe",
    recoveryRecordedAt: "Registrado el",
    recoveryError: "Informe no confirmado. Revise los datos y reutilice la misma referencia al reintentar.",
    recoveryUnknown: "No establecido",
    recoveryOutcome: "Resultado documentado (obligatorio)",
    recoveryCloseNotice: "Cierre solo después de registrar el siguiente paso o resultado. El cierre no confirma la recuperación ni cambia el EVV aceptado.",
    recoveryClose: "Documentar resultado y cerrar informe",
    recoveryClosed: "Informe cerrado administrativamente. No confirma la recuperación ni cambia el EVV aceptado.",
    offlineReviewTitle: "Evidencia de atención sin conexión en disputa",
    offlineReviewAction: "Revisar evidencia enviada",
    offlineReviewNotice: "Un recibo no demuestra que se prestó atención. La asignación actual y el registro EVV no cambian.",
    offlineReviewCaptured: "Hora de captura declarada (UTC)",
    offlineReviewReceived: "Recepción del servidor (UTC)",
    offlineReviewReference: "Recibo de revisión",
    offlineReviewVisit: "Referencia de visita",
    offlineReviewCaregiver: "Cuidador remitente",
    offlineReviewEpoch: "Generación de asignación declarada",
    offlineReviewReceivedEpoch: "Generación del servidor al recibirla",
    offlineReviewEpochUnknown: "No registrada",
    offlineReviewEpochExplanation: "Las generaciones diferentes indican un cambio de asignación. No verifican que se haya prestado atención.",
    offlineReviewMethod: "Método de captura declarado",
    offlineReviewLocation: "Coordenadas declaradas",
    offlineReviewReason: "Excepción de ubicación declarada",
    offlineReviewClockIn: "Declaración de entrada",
    offlineReviewClockOut: "Declaración de salida",
    offlineReviewClose: "Registrar revisión y cerrar caso",
    offlineReviewBack: "Volver a incidencias",
    offlineReviewReadOnly: "Revisión de solo lectura",
    offlineReviewClosed: "Revisión cerrada. No cambia el EVV aceptado.",
    workforceRiskLabel: "Cambió la aptitud de la asignación",
    workforceConfirmationLabel: "Confirmación pendiente",
    workforceReviewNotice: "Esta alerta se revisa periódicamente y volverá si el problema persiste.",
    workforceOpenVisit: "Revisar visita",
    queueLimited: "Se muestran {shown} de {total} incidencias abiertas, las más urgentes primero.",
    skipToContent: "Ir al contenido",
    signOut: "Cerrar sesión",
    language: "Idioma",
    changeLanguage: "Cambiar idioma",

    roleOwnerAdmin: "Propietario / Administrador",
    roleScheduler: "Coordinador de horarios",
    roleClinicalSupervisor: "Supervisor clínico",
    roleCaregiver: "Cuidador",
    roleBillingRcm: "Facturación / RCM",
    roleAuditor: "Auditor",

    signIn: "Iniciar sesión",
    signInTitle: "Iniciar sesión en CareOS",
    email: "Correo electrónico",
    password: "Contraseña",
    signingIn: "Iniciando sesión…",
    signInFailed: "El correo y la contraseña no coinciden. Inténtelo de nuevo.",
    signInDisabled:
      "Esta cuenta ha sido desactivada. Comuníquese con el administrador de su agencia.",
    signInUnavailable: "No se pudo iniciar sesión. Inténtelo de nuevo.",
    mfaNotice:
      "La autenticación de múltiples factores es obligatoria para las funciones de propietario, coordinador, supervisor clínico y facturación antes del uso en producción.",

    dashboardTitle: "Panel",
    coverageTitle: "Cobertura",
    coverageCaption: "Visitas asignadas como proporción de las programadas",
    openExceptions: "Excepciones abiertas",
    unfilledVisits: "Visitas sin cubrir",
    expiringCredentials: "Credenciales por vencer",
    activeCaregivers: "Cuidadores activos",
    last30Days: "Últimos 30 días",


    dashboardSubtitle: "Estado operativo de su agencia.",
    needsAttention: "Requiere atención",
    nothingNeedsAction: "Nada requiere acción hoy",
    itemsNeedAction: "elementos requieren acción",
    allClearDetail:
      "Todos los turnos están cubiertos, ninguna credencial ha vencido y todos los cuidadores están verificados.",
    countUnfilled: "{count} sin cubrir",
    countExpiredCredential_one: "{count} credencial vencida",
    countExpiredCredential_other: "{count} credenciales vencidas",
    countUnscreened: "{count} sin verificar",
    coverageSubtitle: "Próximas visitas con cuidador asignado",
    shiftsCovered: "Turnos cubiertos",
    shiftsCoveredCaption:
      "Una visita sin cuidador a su hora de inicio se convierte en una visita perdida y, para clientes de Medicaid, en una excepción de cumplimiento de EVV.",
    caregiversCleared: "Cuidadores habilitados para trabajar",
    caregiversClearedCaption:
      "Solo los cuidadores con verificación de exclusión OIG/GSA aprobada pueden asignarse a visitas con fondos públicos.",
    scheduledVisits: "Visitas programadas",
    last14DaysPlotted: "Últimos 14 días",
    expiringIn60Days: "Vencen en 60 días",
    unfilledNext72h: "Sin cubrir, próximas 72 h",
    shiftsNeedingCaregiver: "Turnos que necesitan cuidador",
    next72SoonestFirst: "Próximas 72 horas, las más cercanas primero",
    openBoard: "Abrir tablero",
    everyShiftAssigned: "Todos los turnos próximos están asignados",
    nothingNext72: "Nada requiere atención en las próximas 72 horas.",
    unfilledNext72Caption: "Turnos sin cubrir, próximas 72 horas",
    credentialsNeedingRenewal: "Credenciales que requieren renovación",
    expiredBlockAssignment: "Las credenciales vencidas impiden la asignación de inmediato",
    viewAll: "Ver todas",
    noCredentialsExpiring60: "No hay credenciales por vencer en los próximos 60 días",
    credentialsExpiring60Caption: "Credenciales que vencen en 60 días",
    colWhen: "Cuándo",
    colService: "Servicio",
    colCaregiver: "Cuidador",
    colCredential: "Credencial",
    colExpires: "Vence",
    colStatus: "Estado",
    noServiceCode: "Sin código",
    fill: "Cubrir",
    daysCount: "{count} días",
    sevenDays: "7 días",
    couldNotLoadDashboard: "No se pudo cargar el panel.",
    checkApiReachable: "Verifique que la API de CareOS esté en ejecución y accesible en CAREOS_API_URL.",

    schedulingTitle: "Horarios",
    schedulingSubtitle: "Turnos sin cubrir en las próximas dos semanas, los más urgentes primero.",
    caregiverAssignedNote: "El cuidador ha sido asignado a esa visita.",
    couldNotAssign: "No se pudo asignar a ese cuidador",
    next7Days: "Próximos 7 días",
    next7DaysSubtitle:
      "Cada marca es una visita, ubicada según la hora del día. Los grupos de visitas sin cubrir aparecen como series verticales.",
    unfilledShifts: "Turnos sin cubrir",
    soonestFirst: "Los más cercanos primero",
    noUnfilledShifts: "No hay turnos sin cubrir",
    everyVisitAssigned2Weeks: "Todas las visitas de las próximas dos semanas tienen cuidador asignado.",
    unfilledShifts2WeeksCaption: "Turnos sin cubrir en las próximas dos semanas",
    selectUnfilledShift: "Seleccione un turno sin cubrir",
    selectShiftDetail:
      "Aquí aparecerán los cuidadores clasificados y el razonamiento de cada puntuación.",
    nobodyCanTakeVisit: "No se encontraron candidatos aptos",
    nobodyCanTakeDetail:
      "Revise las reservas coincidentes, las credenciales faltantes y las restricciones de verificación. Esta búsqueda no confirma la disponibilidad.",
    suggestions: "Sugerencias",
    onlyCompliantListed:
      "{when} · los cuidadores listados superaron las comprobaciones de asignación configuradas. Confirme la disponibilidad y el traslado antes de asignar.",
    factorsConsidered: "{count} factores considerados",
    assignNamed: "Asignar a {name}",
    couldNotLoadScheduling: "No se pudieron cargar los datos de horarios.",

    gapQueue: "Visitas sin cubrir",
    noGaps: "Todas las visitas programadas tienen cuidador asignado.",
    suggestedCaregivers: "Cuidadores sugeridos",
    assign: "Asignar",
    assigning: "Asignando…",
    assigned: "Asignado",
    whyThisSuggestion: "Por qué este cuidador",
    matchScore: "Puntuación de coincidencia",
    timeline: "Horario",
    unassigned: "Sin asignar",

    clientsTitle: "Clientes",
    newClientSubtitle:
      "La fecha de nacimiento y la dirección se cifran antes de almacenarse. Las coordenadas se guardan por separado y de forma aproximada, porque la regla de geocerca de la visita se calcula sobre ellas.",
    clientDetails: "Datos del cliente",
    streetAddress: "Dirección",
    latitude: "Latitud",
    longitude: "Longitud",
    serviceStateHint: "Determina el agregador de EVV y el conjunto de reglas de cumplimiento aplicables.",
    primaryPayer: "Pagador principal",
    payerMedicaidWaiver: "Exención de Medicaid",
    payerMedicareAdvantage: "Medicare Advantage",
    payerPrivatePay: "Pago privado",
    payerOther: "Otro",
    primaryPayerHint:
      "Los pagadores con fondos públicos requieren una verificación de exclusión OIG/GSA aprobada antes de poder asignar a un cuidador.",

    newClient: "Nuevo cliente",
    createClient: "Crear cliente",
    creating: "Creando…",
    clientName: "Nombre legal",
    clientDob: "Fecha de nacimiento",
    clientAddress: "Dirección",
    serviceState: "Estado de servicio",
    payerType: "Tipo de pagador",
    carePlans: "Planes de cuidado",
    backToClients: "Volver a clientes",
    generated: "Generadas",
    couldNotCompleteStep: "No se pudo completar ese paso",
    step1CarePlan: "1. Plan de cuidado",
    step2GenerateVisits: "2. Generar visitas",
    existingPlans_one: "{count} plan existente — crear otro se suma a los actuales",
    existingPlans_other: "{count} planes existentes — crear otro se suma a los actuales",
    authorizedTasksAndRecurrence: "Tareas autorizadas y frecuencia de las visitas",
    recurrence: "Recurrencia",
    recurDaily30: "Diaria, 30 visitas",
    recurMwf24: "Lunes / miércoles / viernes, 24 visitas",
    recurWeekdays40: "Días laborables, 40 visitas",
    recurWeekends16: "Fines de semana, 16 visitas",
    startHour: "Hora de inicio",
    effectiveFrom: "Vigente desde",
    serviceCode: "Código de servicio",
    serviceCodeHint:
      "Debe existir en la tabla de referencia para este estado y pagador. Los códigos varían según el estado y el programa de exención, por lo que un código no configurado se rechaza con una explicación en lugar de aceptarse en silencio.",
    authorizedTask: "Tarea autorizada",
    credentialTaskRequires: "Credencial que requiere esta tarea",
    credentialTaskHint:
      "La usa la asignación de turnos: un cuidador sin una credencial válida de este tipo no se sugiere.",
    createCarePlan: "Crear plan de cuidado",
    generateVisitsSubtitle: "Convertir la recurrencia en visitas concretas y asignables",
    createCarePlanFirst:
      "Cree primero un plan de cuidado. Su regla de recurrencia es la base para generar las visitas.",
    from: "Desde",
    to: "Hasta",
    visitLengthMinutes: "Duración de la visita (minutos)",
    safeToRerun:
      "Se puede volver a ejecutar sin riesgo: las visitas ya generadas para la misma hora de inicio no se duplican.",
    couldNotLoadClient: "No se pudo cargar este cliente.",
    clientLabel: "Cliente",

    noCarePlans: "Aún no hay plan de cuidado. No se puede programar una visita sin uno.",
    authorizedTasks: "Tareas autorizadas",
    generateVisits: "Generar visitas",
    noClients: "Aún no hay clientes.",

    clientsSubtitle:
      "Personas a las que atiende su agencia. Cada una necesita un plan de cuidado antes de poder programar visitas.",
    addClient: "Agregar cliente",
    created: "Creado",
    clientAddedNext:
      "Cliente agregado. Cree un plan de cuidado para poder generar visitas.",
    carePlan: "Plan de cuidado",
    couldNotSaveClient: "No se pudo guardar ese cliente",
    roster: "Lista",
    noClientsYet: "Aún no hay clientes",
    noClientsDetail:
      "Agregue un cliente, asígnele un plan de cuidado y luego genere sus visitas recurrentes.",
    clientRoster: "Lista de clientes",
    clientCount_one: "{count} cliente",
    clientCount_other: "{count} clientes",
    colName: "Nombre",
    colState: "Estado",
    colPayer: "Pagador",
    colAdded: "Agregado",
    couldNotLoadClients: "No se pudieron cargar los clientes.",

    exceptionsTitle: "Excepciones de cumplimiento",
    exceptionsSubtitle:
      "Hallazgos abiertos del motor de reglas y del proceso de transmisión de EVV. Los elementos críticos impiden la facturación o significan que un cuidador no puede trabajar legalmente la visita.",
    resolved: "Resuelta",
    exceptionClosedNote:
      "Esa excepción se cerró y la acción quedó registrada en el registro de auditoría.",
    markResolved: "Marcar como resuelta",
    couldNotResolveException: "No se pudo resolver esa excepción",
    open: "Abiertas",
    critical: "Crítica",
    blocksBillingOrScheduling: "Requiere revisión inmediata; no todos los informes críticos impiden la facturación o la programación",
    warning: "Advertencia",
    info: "Información",
    queue: "Cola",
    queueSubtitle:
      "Las más graves primero, luego las más antiguas — una excepción que lleva una semana pendiente tiene prioridad sobre una registrada hace una hora",
    noOpenExceptions: "No hay excepciones de cumplimiento abiertas",
    noOpenExceptionsDetail:
      "El registro de EVV, las credenciales y las verificaciones de cada visita están en orden. Esta cola está vacía la mayor parte del tiempo — ese es el estado esperado, no una página faltante.",
    whatWasDone: "¿Qué se hizo? (opcional)",
    resolutionNote: "Nota de resolución",
    couldNotLoadExceptions: "No se pudo cargar la cola de excepciones.",

    noExceptions: "No hay excepciones abiertas.",
    resolve: "Resolver",
    resolving: "Resolviendo…",
    resolution: "¿Cómo se resolvió?",
    raisedOn: "Registrada el {date}",
    severity: "Gravedad",

    outOf100MatchScore: "de 100 en la puntuación de coincidencia",
    noVisits: "Sin visitas",
    unfilled: "Sin cubrir",
    recruitingSubtitle: "Estado del proceso y clasificación de solicitantes.",
    funnelSubtitle:
      "Los conteos son acumulativos — quien fue contratado también pasó la verificación — por lo que la conversión mide el avance, no cuántos están en cada etapa.",
    jobPostings: "Publicaciones de empleo",
    noJobPostings: "Aún no hay publicaciones de empleo",
    createOneToCollect: "Cree una para empezar a recibir solicitantes.",
    rankingSubtitle:
      "Clasificados por coincidencia de certificaciones, cercanía a los turnos abiertos y disponibilidad. Nunca se usan atributos protegidos.",
    noApplicantsForPosting: "Aún no hay solicitantes para esta publicación",
    any: "Cualquiera",
    notRanked: "Sin clasificar",
    rankingShadowSubtitle:
      "Puntuados por coincidencia de certificaciones, cercanía a los turnos abiertos y disponibilidad. Nunca se usan atributos protegidos. Durante el período de sombra las puntuaciones se registran y no se muestran.",
    rankingShadowTitle: "La clasificación por IA no se está mostrando",
    rankingShadowBody:
      "Las puntuaciones se calculan y se registran, y deliberadamente no se muestran, hasta que una auditoría de sesgo se haya ejecutado sobre los resultados de contratación de esta agencia. Los solicitantes aparecen en el orden en que presentaron su solicitud.",
    couldNotLoadRecruiting: "No se pudieron cargar los datos de contratación.",

    recruitingTitle: "Contratación",
    postingCount: "{count} en total",
    colTitle: "Título",
    colRequiredCredentials: "Credenciales requeridas",
    viewing: "Viendo",
    viewApplicants: "Ver solicitantes",
    applicantsFor: "Solicitantes — {posting}",
    viaSource: "vía {source}",
    claimsCredentials: " · declara {credentials}",
    rankedByModel:
      "Clasificado por el modelo {version}. Las puntuaciones son orientativas — las decisiones de contratación siguen siendo de su equipo.",

    funnel: "Embudo de solicitantes",
    applicants: "Solicitantes",
    stage: "Etapa",
    noApplicants: "Aún no hay solicitantes.",

    credentialingTitle: "Credenciales",
    expiringSoon: "Por vencer",
    within7Days: "En 7 días",
    within30Days: "En 30 días",
    within60Days: "En 60 días",
    expired: "Vencidas",
    noExpiring: "No hay credenciales por vencer en los próximos 60 días.",

    complianceSubtitle: "Ciclo de revisiones según los requisitos de cumplimiento. {outstanding} de {total} requieren atención.",
    reviewStanding: "Estado de las revisiones",
    reviewStandingSubtitle: "Una revisión que nunca se ha realizado aparece en la lista, no se omite",
    colOutcome: "Resultado",
    never: "Nunca",
    eventTriggered: "Activada por evento",
    current: "Al día",
    beforeGoingLive: "Antes de la puesta en marcha",
    beforeGoingLiveBody:
      "Un asesor legal de cumplimiento sanitario debe revisar la implementación de EVV y HIPAA antes del lanzamiento de la Fase 1, y la auditoría de sesgo del modelo de contratación debe ejecutarse sobre resultados reales antes de que la clasificación influya en las decisiones de contratación. Ejecute la auditoría con {command}; registra su resultado aquí automáticamente.",
    couldNotLoadCompliance: "No se pudieron cargar los datos de cumplimiento.",
    reviewHealthcareCounsel: "Revisión de asesoría legal en cumplimiento sanitario",
    reviewConsentLawState: "Revisión de la ley de consentimiento estatal (documentación ambiental)",
    reviewBillingCodingConsultant: "Revisión de consultor certificado en facturación y codificación",
    reviewAiHiringBiasAudit: "Auditoría de sesgo en contratación con IA",
    reviewCmsPpsRuleReview: "Revisión de la norma PPS de atención domiciliaria de CMS",
    reviewEvvVendorReview: "Revisión de asignación de proveedor EVV estatal",
    reviewNewStateEntry: "Verificación de entrada a un nuevo estado",
    reviewSecurityPenetrationTest: "Prueba de penetración de seguridad",
    credentialingSubtitle:
      "Cola de renovaciones. Un cuidador cuya credencial ha vencido no puede asignarse a una visita.",
    expiringWithin7: "Vencen en 7 días",
    expiringWithin30: "Vencen en 30 días",
    expiringWithin60: "Vencen en 60 días",
    noExpiredCredentials: "No hay credenciales vencidas",
    nothingExpiringThisWeek: "Nada vence esta semana",
    nothingExpiringThisMonth: "Nada vence este mes",
    nothingOn60DayHorizon: "Nada en el horizonte de 60 días",
    blockingAssignmentNow: "Impide la asignación ahora mismo",
    couldNotLoadCredentialing: "No se pudieron cargar los datos de credenciales.",
    colExpiryDate: "Fecha de vencimiento",

    complianceTitle: "Revisiones de cumplimiento",
    reviewType: "Revisión",
    lastPerformed: "Última realizada",
    nextDue: "Próxima fecha",
    overdue: "Atrasada",
    neverPerformed: "Nunca realizada",

    usersTitle: "Usuarios",
    usersSubtitle:
      "Todas las personas que pueden iniciar sesión en esta agencia y a qué puede acceder cada una.",
    invited: "Invitado",
    canSignInNow: "Ya puede iniciar sesión con la contraseña que estableció.",
    updated: "Actualizado",
    roleChangedNote: "Función cambiada; el cambio queda registrado en el registro de auditoría.",
    accessEnded: "Acceso finalizado",
    accessEndedNote:
      "Todos los dispositivos en los que había iniciado sesión dejan de funcionar en su siguiente solicitud, y los datos de clientes en caché se borran.",
    mfaNotEnrolled: "Sin autenticación de múltiples factores",
    saveRole: "Guardar función",
    everyoneWithAccess: "Todas las personas con acceso",
    everyoneWithAccessSubtitle:
      "La función determina a qué puede acceder cada persona; cerrar las sesiones no elimina la cuenta",
    noUsersYet: "Aún no hay usuarios",
    reasonRecorded: "Motivo (queda registrado)",
    inviteSomeone: "Invitar a alguien",
    theySignInWithPassword: "Iniciará sesión con la contraseña que establezca aquí",
    sendInvitation: "Enviar invitación",
    ownerAdminOnly: "Solo propietario / administrador",
    canSeeNotChange: "Su función permite ver quién tiene acceso, pero no modificarlo.",
    initialPasswordHint:
      "Al menos 12 caracteres. Se muestra en lugar de ocultarse para que pueda transmitirla sin errores — la persona debería cambiarla después de iniciar sesión.",
    couldNotLoadUsers: "No se pudieron cargar los usuarios",

    inviteUser: "Invitar usuario",
    inviting: "Invitando…",
    role: "Función",
    changeRole: "Cambiar función",
    endSessions: "Cerrar todas las sesiones",
    endSessionsPrompt: "¿Por qué está cerrando las sesiones de este usuario?",
    endingSessions: "Cerrando sesiones…",
    navSecurity: "Seguridad",
    securityTitle: "Seguridad",
    securitySubtitle:
      "Autenticación de múltiples factores para esta cuenta. Es obligatoria para propietario/administrador, coordinador, supervisor clínico y facturación.",
    mfaRequiredBadge: "Obligatoria",
    mfaRequiredNote:
      "Su función requiere autenticación de múltiples factores. Configúrela aquí para usar el resto de CareOS.",
    mfaEnrolledBadge: "Configurada",
    mfaEnrolledNote: "La autenticación de múltiples factores está activa en esta cuenta.",
    authenticatorApp: "Aplicación de autenticación",
    authenticatorAppSubtitle: "Cualquier aplicación TOTP — Google Authenticator, 1Password, Authy",
    mfaStartExplainer:
      "Recibirá una clave para agregar a su aplicación de autenticación y diez códigos de recuperación para guardar en un lugar seguro.",
    mfaStart: "Configurar autenticación",
    mfaReplace: "Reemplazar autenticación",
    mfaReplaceExplainer:
      "Vincular un dispositivo nuevo reemplaza el actual y sus códigos de recuperación. Escriba un código de su aplicación actual — o uno de sus códigos de recuperación — para confirmar que es usted.",
    mfaCurrentCodeLabel: "Código de su aplicación actual",
    mfaScanExplainer:
      "Escanee este código con su aplicación de autenticación —o agregue la clave manualmente— y luego escriba el código de seis dígitos que muestra.",
    mfaQrLabel: "Código QR para inscribir una aplicación de autenticación",
    mfaSecretLabel: "Clave",
    mfaUriLabel: "Enlace de configuración (para gestores de contraseñas)",
    mfaCodeLabel: "Código de seis dígitos",
    mfaConfirm: "Confirmar y finalizar",
    recoveryCodes: "Códigos de recuperación",
    recoveryCodesSubtitle: "Para iniciar sesión cuando no tenga su teléfono",
    recoveryCodesPending:
      "Los códigos de recuperación aparecen cuando comienza a configurar la aplicación de autenticación.",
    recoveryCodesWarning:
      "Guárdelos ahora. Cada uno funciona una sola vez y no se vuelven a mostrar. Sin ellos, perder el teléfono significa que un administrador tendrá que restablecer su cuenta.",
    shownOnce: "Se muestra una sola vez",
    signInCodeLabel: "Código de seis dígitos",
    signInCodePrompt: "Escriba el código de su aplicación de autenticación.",
    disableAccount: "Desactivar cuenta",
    enableAccount: "Activar cuenta",
    accountDisabled: "Cuenta desactivada",
    accountEnabled: "Cuenta activada",
    accountDisabledNote:
      "Se cierra su sesión en todos los dispositivos y no podrá volver a iniciar sesión hasta que se active la cuenta.",
    accountEnabledNote:
      "Ya puede volver a iniciar sesión. Las sesiones cerradas anteriormente siguen cerradas.",
    disabledBecause: "Desactivada: {reason}",
    disableReasonLabel: "Motivo para desactivar la cuenta de {email}",
    endSessionsReasonLabel: "Motivo para cerrar las sesiones de {email}",
    roleForUser: "Función de {email}",
    sessionsEndedAt:
      "Sesiones cerradas el {when}. Puede volver a iniciar sesión — esto cierra las sesiones, no desactiva la cuenta.",
    usersOverview_one:
      "{count} cuenta, {live} puede iniciar sesión. Cerrar las sesiones desconecta a la persona de todos los dispositivos; desactivar la cuenta además le impide volver a entrar.",
    usersOverview_other:
      "{count} cuentas, {live} pueden iniciar sesión. Cerrar las sesiones desconecta a la persona de todos los dispositivos; desactivar la cuenta además le impide volver a entrar.",
    you: "usted",
    initialPassword: "Contraseña inicial",
    fullName: "Nombre completo",

    signUp: "Crear una cuenta",
    signUpNudge: "¿Es nuevo en CareOS?",
    signUpTitle: "Configure su agencia",
    haveAccount: "¿Ya tiene una cuenta?",
    stepOf: "Paso {current} de {total}",
    stepAgencyLabel: "Agencia",
    stepServiceLabel: "Servicios",
    stepAccountLabel: "Su cuenta",
    stepAgencyTitle: "¿De qué agencia se trata?",
    stepAgencySubtitle:
      "El nombre legal de su licencia y los estados donde presta servicios. Los estados determinan qué agregador de EVV y qué reglas de cumplimiento se le aplican, así que no son una preferencia.",
    stepServiceTitle: "¿Qué servicios presta y quién los paga?",
    stepServiceSubtitle:
      "Ambos determinan las reglas de cumplimiento que se aplican a cada visita. Los pagadores con fondos públicos exigen una verificación de exclusión OIG/GSA aprobada antes de poder asignar a un cuidador.",
    stepAccountTitle: "Su cuenta de propietario",
    stepAccountSubtitle:
      "Es la primera cuenta de su agencia y la única que puede invitar al resto de su equipo.",
    agencyLegalName: "Nombre legal",
    agencyLegalNameHint: "Tal como aparece en su licencia estatal, no un nombre comercial.",
    statesLegend: "Estados donde presta servicios",
    statesHint:
      "Códigos de dos letras. Seleccione todos los estados en los que opera — cada uno tiene su propio agregador de EVV y sus propias reglas. Puede cambiarlo después en la configuración de su agencia.",
    serviceLinesLegend: "Líneas de servicio",
    serviceLinesHint: "Seleccione todas las líneas para las que tiene licencia.",
    serviceLineHomeCare: "Cuidado en el hogar",
    serviceLineHomeHealth: "Salud en el hogar",
    serviceLineHospice: "Cuidados paliativos",
    payerTypesLegend: "Tipos de pagador que acepta",
    payerTypesHint:
      "Las visitas de Medicaid y Medicare están sujetas a EVV y a la verificación de exclusión. El pago privado no.",
    ownerEmailLabel: "Correo de trabajo",
    ownerEmailHint:
      "Con este correo iniciará sesión. Use una dirección a la que tenga acceso — es la forma de recuperar la cuenta.",
    ownerPasswordLabel: "Contraseña",
    ownerPasswordHint:
      "Al menos 12 caracteres. Su función también requiere una aplicación de autenticación, que configurará justo después.",
    confirmPasswordLabel: "Repita la contraseña",
    reviewTitle: "Lo que va a crear",
    continueStep: "Continuar",
    backStep: "Atrás",
    createAgencyAction: "Crear agencia",
    signUpFailedTitle: "No se pudo crear su agencia",
    signUpErrorEmailTaken:
      "Ese correo ya tiene una cuenta en CareOS. Inicie sesión o use otra dirección.",
    signUpErrorInvalid: "Revise los campos indicados e inténtelo de nuevo.",
    signUpErrorPasswordMismatch: "Las dos contraseñas no coinciden.",
    signUpErrorPasswordShort: "Use al menos 12 caracteres.",
    signUpErrorNoStates: "Seleccione al menos un estado.",
    signUpErrorNoServiceLines: "Seleccione al menos una línea de servicio.",
    signUpErrorNoPayers: "Seleccione al menos un tipo de pagador.",
    signUpErrorNoName: "Escriba el nombre legal de su agencia.",
    signUpErrorRateLimited:
      "Demasiados registros desde esta red. Espere unos minutos e inténtelo de nuevo.",
    signUpErrorUnavailable:
      "No se pudo contactar con CareOS. No se creó nada — inténtelo de nuevo.",
    signUpErrorExpired: "Pasó demasiado tiempo y se borró el formulario. Empiece de nuevo, por favor.",
    welcomeTitle: "Su agencia está lista",
    welcomeBody:
      "Falta un paso para poder usar el resto de CareOS: su función requiere una aplicación de autenticación. Configúrela abajo y luego invite a su equipo desde la pantalla de Usuarios.",

    agencySuspendedTitle: "El acceso de esta agencia a CareOS está suspendido",
    agencySuspendedBody:
      "Nadie de su agencia puede iniciar sesión, incluida la aplicación para cuidadores. Comuníquese con el soporte de CareOS para resolverlo.",

    platformAppSubtitle: "Operaciones de CareOS",
    platformSignInTitle: "Acceso de operadores de CareOS",
    platformSignInSubtitle:
      "Para el personal de CareOS. Las agencias inician sesión en la dirección habitual — esta consola no contiene los registros de ninguna agencia.",
    platformSignInFailed: "El correo y la contraseña no coinciden. Inténtelo de nuevo.",
    platformSignInDisabled: "Esta cuenta de operador ha sido desactivada.",
    platformNavFleet: "Agencias",
    platformNavOperators: "Operadores",
    platformNavAudit: "Registro de acceso",
    platformNavSecurity: "Seguridad",
    platformFleetTitle: "Agencias",
    platformFleetSubtitle:
      "Todas las agencias de CareOS, las más críticas primero. Solo conteos y estado — esta consola no puede acceder a ningún registro de cliente, cuidador o visita.",
    platformScopeTitle: "Qué puede ver esta consola",
    platformScopeBody:
      "Conteos operativos y estado por agencia, y nada más. La función de base de datos detrás de estas pantallas no tiene permiso sobre ninguna tabla con información de pacientes o cuidadores, por lo que una consulta de ese tipo falla en lugar de devolver una fila. Cada pantalla que abre queda registrada en el registro de acceso.",
    platformTotalAgencies: "Agencias",
    platformSuspendedAgencies: "Suspendidas",
    platformCriticalExceptions: "Excepciones críticas abiertas",
    platformRejectedEvv: "Agencias con EVV rechazado",
    platformStalledEvv: "Agencias con EVV pendiente de envío",
    platformColAgency: "Agencia",
    platformColStates: "Estados",
    platformColPeople: "Personas",
    platformColSchedule: "Próximos 7 días",
    platformColEvv: "EVV",
    platformColExceptions: "Excepciones",
    platformColCredentials: "Credenciales",
    platformColActivity: "Último acceso",
    platformStatusActive: "Activa",
    platformStatusSuspended: "Suspendida",
    platformNoAgencies: "Aún no hay agencias",
    platformNoAgenciesDetail: "La primera agencia que se registre aparecerá aquí.",
    platformOpenAgency: "Abrir",
    platformAgencySubtitle:
      "Estado operativo de una agencia y las dos acciones que CareOS puede tomar.",
    platformBackToFleet: "Volver a agencias",
    platformSectionPeople: "Personas",
    platformSectionSchedule: "Horario",
    platformSectionEvv: "Transmisión de EVV",
    platformSectionCompliance: "Cumplimiento",
    platformUsersActive: "Usuarios que pueden iniciar sesión",
    platformUsersMissingMfa: "Usuarios privilegiados sin MFA",
    platformOwnerAdmins: "Propietarios/administradores",
    platformCaregiversActive: "Cuidadores activos",
    platformClientsActive: "Clientes activos",
    platformVisitsNext7: "Visitas programadas",
    platformVisitsUnfilled: "Sin cubrir",
    platformEvvPending: "Pendiente de envío",
    platformEvvTransmitted: "Enviado, sin acuse",
    platformEvvAcknowledged: "Con acuse",
    platformEvvRejected: "Rechazado",
    platformEvvOldestPending: "El más antiguo espera desde {when}",
    platformEvvNothingPending: "No hay nada pendiente de envío",
    platformCredentialsExpired: "Credenciales vencidas",
    platformCredentialsExpiring: "Vencen en 30 días",
    platformExceptionsCritical: "Críticas",
    platformExceptionsWarning: "Advertencias",
    platformExceptionsInfo: "Informativas",
    platformSuspendTitle: "Suspender esta agencia",
    platformSuspendBody:
      "Nadie de la agencia podrá iniciar sesión, todos los tokens ya emitidos dejan de funcionar y los cuidadores no podrán registrar su entrada. El motivo que indique se les muestra y queda escrito en su propio registro de auditoría.",
    platformSuspendReasonLabel: "Motivo (se muestra a la agencia)",
    platformSuspendAction: "Suspender agencia",
    platformReinstateTitle: "Reactivar esta agencia",
    platformReinstateBody:
      "El acceso se restablece de inmediato. La nota queda registrada en ambos registros de auditoría junto al motivo original.",
    platformReinstateNoteLabel: "Nota (queda registrada)",
    platformReinstateAction: "Reactivar agencia",
    platformSuspendedSince: "Suspendida el {when}",
    platformSuspendedBecause: "Motivo: {reason}",
    platformSuspendedNotice: "La agencia ha sido suspendida y se le informó del motivo.",
    platformReinstatedNotice: "La agencia vuelve a estar en servicio.",
    platformActionFailed: "No se pudo completar esa acción",
    platformOperatorsTitle: "Operadores de CareOS",
    platformOperatorsSubtitle:
      "Quién puede abrir esta consola. Los administradores de plataforma pueden suspender una agencia; el personal de soporte solo puede leer.",
    platformNoOperators: "Aún no hay operadores",
    platformNoOperatorsDetail:
      "El primer operador se crea con acceso a la base de datos, no desde esta pantalla.",
    platformOperatorRoleAdmin: "Administrador de plataforma",
    platformOperatorRoleSupport: "Soporte de plataforma",
    platformAddOperator: "Agregar un operador",
    platformAddOperatorSubtitle:
      "Iniciará sesión con la contraseña que establezca y luego deberá configurar una aplicación de autenticación.",
    platformOperatorName: "Nombre visible",
    platformOperatorPasswordHint:
      "Al menos 16 caracteres. Esta cuenta puede ver el estado operativo de todas las agencias.",
    platformCreateOperator: "Crear operador",
    platformOperatorCreated: "Operador agregado",
    platformOperatorCreatedNote:
      "Ya puede iniciar sesión y primero deberá configurar una aplicación de autenticación.",
    platformOperatorDisabled: "Operador desactivado",
    platformOperatorDisabledNote:
      "Sus sesiones dejaron de funcionar en la siguiente solicitud que hicieron.",
    platformOperatorEnabled: "Operador activado",
    platformOperatorEnabledNote: "Las sesiones cerradas anteriormente siguen cerradas.",
    platformDisableOperator: "Desactivar",
    platformEnableOperator: "Activar",
    platformOperatorAdminOnly: "Solo administradores de plataforma",
    platformOperatorReadOnlyNote: "Su función permite ver quién tiene acceso, pero no modificarlo.",
    platformMfaNotEnrolled: "Sin aplicación de autenticación",
    platformNeverSignedIn: "Nunca inició sesión",
    platformLastSignIn: "Último acceso el {when}",
    platformAuditTitle: "Registro de acceso",
    platformAuditSubtitle:
      "Cada acción y cada pantalla que abrió un operador, las más recientes primero. Legible por ambas funciones a propósito: un registro que solo sus autores pueden leer es uno que nadie independiente revisa.",
    platformAuditEmpty: "Aún no hay nada registrado",
    platformColWhen: "Cuándo",
    platformColWho: "Quién",
    platformColAction: "Acción",
    platformColSubject: "Sujeto",
    platformSecuritySubtitle:
      "Autenticación de múltiples factores para su cuenta de operador. Es obligatoria — no hay ninguna opción que la desactive.",
    platformMfaRequiredNote:
      "Configure una aplicación de autenticación para usar la consola. Hasta entonces, esta es la única pantalla a la que puede acceder.",
    platformCouldNotLoad: "No se pudo cargar la consola de operadores.",
    platformSystem: "CareOS",

    loading: "Cargando…",
    none: "Ninguno",
    save: "Guardar",
    cancel: "Cancelar",
    back: "Atrás",
    somethingWentWrong: "Algo salió mal. Inténtelo de nuevo.",
};

const STRINGS: Record<Locale, Record<StringKey, string>> = { en: EN, es: ES };

/**
 * Look up a string, substituting `{named}` tokens.
 *
 * Interpolation is by name rather than position so a translation is free to reorder tokens,
 * which is the whole reason not to concatenate. A missing key falls back to English rather
 * than rendering the key itself — an operator seeing `navDashboard` on screen learns nothing,
 * and the test over `missingKeys()` is what stops it happening in the first place.
 */

/**
 * Pick the `_one` / `_other` variant of a key when a `count` token is present.
 *
 * Chosen by `Intl.PluralRules`, not by `count === 1`. English and Spanish happen to agree on
 * the boundary, so the difference is invisible today — but hardcoding it is how a codebase
 * ends up unable to add a language with a different rule without touching every call site.
 * Interpolating a bare count into a fixed sentence is the alternative, and it produces
 * "1 credenciales vencidas".
 */
function resolvePlural(
  locale: Locale,
  key: TranslatableKey,
  tokens: Record<string, string | number>,
): string | undefined {
  if (!("count" in tokens)) return undefined;
  const count = Number(tokens.count);
  if (!Number.isFinite(count)) return undefined;

  const category = new Intl.PluralRules(locale).select(count);
  const dictionary: Record<string, string> = STRINGS[locale];
  // `other` is the fallback because every CLDR locale defines it; `one` may not exist.
  return dictionary[`${key}_${category}`] ?? dictionary[`${key}_other`];
}

export function translate(
  locale: Locale,
  key: TranslatableKey,
  tokens: Record<string, string | number> = {},
): string {
  const plural = resolvePlural(locale, key, tokens);
  if (plural !== undefined) return interpolate(plural, tokens);
  const direct = STRINGS[locale] as Record<string, string>;
  const fallback = STRINGS.en as Record<string, string>;
  // The `?? key` tail is unreachable for a `StringKey` — the compiler guarantees both
  // dictionaries define it — and exists only so a `PluralKey` used without a `count` token
  // degrades to something visible rather than the string "undefined".
  const template: string = direct[key] ?? fallback[key] ?? key;
  return interpolate(template, tokens);
}

function interpolate(template: string, tokens: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (match, token: string) =>
    token in tokens ? String(tokens[token]) : match,
  );
}

export type Translator = (
  key: TranslatableKey,
  tokens?: Record<string, string | number>,
) => string;

export function translatorFor(locale: Locale): Translator {
  return (key, tokens) => translate(locale, key, tokens);
}

/** The API's role identifiers mapped to their display keys. */
const ROLE_KEYS: Record<string, StringKey> = {
  owner_admin: "roleOwnerAdmin",
  scheduler: "roleScheduler",
  clinical_supervisor: "roleClinicalSupervisor",
  caregiver: "roleCaregiver",
  billing_rcm: "roleBillingRcm",
  auditor: "roleAuditor",
};

/**
 * A role's name in the reader's language.
 *
 * Falls back to the raw identifier rather than throwing: a role added to the API before it is
 * added here should render as `new_role` rather than take the page down.
 */
export function roleLabel(locale: Locale, role: string): string {
  const key = ROLE_KEYS[role];
  return key ? translate(locale, key) : role;
}

/**
 * Every locale must define every key, or the app switches language mid-screen.
 *
 * Exported so a test can assert it, in the same shape as the caregiver app's version.
 */
export function missingKeys(): { locale: Locale; key: string }[] {
  const reference = Object.keys(EN);
  const gaps: { locale: Locale; key: string }[] = [];
  for (const locale of LOCALES) {
    const defined = new Set(Object.keys(STRINGS[locale]));
    for (const key of reference) {
      if (!defined.has(key)) gaps.push({ locale, key });
    }
  }
  return gaps;
}

/**
 * Keys whose Spanish is byte-identical to the English.
 *
 * Almost always an untranslated entry copied across to satisfy `missingKeys()`. A few are
 * legitimately the same in both languages — a product name, an initialism — so this reports
 * rather than judges, and the test that reads it holds the allowed list.
 */
export function identicalToEnglish(): string[] {
  return Object.keys(EN).filter((key) => ES[key as StringKey] === EN[key as StringKey]);
}

export const ALL_KEYS = Object.keys(EN) as StringKey[];
