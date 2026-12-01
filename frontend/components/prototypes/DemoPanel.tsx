"use client";
// frontend/components/prototypes/DemoPanel.tsx — record an in-person demo as validation feedback.
//
// The light route for one-day workshops: show the build to a few target users, then write down
// who took part (role and count, no names), what they tried and how it went. The backend renders
// every record into demo-notes.md next to the spec, which Discovery's Step 6 reads as the
// "interviews or demos" feedback the validation rule offers (backend proto/demo_notes.py). It is
// optional — nothing here blocks skipping validation.
//
// "What do I write under tasks?" was the most common question, so the panel suggests tasks drawn
// from the project's documents (backend proto/demo_tasks.py) when asked to — opening the panel
// costs no model call. They are candidates to tick, not pre-filled rows, and a task's outcome
// starts unpicked: a default of "done" would be saved unchecked in a busy workshop and read by
// Step 6 as evidence.
//
// Skill forms add one check per task: which skill the request should invoke (or none, for a
// request outside the skills' scope), the preview conversation it ran in, and whether the call was
// right. The panel shows the expected and the actual side by side; the judgment is the person's —
// a different skill may still have been the right call — and starts unpicked like the outcome.
import { useCallback, useEffect, useState } from "react";
import {
  addDemoRecord, deleteDemoRecord, getDemoTasks, getPreviewActivity, listDemoRecords,
  suggestDemoTasks, sumPreview,
  type DemoOutcome, type DemoParticipant, type DemoRecord, type DemoTask, type DemoTasksView,
  type PreviewConversation, type PreviewSummary, type SkillCall, type SkillInfo, type SuggestedTask,
} from "@/lib/api/demoRecords";
import { useT } from "@/lib/i18n/provider";

const OUTCOMES: DemoOutcome[] = ["done", "stuck", "skipped"];
// The count is held as typed text so clearing the field does not snap it back to a number.
type ParticipantDraft = { role: string; count: string };
const EMPTY_PARTICIPANT: ParticipantDraft = { role: "", count: "1" };
// `suggested` ties a row to the suggestion it came from, so its checkbox stays ticked after the
// wording is edited; `outcome: ""` is "not picked yet".
// `conversation` is the preview conversation linked to the row (skill forms); its skills become
// `invoked_skills` on save.
type TaskDraft = Omit<DemoTask, "outcome"> & {
  outcome: DemoOutcome | ""; suggested?: string; conversation?: string;
};
/** Select values for the expected skill: not checked, and "no skill should be invoked". */
const UNSET = "__unset";
const NONE = "__none";
const SKILL_CALLS: SkillCall[] = ["right", "wrong"];
const EMPTY_TASK: TaskDraft = { task: "", outcome: "", note: "" };
/** How often to look again while a build session blocks suggesting. */
const BUILD_POLL_MS = 15_000;

const input = "rounded-lg border border-slate-200 px-2 py-1 text-xs";
const smallButton = "px-2 py-1 rounded-lg border border-slate-200 text-xs hover:bg-slate-50 disabled:opacity-50";

export function DemoPanel({ projectId, slug, readOnly = false, onChanged, form }: {
  projectId: string;
  slug: string;
  /** The prototype's deliverable form; skill forms can attach the preview's execution summary. */
  form?: string;
  /** Called after a record is saved or deleted, so the reflect box re-reads the evidence. */
  onChanged?: () => void;
  /** Viewer member — sees the records, cannot add or delete. */
  readOnly?: boolean;
}) {
  const t = useT();
  const [records, setRecords] = useState<DemoRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [participants, setParticipants] = useState<ParticipantDraft[]>([{ ...EMPTY_PARTICIPANT }]);
  const [tasks, setTasks] = useState<TaskDraft[]>([{ ...EMPTY_TASK }]);
  const [notes, setNotes] = useState("");
  // Skill-form previews: conversations to pick for the execution summary (backend skill_runtime).
  const skillForm = form === "ai-tool" || form === "ai-tool-with-system";
  const [activity, setActivity] = useState<PreviewConversation[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [activityError, setActivityError] = useState(false);
  const pickedRows = (activity ?? []).filter((r) => picked.includes(r.id));
  const preview: PreviewSummary | null = pickedRows.length ? sumPreview(pickedRows) : null;

  async function loadActivity() {
    setActivityError(false);
    try {
      setActivity((await getPreviewActivity(projectId, slug)).conversations);
    } catch {
      setActivityError(true);
    }
  }

  const reload = useCallback(async () => {
    try {
      const body = await listDemoRecords(projectId, slug);
      setRecords(body.records);
    } catch {
      setError(t("demo.loadFailed"));
    }
  }, [projectId, slug, t]);

  useEffect(() => { void reload(); }, [reload]);

  // ---- suggested tasks ----
  const [suggest, setSuggest] = useState<DemoTasksView | null>(null);
  const [suggesting, setSuggesting] = useState(false);
  const [suggestError, setSuggestError] = useState(false);

  const generate = useCallback(async (refresh: boolean) => {
    setSuggesting(true);
    setSuggestError(false);
    try {
      setSuggest(await suggestDemoTasks(projectId, slug, refresh));
    } catch {
      // A 409 means a build started in between; the next look shows it as building.
      setSuggestError(true);
    } finally {
      setSuggesting(false);
    }
  }, [projectId, slug]);

  const lookUp = useCallback(async () => {
    if (readOnly) return;
    try {
      const view = await getDemoTasks(projectId, slug);
      setSuggest(view);
      setSuggestError(false);
      // Only reads: generating is the user's call (a model call, and a list that must not
      // change under someone mid-demo). Viewers never get here — they cannot ask for one.
    } catch {
      setSuggestError(true);
    }
  }, [projectId, slug, readOnly]);

  useEffect(() => { void lookUp(); }, [lookUp]);

  const waitingForBuild = !!suggest?.building && !suggest.suggestion;
  useEffect(() => {
    if (!waitingForBuild) return;
    const id = window.setInterval(() => { void lookUp(); }, BUILD_POLL_MS);
    return () => window.clearInterval(id);
  }, [waitingForBuild, lookUp]);

  const isPicked = (s: SuggestedTask) => tasks.some((x) => x.suggested === s.task);

  function rowFor(s: SuggestedTask): TaskDraft {
    return { task: s.task, outcome: "", note: "", validates: s.validates, suggested: s.task,
             ...(skillForm ? { expected_skill: s.expected_skill ?? null } : {}) };
  }

  function addSuggested(list: SuggestedTask[]) {
    const fresh = list.filter((s) => !isPicked(s)).map(rowFor);
    if (fresh.length === 0) return;
    // An untouched blank row would sit above the added ones and look like a task to fill in.
    const kept = tasks.filter((x) => x.task.trim() || x.note.trim() || x.outcome);
    setTasks([...kept, ...fresh]);
  }

  function toggleSuggested(s: SuggestedTask) {
    if (!isPicked(s)) {
      addSuggested([s]);
      return;
    }
    const rest = tasks.filter((x) => x.suggested !== s.task);
    setTasks(rest.length > 0 ? rest : [{ ...EMPTY_TASK }]);
  }

  const filledParticipants: DemoParticipant[] = participants
    .map((p) => ({ role: p.role.trim(), count: Number.parseInt(p.count, 10) }))
    .filter((p) => p.role && Number.isInteger(p.count) && p.count >= 1 && p.count <= 100);
  const typedTasks = tasks
    .map((x) => ({ ...x, task: x.task.trim(), note: x.note.trim() }))
    .filter((x) => x.task);
  const outcomeMissing = typedTasks.some((x) => !x.outcome);
  const catalog: SkillInfo[] = suggest?.skills ?? [];
  const invokedFor = (x: TaskDraft): string[] | null => {
    const row = x.conversation ? (activity ?? []).find((r) => r.id === x.conversation) : undefined;
    return row ? row.skills : null;
  };
  // A linked conversation with an expectation is a check someone watched: it needs their judgment.
  const judgmentMissing = skillForm && typedTasks.some((x) =>
    x.expected_skill != null && invokedFor(x) !== null && !x.skill_call);
  const filledTasks: DemoTask[] = typedTasks.map((
    { suggested: _s, conversation: _c, validates, expected_skill, skill_call, invoked_skills: _i, ...x },
    i) => {
    const checked = skillForm && expected_skill != null;
    const invoked = checked ? invokedFor(typedTasks[i]) : null;
    return {
      ...x, outcome: x.outcome as DemoOutcome, ...(validates ? { validates } : {}),
      ...(checked ? { expected_skill, ...(invoked !== null ? { invoked_skills: invoked } : {}),
                      ...(skill_call ? { skill_call } : {}) } : {}),
    };
  });

  function setTask(i: number, patch: Partial<TaskDraft>) {
    setTasks(tasks.map((q, j) => (j === i ? { ...q, ...patch } : q)));
  }

  async function handleSave() {
    setBusy(true);
    setError(null);
    try {
      await addDemoRecord(projectId, slug, {
        participants: filledParticipants, tasks: filledTasks, notes: notes.trim(),
        ...(preview ? { preview } : {}),
      });
      setParticipants([{ ...EMPTY_PARTICIPANT }]);
      setPicked([]);
      setTasks([{ ...EMPTY_TASK }]);
      setNotes("");
      await reload();
      onChanged?.();
    } catch {
      setError(t("demo.saveFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(id: string) {
    setBusy(true);
    setError(null);
    try {
      await deleteDemoRecord(projectId, slug, id);
      await reload();
      onChanged?.();
    } catch {
      setError(t("demo.deleteFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-3" aria-label={t("demo.title")}>
      <div>
        <h2 className="font-bold">{t("demo.title")}</h2>
        <p className="text-xs text-slate-500 mt-1">{t("demo.hint")}</p>
      </div>
      {error && <p className="text-sm text-rose-600">{error}</p>}

      {records.length > 0 && (
        <ul className="space-y-2" aria-label={t("demo.listLabel")}>
          {records.map((r) => (
            <li key={r.id} className="rounded-lg border border-slate-200 p-3 text-xs space-y-1">
              <div className="flex items-center gap-2">
                <span className="font-medium text-slate-700">
                  {r.at.replace("T", " ").slice(0, 16)} UTC
                  {r.gen !== null ? ` · gen ${r.gen}` : ""}
                </span>
                <span className="text-slate-500">
                  {r.participants.map((p) => `${p.role} ${p.count}`).join(", ")}
                </span>
                {!readOnly && (
                  <button type="button" onClick={() => void handleDelete(r.id)} disabled={busy}
                          aria-label={t("demo.deleteAria")}
                          className="ml-auto text-slate-400 hover:text-rose-600 disabled:opacity-50">
                    {t("demo.delete")}
                  </button>
                )}
              </div>
              {r.tasks.length > 0 && (
                <p className="text-slate-600">
                  {r.tasks.map((x) => `${x.task}: ${t(`demo.outcome.${x.outcome}`)}`).join(" · ")}
                </p>
              )}
              {r.preview && <p className="text-slate-500">{previewLine(t, r.preview)}</p>}
              {r.tasks.some((x) => x.skill_call) && (
                <p className="text-slate-500">
                  {t("demo.skill.tally")
                    .replace("{right}", String(r.tasks.filter((x) => x.skill_call === "right").length))
                    .replace("{wrong}", String(r.tasks.filter((x) => x.skill_call === "wrong").length))}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}

      {!readOnly && (
        <div className="rounded-lg border border-slate-200 p-3 space-y-3">
          <fieldset className="space-y-1.5">
            <legend className="text-xs font-medium text-slate-700">{t("demo.participants")}</legend>
            <p className="text-[11px] text-slate-500">{t("demo.participantsHint")}</p>
            {participants.map((p, i) => (
              <div key={i} className="flex gap-2">
                <input className={`${input} flex-1`} value={p.role} maxLength={80}
                       aria-label={t("demo.role")} placeholder={t("demo.rolePlaceholder")}
                       onChange={(e) => setParticipants(participants.map((q, j) =>
                         j === i ? { ...q, role: e.target.value } : q))} />
                <input className={`${input} w-16`} type="number" min={1} max={100} value={p.count}
                       aria-label={t("demo.count")}
                       onChange={(e) => setParticipants(participants.map((q, j) =>
                         j === i ? { ...q, count: e.target.value } : q))} />
              </div>
            ))}
            <button type="button" className={smallButton}
                    onClick={() => setParticipants([...participants, { ...EMPTY_PARTICIPANT }])}>
              {t("demo.addParticipant")}
            </button>
          </fieldset>

          <SuggestionBox view={suggest} busy={suggesting} failed={suggestError}
                         isPicked={isPicked} onToggle={toggleSuggested}
                         onAddAll={() => addSuggested(suggest?.suggestion?.tasks ?? [])}
                         onRefresh={() => void generate(!suggest?.stale)}
                         onGenerate={() => void generate(false)}
                         onRetry={() => void (suggest
                           ? generate(!!suggest.suggestion && !suggest.stale) : lookUp())} />

          <fieldset className="space-y-1.5">
            <legend className="text-xs font-medium text-slate-700">{t("demo.tasks")}</legend>
            {tasks.map((x, i) => (
              <div key={i} className="flex flex-wrap gap-2">
                <div className="flex-1 min-w-40 space-y-0.5">
                  <input className={`${input} w-full`} value={x.task} maxLength={200}
                         aria-label={t("demo.task")} placeholder={t("demo.taskPlaceholder")}
                         onChange={(e) => setTasks(tasks.map((q, j) =>
                           j === i ? { ...q, task: e.target.value } : q))} />
                  {x.validates && (
                    <p className="text-[11px] text-violet-700">
                      {t("demo.suggest.validates")}: {x.validates}
                    </p>
                  )}
                </div>
                <select className={`${input} self-start`} value={x.outcome}
                        aria-label={t("demo.outcome")}
                        onChange={(e) => setTasks(tasks.map((q, j) =>
                          j === i ? { ...q, outcome: e.target.value as DemoOutcome | "" } : q))}>
                  <option value="" disabled>{t("demo.outcomePick")}</option>
                  {OUTCOMES.map((o) => <option key={o} value={o}>{t(`demo.outcome.${o}`)}</option>)}
                </select>
                <input className={`${input} flex-1 min-w-40 self-start`} value={x.note} maxLength={500}
                       aria-label={t("demo.note")} placeholder={t("demo.notePlaceholder")}
                       onChange={(e) => setTasks(tasks.map((q, j) =>
                         j === i ? { ...q, note: e.target.value } : q))} />
                {skillForm && (
                  <SkillCheck task={x} catalog={catalog} activity={activity}
                              invoked={invokedFor(x)} onChange={(patch) => setTask(i, patch)} />
                )}
              </div>
            ))}
            {skillForm && <p className="text-[11px] text-slate-500">{t("demo.skill.hint")}</p>}
            <button type="button" className={smallButton}
                    onClick={() => setTasks([...tasks, { ...EMPTY_TASK }])}>
              {t("demo.addTask")}
            </button>
          </fieldset>

          {skillForm && (
            <fieldset className="space-y-1.5" data-testid="preview-activity">
              <legend className="text-xs font-medium text-slate-700">{t("demo.preview.title")}</legend>
              <p className="text-[11px] text-slate-500">{t("demo.preview.hint")}</p>
              <button type="button" className={smallButton} onClick={() => void loadActivity()}>
                {activity ? t("demo.preview.reload") : t("demo.preview.load")}
              </button>
              {activityError && <p className="text-xs text-rose-600">{t("demo.preview.failed")}</p>}
              {activity && activity.length === 0 && (
                <p className="text-xs text-slate-500">{t("demo.preview.none")}</p>
              )}
              {activity && activity.map((r) => (
                <label key={r.id} className="flex items-start gap-2 text-xs">
                  <input type="checkbox" checked={picked.includes(r.id)}
                         onChange={() => setPicked((p) => p.includes(r.id)
                           ? p.filter((x) => x !== r.id) : [...p, r.id])} />
                  <span>
                    <span className="text-slate-700">
                      {(r.last_at ?? "").replace("T", " ").slice(0, 16)} · {r.first_request}
                    </span>
                    <span className="block text-slate-500">{previewLine(t, r)}</span>
                  </span>
                </label>
              ))}
              {preview && <p className="text-xs text-violet-700">{previewLine(t, preview)}</p>}
            </fieldset>
          )}

          <label className="block space-y-1">
            <span className="text-xs font-medium text-slate-700">{t("demo.notes")}</span>
            <textarea className={`${input} w-full h-20`} value={notes} maxLength={4000}
                      placeholder={t("demo.notesPlaceholder")}
                      onChange={(e) => setNotes(e.target.value)} />
          </label>

          {outcomeMissing && (
            <p className="text-xs text-amber-700">{t("demo.outcomeMissing")}</p>
          )}
          {judgmentMissing && (
            <p className="text-xs text-amber-700">{t("demo.skill.judgeMissing")}</p>
          )}
          <button type="button" onClick={() => void handleSave()}
                  disabled={busy || filledParticipants.length === 0 || outcomeMissing || judgmentMissing}
                  className="px-3 py-1.5 rounded-lg bg-violet-600 text-white text-xs font-medium disabled:opacity-50">
            {busy ? t("demo.saving") : t("demo.save")}
          </button>
        </div>
      )}
    </section>
  );
}

/** One task's skill check: expected skill, the conversation it ran in, what was invoked, the judgment. */
function SkillCheck({ task, catalog, activity, invoked, onChange }: {
  task: TaskDraft;
  catalog: SkillInfo[];
  activity: PreviewConversation[] | null;
  invoked: string[] | null;
  onChange: (patch: Partial<TaskDraft>) => void;
}) {
  const t = useT();
  const expected = task.expected_skill;
  const value = expected == null ? UNSET : expected === "" ? NONE : expected;
  // A suggestion may name a skill that has since been renamed: keep it selectable.
  const names = catalog.map((s) => s.name);
  if (expected && !names.includes(expected)) names.push(expected);
  return (
    <div className="basis-full flex flex-wrap items-center gap-2 pl-1 text-[11px] text-slate-600"
         data-testid="skill-check">
      <label className="flex items-center gap-1">
        {t("demo.skill.expected")}
        <select className={input} value={value} aria-label={t("demo.skill.expected")}
                onChange={(e) => {
                  const v = e.target.value;
                  onChange({ expected_skill: v === UNSET ? null : v === NONE ? "" : v,
                             ...(v === UNSET ? { skill_call: null } : {}) });
                }}>
          <option value={UNSET}>{t("demo.skill.unset")}</option>
          <option value={NONE}>{t("demo.skill.none")}</option>
          {names.map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
      {expected != null && (activity ? (
        <label className="flex items-center gap-1">
          {t("demo.skill.conversation")}
          <select className={`${input} max-w-56`} value={task.conversation ?? ""}
                  aria-label={t("demo.skill.conversation")}
                  onChange={(e) => onChange({ conversation: e.target.value || undefined })}>
            <option value="">{t("demo.skill.noConversation")}</option>
            {activity.map((r) => (
              <option key={r.id} value={r.id}>
                {(r.last_at ?? "").replace("T", " ").slice(0, 16)} · {r.first_request}
              </option>
            ))}
          </select>
        </label>
      ) : <span className="text-slate-400">{t("demo.skill.loadHint")}</span>)}
      {expected != null && invoked !== null && (
        <span>
          {t("demo.skill.actual")}: {invoked.length ? invoked.join(", ") : t("demo.preview.noSkill")}
        </span>
      )}
      {expected != null && (
        <select className={input} value={task.skill_call ?? ""} aria-label={t("demo.skill.judge")}
                onChange={(e) => onChange({ skill_call: (e.target.value || null) as SkillCall | null })}>
          <option value="">{t("demo.skill.judgePick")}</option>
          {SKILL_CALLS.map((c) => <option key={c} value={c}>{t(`demo.skill.${c}`)}</option>)}
        </select>
      )}
    </div>
  );
}

function previewLine(t: ReturnType<typeof useT>, p: PreviewSummary): string {
  return t("demo.preview.line")
    .replace("{conversations}", String(p.conversations))
    .replace("{turns}", String(p.turns))
    .replace("{skills}", p.skills.length ? p.skills.join(", ") : t("demo.preview.noSkill"))
    .replace("{tool_calls}", String(p.tool_calls))
    .replace("{record_writes}", String(p.record_writes));
}

function SuggestionBox({
  view, busy, failed, isPicked, onToggle, onAddAll, onRefresh, onGenerate, onRetry,
}: {
  view: DemoTasksView | null;
  busy: boolean;
  failed: boolean;
  isPicked: (s: SuggestedTask) => boolean;
  onToggle: (s: SuggestedTask) => void;
  onAddAll: () => void;
  onRefresh: () => void;
  onGenerate: () => void;
  onRetry: () => void;
}) {
  const t = useT();
  const suggestion = view?.suggestion ?? null;
  return (
    <section className="rounded-lg bg-slate-50 p-3 space-y-2" aria-label={t("demo.suggest.title")}>
      <div className="flex items-center gap-2">
        <h3 className="text-xs font-medium text-slate-700">{t("demo.suggest.title")}</h3>
        {suggestion && (
          <div className="ml-auto flex gap-2">
            <button type="button" className={smallButton} onClick={onAddAll}
                    disabled={busy || suggestion.tasks.every(isPicked)}>
              {t("demo.suggest.addAll")}
            </button>
            {!view?.stale && (
              <button type="button" className={smallButton} onClick={onRefresh}
                      disabled={busy || view?.building}>
                {t("demo.suggest.refresh")}
              </button>
            )}
          </div>
        )}
      </div>
      {suggestion?.hypothesis && (
        <p className="text-xs text-slate-700">
          <span className="font-medium">{t("demo.suggest.hypothesis")}:</span> {suggestion.hypothesis}
        </p>
      )}
      {view?.stale && suggestion && (
        <div className="rounded-lg bg-amber-50 p-2 flex flex-wrap items-center gap-2">
          <p className="text-[11px] text-amber-800 flex-1 min-w-48">{t("demo.suggest.stale")}</p>
          <button type="button" className={smallButton} onClick={onRefresh}
                  disabled={busy || view.building}>
            {t("demo.suggest.refresh")}
          </button>
        </div>
      )}
      {view && !suggestion && !busy && !failed && (
        <div className="space-y-1.5">
          <p className="text-[11px] text-slate-500">{t("demo.suggest.intro")}</p>
          <button type="button" onClick={onGenerate} disabled={view.building}
                  className="px-3 py-1.5 rounded-lg bg-violet-600 text-white text-xs font-medium disabled:opacity-50">
            {t("demo.suggest.generate")}
          </button>
        </div>
      )}
      {busy && <p className="text-xs text-slate-500">{t("demo.suggest.loading")}</p>}
      {!busy && view?.building && !suggestion && (
        <p className="text-xs text-slate-500">{t("demo.suggest.building")}</p>
      )}
      {!busy && failed && (
        <div className="flex items-center gap-2">
          <p className="text-xs text-rose-600">{t("demo.suggest.failed")}</p>
          <button type="button" className={smallButton} onClick={onRetry}>
            {t("demo.suggest.retry")}
          </button>
        </div>
      )}
      {suggestion && (
        <>
          <p className="text-[11px] text-slate-500">{t("demo.suggest.hint")}</p>
          <ul className="space-y-1">
            {suggestion.tasks.map((s) => (
              <li key={s.task}>
                <label className="flex items-start gap-2 text-xs text-slate-700">
                  <input type="checkbox" className="mt-0.5" checked={isPicked(s)}
                         onChange={() => onToggle(s)} />
                  <span>
                    {s.task}
                    {s.validates && (
                      <span className="ml-1.5 text-[11px] text-violet-700">· {s.validates}</span>
                    )}
                    {s.expected_skill != null && (
                      <span className="ml-1.5 text-[11px] text-slate-500">
                        · {t("demo.skill.expected")}: {s.expected_skill || t("demo.skill.none")}
                      </span>
                    )}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
