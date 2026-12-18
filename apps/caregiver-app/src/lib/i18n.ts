/**
 * English and Spanish strings.
 *
 * `09_UX_Design_and_User_Flows.md` design principle 6 makes EN + ES a baseline for the
 * caregiver app rather than a later localization pass, and specifically warns against
 * hardcoded string concatenation. So every string is a whole sentence keyed by meaning, and
 * anything variable is interpolated by named token — never assembled from fragments, because
 * Spanish will not agree with English on word order, gender, or pluralization.
 *
 * The Spanish is not machine-translated placeholder text to be replaced later: it is the
 * shipping copy, and it is deliberately as short as the English so both fit the same layout
 * at the same touch-target size.
 */

export type Locale = "en" | "es";

const STRINGS = {
  en: {
    appName: "CareOS",
    appSubtitle: "Caregiver",

    signIn: "Sign in",
    email: "Email",
    password: "Password",
    signingIn: "Signing in…",
    signInFailed: "That email and password did not match. Please try again.",
    signInDisabled: "This account has been disabled. Contact your agency administrator.",
    signOut: "Sign out",

    today: "Today",
    noVisitsToday: "No visits scheduled for today.",
    scheduleFrom: "Schedule as of {time}",
    showingCached: "Showing your saved schedule. It will update when you are back online.",
    laterVisits: "{count} more saved for the days ahead",
    upcomingAssignments: "Upcoming assignments",
    assignmentPending: "Awaiting your confirmation",
    assignmentConfirmed: "Assignment confirmed",
    confirmAssignment: "Confirm assignment",
    confirmingAssignment: "Confirming…",
    confirmationNeedsConnection: "Connect and refresh your schedule to confirm. Clock-in is still available.",
    confirmationFailed: "Confirmation not recorded. Refresh your schedule or contact the office.",
    confirmationHelp: "Confirm only if you can cover this visit. If you cannot, contact the office.",
    refreshSchedule: "Refresh schedule",
    scheduleChanges: "Schedule changes",
    scheduleReplaced: "This previous assignment was given to another caregiver.",
    scheduleReleased: "This previous assignment was cancelled and released.",
    scheduleChangeHelp: "These are past schedule changes, not your current instructions. Check your current schedule and contact the office if anything is unclear.",
    scheduleChangeRecorded: "Change recorded {time}",
    scheduleChangeAck: "Acknowledge notice",
    scheduleChangeAckBusy: "Recording acknowledgment…",
    scheduleChangeAckFailed: "Acknowledgment not confirmed. Try again when connected.",
    scheduleChangeStale: "Schedule change notices could not be refreshed. Check again when connected.",
    scheduleChangeMore: "More unread notices are available after acknowledging these.",
    scheduleChangeRefresh: "Check for schedule changes",

    offline: "Offline",
    online: "Online",
    willSync: "Saved on this phone — will send when you have signal",
    syncing: "Sending…",
    synced: "Sent",
    needsHelp: "Could not send. Please call the office.",
    evidenceReviewTitle: "Evidence received for review",
    evidenceReviewPending: "Evidence saved on this phone — office review delivery not confirmed",
    evidenceReviewDetail: "The office received these records. They are not accepted visit times. Contact the office to resolve the assignment.",
    recoverySignInHelp: "If you cannot sign in and have unsent care evidence, contact your agency office. Do not clear app data or use another account to send it.",
    recoveryReferences: "References for office assistance",
    recoveryShareHelp: "Share these references only with your authorized agency office. They do not prove that care was delivered.",
    recoveryActionRef: "Device action reference",
    recoveryVisitRef: "Visit reference",
    evidenceUnlinked: "This device contains older unlinked evidence. Contact the office before clearing app data.",
    evidenceReceipt: "Review reference",
    pendingCount: "{count} waiting to send",
    retryNow: "Try again now",

    clockIn: "Clock in",
    clockOut: "Clock out",
    clockedInAt: "Clocked in at {time}",
    clockedOutAt: "Clocked out at {time}",
    visitComplete: "Visit complete",
    clockingIn: "Clocking in…",
    clockingOut: "Clocking out…",

    tasks: "Authorized tasks",
    noTasks: "No tasks listed on the care plan.",
    address: "Address",
    noAddress: "No address on file — call the office.",
    getDirections: "Directions",

    locationOn: "Location recorded",
    locationOff: "No location — recorded as an exception",
    locationReason: "Reason: {reason}",
    locationExplainer:
      "Your clock-in is saved either way. The office will see why location was missing.",

    back: "Back",
    language: "Language",
  },
  es: {
    appName: "CareOS",
    appSubtitle: "Cuidador",

    signIn: "Iniciar sesión",
    email: "Correo electrónico",
    password: "Contraseña",
    signingIn: "Iniciando sesión…",
    signInFailed: "El correo y la contraseña no coinciden. Inténtelo de nuevo.",
    signInDisabled:
      "Esta cuenta ha sido desactivada. Comuníquese con el administrador de su agencia.",
    signOut: "Cerrar sesión",

    today: "Hoy",
    noVisitsToday: "No hay visitas programadas para hoy.",
    scheduleFrom: "Horario al {time}",
    showingCached: "Mostrando su horario guardado. Se actualizará cuando vuelva a tener señal.",
    laterVisits: "{count} más guardadas para los próximos días",
    upcomingAssignments: "Próximas asignaciones",
    assignmentPending: "Pendiente de su confirmación",
    assignmentConfirmed: "Asignación confirmada",
    confirmAssignment: "Confirmar asignación",
    confirmingAssignment: "Confirmando…",
    confirmationNeedsConnection: "Conéctese y actualice su horario para confirmar. Puede registrar la entrada.",
    confirmationFailed: "No se registró la confirmación. Actualice el horario o contacte con la oficina.",
    confirmationHelp: "Confirme solo si puede cubrir esta visita. Si no puede, contacte con la oficina.",
    refreshSchedule: "Actualizar horario",
    scheduleChanges: "Cambios de horario",
    scheduleReplaced: "Esta asignación anterior se entregó a otro cuidador.",
    scheduleReleased: "Esta asignación anterior fue cancelada y liberada.",
    scheduleChangeHelp: "Estos son cambios anteriores, no instrucciones actuales. Revise su horario actual y consulte a la oficina si tiene dudas.",
    scheduleChangeRecorded: "Cambio registrado {time}",
    scheduleChangeAck: "Confirmar lectura del aviso",
    scheduleChangeAckBusy: "Registrando lectura…",
    scheduleChangeAckFailed: "Lectura no confirmada. Reintente cuando tenga conexión.",
    scheduleChangeStale: "No se pudieron actualizar los avisos. Vuelva a consultar cuando tenga conexión.",
    scheduleChangeMore: "Hay más avisos sin leer después de confirmar estos.",
    scheduleChangeRefresh: "Consultar cambios de horario",

    offline: "Sin conexión",
    online: "Con conexión",
    willSync: "Guardado en este teléfono — se enviará cuando tenga señal",
    syncing: "Enviando…",
    synced: "Enviado",
    needsHelp: "No se pudo enviar. Llame a la oficina.",
    evidenceReviewTitle: "Evidencia recibida para revisión",
    evidenceReviewPending: "Evidencia guardada en este teléfono — entrega para revisión aún no confirmada",
    evidenceReviewDetail: "La oficina recibió estos registros. No son horas de visita aceptadas. Contacte con la oficina para resolver la asignación.",
    recoverySignInHelp: "Si no puede iniciar sesión y tiene evidencia sin enviar, contacte con la oficina de su agencia. No borre los datos de la aplicación ni use otra cuenta para enviarla.",
    recoveryReferences: "Referencias para asistencia de la oficina",
    recoveryShareHelp: "Comparta estas referencias solo con la oficina autorizada de su agencia. No prueban que se haya prestado atención.",
    recoveryActionRef: "Referencia de acción del dispositivo",
    recoveryVisitRef: "Referencia de visita",
    evidenceUnlinked: "Este dispositivo contiene evidencia anterior sin vincular. Contacte con la oficina antes de borrar los datos.",
    evidenceReceipt: "Referencia de revisión",
    pendingCount: "{count} pendiente(s) de enviar",
    retryNow: "Intentar ahora",

    clockIn: "Registrar entrada",
    clockOut: "Registrar salida",
    clockedInAt: "Entrada registrada a las {time}",
    clockedOutAt: "Salida registrada a las {time}",
    visitComplete: "Visita completa",
    clockingIn: "Registrando entrada…",
    clockingOut: "Registrando salida…",

    tasks: "Tareas autorizadas",
    noTasks: "No hay tareas en el plan de cuidado.",
    address: "Dirección",
    noAddress: "No hay dirección registrada — llame a la oficina.",
    getDirections: "Indicaciones",

    locationOn: "Ubicación registrada",
    locationOff: "Sin ubicación — registrado como excepción",
    locationReason: "Motivo: {reason}",
    locationExplainer:
      "Su entrada se guarda de todas formas. La oficina verá por qué faltó la ubicación.",

    back: "Atrás",
    language: "Idioma",
  },
} as const;

export type StringKey = keyof (typeof STRINGS)["en"];

const LOCALE_KEY = "careos:locale";

export function detectLocale(): Locale {
  const stored = typeof localStorage !== "undefined" ? localStorage.getItem(LOCALE_KEY) : null;
  if (stored === "en" || stored === "es") return stored;
  const nav = typeof navigator !== "undefined" ? navigator.language : "en";
  return nav.toLowerCase().startsWith("es") ? "es" : "en";
}

export function storeLocale(locale: Locale): void {
  if (typeof localStorage !== "undefined") localStorage.setItem(LOCALE_KEY, locale);
}

/**
 * Look up a string, substituting `{named}` tokens.
 *
 * Interpolation is by name rather than position so a translation is free to reorder tokens,
 * which is the whole reason not to concatenate.
 */
export function translate(
  locale: Locale,
  key: StringKey,
  tokens: Record<string, string | number> = {},
): string {
  const template: string = STRINGS[locale][key] ?? STRINGS.en[key];
  return template.replace(/\{(\w+)\}/g, (match, token: string) =>
    token in tokens ? String(tokens[token]) : match,
  );
}

export type Translator = (key: StringKey, tokens?: Record<string, string | number>) => string;

export function translatorFor(locale: Locale): Translator {
  return (key, tokens) => translate(locale, key, tokens);
}

/** Every locale must define every key, or a caregiver hits English mid-sentence. */
export function missingKeys(): { locale: Locale; key: string }[] {
  const reference = Object.keys(STRINGS.en);
  const gaps: { locale: Locale; key: string }[] = [];
  for (const locale of ["en", "es"] as Locale[]) {
    const defined = new Set(Object.keys(STRINGS[locale]));
    for (const key of reference) {
      if (!defined.has(key)) gaps.push({ locale, key });
    }
  }
  return gaps;
}
