// frontend/components/prototypes/PrototypeCard.tsx — one prototype's status +
// action buttons (rounded-xl border, icon tile, violet primary / slate
// neutral) with StageTimeline's badge
// pattern (rounded-full pill, per-status color, pulsing while active).
//
// State machine mirrors Task 7's list_prototypes contract exactly:
//   none -> building -> built -> running
//                          \-------> failed
"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";

import type { HostState, PrototypeInfo, PrototypeState } from "@/lib/api/prototypes";
import type { Dict } from "@/lib/i18n";
import { useT } from "@/lib/i18n/provider";

// Colour-free geometry, shared by every button below. Colour classes are
// each button's OWN set (never composed on top of another button's colour
// classes): Tailwind emits utility rules in a fixed internal order that
// ignores className string order, so appending e.g. `text-rose-600` after a
// constant that already carries `text-slate-700` does NOT override it — the
// slate rule wins the cascade regardless of which comes later in the string.
// Composing SECONDARY_BTN + rose overrides was tried and silently rendered
// as slate; this shape avoids ever having two same-property colour
// utilities on one element.
const BTN_BASE = "px-3.5 py-2 rounded-lg text-sm font-medium disabled:opacity-50";
const PRIMARY_BTN = `${BTN_BASE} bg-violet-600 hover:bg-violet-700 text-white disabled:hover:bg-violet-600`;
const SECONDARY_BTN = `${BTN_BASE} border border-slate-200 hover:bg-slate-50 text-slate-700 disabled:hover:bg-transparent`;
const PILL = "text-[11px] px-2 py-0.5 rounded-full shrink-0 whitespace-nowrap";
const NOTICE_ACTION =
  "shrink-0 px-2.5 py-1 rounded-md border border-amber-300 bg-white text-xs font-medium text-amber-800 hover:bg-amber-100 disabled:opacity-50";
const DANGER_BTN = `${BTN_BASE} border border-slate-200 hover:bg-rose-50 text-rose-600 disabled:hover:bg-transparent`;

// Labels are dictionary keys — module constants cannot call hooks, so they are resolved at render.
const BADGE: Record<PrototypeState, { labelKey: keyof Dict; cls: string }> = {
  none: { labelKey: "proto.statusNone", cls: "bg-slate-100 text-slate-500" },
  building: { labelKey: "proto.statusBuilding", cls: "bg-violet-100 text-violet-700 animate-pulse" },
  built: { labelKey: "proto.statusBuilt", cls: "bg-emerald-50 text-emerald-700" },
  running: { labelKey: "proto.statusRunning", cls: "bg-sky-50 text-sky-700" },
  failed: { labelKey: "proto.statusFailed", cls: "bg-rose-50 text-rose-700" },
};

export function PrototypeCard({
  info,
  onBuild,
  onOpenPreview,
  onStartHost,
  onStopHost,
  onShowLogs,
  onOpenSurvey,
  onReset,
  onWatch,
  reconcileHref,
  startingPhase,
  hostError,
  archiveUrl,
  shareUrl,
  busy,
  readOnly = false,
}: {
  info: PrototypeInfo;
  onBuild: () => void;
  onOpenPreview?: () => void;
  onStartHost: () => void;
  onStopHost: () => void;
  onShowLogs?: () => void;
  onOpenSurvey?: () => void;
  /** Wipe build + session + survey, keeping the spec. Rendered only when
   *  `info.state !== "none"` — there is nothing accumulated to clear. */
  onReset?: (slug: string) => void;
  /** Read-only members: open the build conversation to watch it (live while the owner's session is
   *  open, the past conversation otherwise). Shown once anything has been built or started. */
  onWatch?: () => void;
  /** The Discovery chat with the "bring spec-as-built.md up to date" request drafted. Shown when
   *  builds changed the prototype since the spec was last reconciled and no session is open (a
   *  session still changing it would make the result stale at once). */
  reconcileHref?: string;
  /** The step while starting hosting is in progress. `POST /host` awaits all of npm install → build →
   *  port wait (routes/prototypes.py), so in the meantime the card had only disabled
   *  buttons and read as "nothing happening". The caller polls `GET /host` and
   *  passes it in — it is state the server already records. */
  startingPhase?: HostState | null;
  /** Why starting or stopping hosting was refused. Shown inside the card, right next to the buttons. */
  hostError?: string | null;
  archiveUrl?: string;
  /** Absolute URL for sharing (`absoluteShareUrl` made absolute from the server's `access_url`).
   *  The copy button appears only when this is given and the prototype is hosted — in any other state the link
   *  returns 502, so a broken link would be shared (routes/proto_public.py).
   *
   *  This URL **contains an access token**. Participants get into the prototype with this alone,
   *  so the sharing scope is the access scope. */
  shareUrl?: string;
  busy: boolean;
  /** Viewer member. Only preview, link, logs, download and viewing surveys remain; no build, hosting or reset. */
  readOnly?: boolean;
}) {
  const t = useT();
  const badge = BADGE[info.state];
  const label = t(badge.labelKey);
  const badgeLabel =
    info.state === "running" && info.port != null ? `${label} :${info.port}` : label;

  // While hosting is starting, we know **something more accurate** than the list's state (`built`).
  // While `POST /host` awaited all of npm install → build → port wait, the card was stuck at
  // "build complete + disabled buttons" — an observed 13-minute stretch that users
  // read as "nothing happening". The server already records that step.
  //
  // `failed`/`stopped` are not used here: by then the POST has already returned
  // (failure is 502) and the list is reread, so a lingering progress indicator would be stale information.
  const PHASE_KEYS: Partial<Record<HostState, keyof Dict>> = {
    installing: "proto.hostInstalling",
    building: "proto.hostBuildingHost",
    running: "proto.hostStarting",
  };
  const phaseKey = startingPhase ? PHASE_KEYS[startingPhase] : undefined;
  const hostFailed = info.state === "built" && info.host_failed && !phaseKey;
  const reconcileDue = !readOnly && !!reconcileHref && !info.session_open
    && (info.spec_reconcile === "missing" || info.spec_reconcile === "stale");

  return (
    // Stacked, not side by side: with up to eight buttons in a shrink-0 column on the right,
    // the info column was squeezed until the status text wrapped mid-phrase and the spec
    // path truncated to a few characters. Header, notices and actions now each get the
    // card's full width.
    <div className="w-full rounded-xl border border-slate-200 bg-white px-4 py-3 flex items-start gap-3">
      <span
        className="w-10 h-10 rounded-lg bg-violet-50 text-violet-600 flex items-center justify-center text-lg shrink-0"
        aria-hidden="true"
      >
        🧪
      </span>
      <div className="flex-1 min-w-0 flex flex-col gap-2">
        <div className="min-h-10 flex flex-col justify-center">
          <div className="flex items-center gap-2 flex-wrap">
            {/* The title is the name, and the slug only when there is none. The single-prototype layout's
                slug is the constant `"prototype"` (backend proto/layout.py), so this fallback
                produced the same title in every Path A.1 project. The slug itself remains
                as an identifier and still appears in the reset aria-label and the spec path below. */}
            <span className="font-medium text-sm truncate">{info.name ?? info.slug}</span>
            <span
              className={`${PILL} ${
                phaseKey
                  ? "bg-violet-100 text-violet-700 animate-pulse"
                  : badge.cls
              }`}
              // Also tell screen readers it is in progress — a change of text alone
              // is not read out.
              aria-live={phaseKey ? "polite" : undefined}
            >
              {phaseKey ? t(phaseKey) : badgeLabel}
            </span>
            {/* The last hosting start failed. The card still reads `built` (the build is there), and
                `built` alone said nothing — the user saw "호스팅 시작 실패" (hosting failed to start)
                once, and after a reload not even that. */}
            {hostFailed && (
              <span className={`${PILL} bg-rose-50 text-rose-700`}>
                {t("proto.hostFailed")}
              </span>
            )}
            {/* Survey status. **Attached only when `state !== "none"`** — at a stage with nothing
                to build yet, "no survey" reads like a to-do and becomes noise.

                `has_survey` is needed because `response_count` is the same in two states:
                0 with no survey, and 0 with a survey that has no responses yet. Observed in
                ws-n: only 1 of 3 prototypes had a survey, but the cards did not show
                that, so there was no way to notice the other two were missing.

                A pill like the status badge, not bare text: as plain 11px text it ran into
                the warnings beside it and read as one sentence. */}
            {info.state !== "none" && (
              <span
                className={`${PILL} ${
                  info.has_survey
                    ? "bg-slate-100 text-slate-600"
                    : "bg-amber-50 text-amber-700 ring-1 ring-inset ring-amber-200"
                }`}
              >
                {info.has_survey
                  ? t("proto.surveyResponses").replace("{n}", String(info.response_count))
                  : t("proto.surveyNone")}
              </span>
            )}
          </div>
          <span className="block text-[11px] text-slate-400 mt-0.5 truncate font-mono" title={info.spec_path}>
            {info.spec_path}
          </span>
        </div>
        {hostError && (
          <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {hostError}
          </p>
        )}
        {/* The stretch where the running server is older than the source. Links sent to participants stay
            alive, but what they show is the **previous version** — new code only takes effect after
            hosting again.

            **Judged by `preview_stale`, not `session_open`.** Keyed on the session, the warning would
            vanish the moment the session closes, yet that is exactly when the user is most likely to
            assume "it has been applied" (the server still serves the previous version).

            It **states the cost of the fix too**: hosting again waits for all of npm install →
            build → server start (observed up to 13 minutes), and participant links are closed
            during that time. The "다시 호스팅" (host again) button sits inside this notice rather
            than behind another confirmation dialog, so the cost is read right before pressing.
            It is shown only when stale: always present, it would be a button whose effect is
            unclear (when already current it only closes the preview for a few minutes). */}
        {info.preview_stale && (
          <Notice
            title={t("proto.previewStale")}
            detail={t("proto.rehostDowntime")}
            action={info.state === "running" && !readOnly && (
              <button type="button" className={NOTICE_ACTION} disabled={busy} onClick={onStartHost}>
                {t("proto.rehost")}
              </button>
            )}
          />
        )}
        {reconcileDue && (
          <Notice
            title={t(info.spec_reconcile === "stale" ? "proto.reconcileStale" : "proto.reconcileMissing")}
            action={
              <Link href={reconcileHref} className={NOTICE_ACTION}>
                {t("proto.reconcile")}
              </Link>
            }
          />
        )}
        {/* flex-wrap: in `running` the buttons go up to eight: preview, link, stop, logs, download, modify,
            reset, survey. On their own row they wrap instead of squeezing the text above. */}
        <div className="flex flex-wrap items-center gap-2">
        {info.state === "none" && !readOnly && (
          <button type="button" className={PRIMARY_BTN} disabled={busy} onClick={onBuild}>
            {t("proto.startBuild")}
          </button>
        )}
        {info.state === "building" && !readOnly && (
          <button type="button" className={PRIMARY_BTN} disabled={busy} onClick={onBuild}>
            {t("proto.openSession")}
          </button>
        )}
        {info.state === "built" && (
          <>
            {!readOnly && (
              <>
                <button type="button" className={PRIMARY_BTN} disabled={busy} onClick={onStartHost}>
                  {t("proto.startHosting")}
                </button>
                <BuildButton info={info} busy={busy} onBuild={onBuild} />
              </>
            )}
            {/* After a failed start: the log says why, and stop ends whatever that start left
                running (a server that came up on the wrong port, say) — both were reachable only
                from a running card. */}
            {hostFailed && onShowLogs && (
              <button type="button" className={SECONDARY_BTN} disabled={busy} onClick={onShowLogs}>
                {t("proto.logs")}
              </button>
            )}
            {hostFailed && !readOnly && (
              <button type="button" className={SECONDARY_BTN} disabled={busy} onClick={onStopHost}>
                {t("proto.stopHosting")}
              </button>
            )}
            {archiveUrl && <ArchiveLink href={archiveUrl} />}
          </>
        )}
        {info.state === "running" && (
          <>
            {onOpenPreview && (
              <button type="button" className={PRIMARY_BTN} disabled={busy} onClick={onOpenPreview}>
                {t("proto.openPreview")}
              </button>
            )}
            {shareUrl && <CopyLinkButton url={shareUrl} disabled={busy} />}
            {/* Modifying is possible even while running. **Why it must be here**: this is the moment
                one wants to change something — right after seeing the preview. Previously
                this state had no build-related buttons at all, so hosting had to be stopped first
                for the modify button to come back. */}
            {!readOnly && (
              <>
                <BuildButton info={info} busy={busy} onBuild={onBuild} />
                <button type="button" className={SECONDARY_BTN} disabled={busy} onClick={onStopHost}>
                  {t("proto.stopHosting")}
                </button>
              </>
            )}
            {onShowLogs && (
              <button type="button" className={SECONDARY_BTN} disabled={busy} onClick={onShowLogs}>
                {t("proto.logs")}
              </button>
            )}
            {archiveUrl && <ArchiveLink href={archiveUrl} />}
          </>
        )}
        {info.state === "failed" && (
          <>
            {!readOnly && (
              <button type="button" className={PRIMARY_BTN} disabled={busy} onClick={onBuild}>
                {t("proto.continueBuild")}
              </button>
            )}
            {onShowLogs && (
              <button type="button" className={SECONDARY_BTN} disabled={busy} onClick={onShowLogs}>
                {t("proto.logs")}
              </button>
            )}
          </>
        )}
        {readOnly && onWatch && info.state !== "none" && (
          <button type="button" className={info.session_open ? PRIMARY_BTN : SECONDARY_BTN}
                  disabled={busy} onClick={onWatch}>
            {t(info.session_open ? "proto.watchLive" : "proto.watchBuild")}
          </button>
        )}
        {info.state !== "none" && onReset && !readOnly && (
          <button
            type="button"
            aria-label={`${info.slug} ${t("proto.resetAria")}`}
            disabled={busy}
            onClick={() => onReset(info.slug)}
            className={DANGER_BTN}
          >
            {t("proto.reset")}
          </button>
        )}
        {/* The survey can always be opened regardless of build state: questions can be drafted
            before the build, and responses can be aggregated after hosting ends.
            It opens as a state separate from the build drawer, so they do not hide each other. */}
        {onOpenSurvey && (
          <button type="button" className={SECONDARY_BTN} disabled={busy} onClick={onOpenSurvey}>
            {t("proto.survey")}
          </button>
        )}
        </div>
      </div>
    </div>
  );
}

/** A warning that needs the user's attention, on its own full-width row: a short title, an
 *  optional line on what fixing it costs, and the fixing action at the right. */
function Notice({
  title, detail, action,
}: { title: string; detail?: string; action?: ReactNode }) {
  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
      <span aria-hidden="true" className="text-amber-500 text-sm leading-none">⚠</span>
      <div className="flex-1 min-w-[12rem] text-xs">
        <p className="font-medium text-amber-800">{title}</p>
        {detail && <p className="text-amber-700 mt-0.5">{detail}</p>}
      </div>
      {action}
    </div>
  );
}

/** The button that works on an already-built prototype. **One action, two names.**
 *
 *  If a session is already open, the job is to return to it, so it is "세션 열기" (open session).
 *  Otherwise it opens a new session, and what that session asks has already been split by the
 *  backend — "what to improve" for a completed build, "what to continue" for a build that died
 *  without completing (proto/session's handoff and resume branches). From the user's side both are
 *  modifications, so they go by one name.
 *
 *  Why `failed` does not use this component: what that state needs is not modifying but
 *  finishing ("이어서 하기", continue), and the button must be primary — that card has no other
 *  main action. */
function BuildButton({
  info, busy, onBuild,
}: { info: PrototypeInfo; busy: boolean; onBuild: () => void }) {
  const t = useT();
  return (
    <button type="button" className={SECONDARY_BTN} disabled={busy} onClick={onBuild}>
      {t(info.session_open ? "proto.openSession" : "proto.modify")}
    </button>
  );
}

/** Copies the preview link to the clipboard. Its purpose is handing out the link to participants in a workshop,
 *  so the value must be an **absolute URL** (the caller builds it with `absoluteShareUrl`).
 *
 *  Why "복사됨" (copied) reverts after 2 seconds: whether a second copy actually happened must be
 *  distinguishable on screen. If the label stayed "복사됨" permanently, you could not tell whether you pressed it.
 *
 *  Failures are not swallowed — `navigator.clipboard` is missing or throws on non-HTTPS origins or
 *  permission denial. Showing "복사됨" then would leave the user pasting an empty clipboard
 *  with no idea why. */
function CopyLinkButton({ url, disabled }: { url: string; disabled: boolean }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Clean up so setState is not called after unmount (hosting stopped, list refreshed).
  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
    } catch {
      return;   // do not pretend it succeeded
    }
    setCopied(true);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopied(false), 2000);
  }

  return (
    <button type="button" className={SECONDARY_BTN} disabled={disabled}
            onClick={() => void copy()}>
      {copied ? t("proto.copied") : t("proto.copyLink")}
    </button>
  );
}

/** An <a>, not a button: the dev-team handoff is a plain file download, so
 *  the browser handles Content-Disposition and the filename (same shape as
 *  the survey CSV link). */
function ArchiveLink({ href }: { href: string }) {
  const t = useT();
  return (
    <a href={href} className={SECONDARY_BTN}>
      {t("proto.download")}
    </a>
  );
}
