"use client";
// frontend/components/prototypes/ReflectPanel.tsx — one request to bring validation feedback into
// Discovery, whichever routes were used.
//
// The survey and the demo notes used to each send their own request naming only their own file.
// Sent one after the other, the second could rewrite validation-results.md from its file alone and
// drop what the first had brought in. This box lists the feedback that exists, lets the user pick
// any of it (a survey still collecting answers, or a demo of an older build, may be left for later),
// and the request names what was left out as well — so the agent keeps what it already synthesized
// from that file instead of reading "not picked" as "remove" (discovery-config/CLAUDE.md).
//
// Like the other reflect buttons it only fills a draft into the workspace input (?draft=), so the
// user can add interview notes or other context before sending.
import Link from "next/link";
import { useEffect, useState } from "react";
import { getValidationEvidence, type ValidationEvidence } from "@/lib/api/validationEvidence";
import { useT } from "@/lib/i18n/provider";

type Source = "survey" | "demo";

export function ReflectPanel({ projectId, slug, version = 0 }: {
  projectId: string;
  slug: string;
  /** Bumped by the survey and demo panels when their files change, to re-read the evidence. */
  version?: number;
}) {
  const t = useT();
  const [evidence, setEvidence] = useState<ValidationEvidence | null>(null);
  const [excluded, setExcluded] = useState<Set<Source>>(new Set());
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    getValidationEvidence(projectId, slug)
      .then((e) => { if (live) { setEvidence(e); setFailed(false); } })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [projectId, slug, version]);

  if (failed) return <p className="text-sm text-rose-600">{t("reflect.loadFailed")}</p>;
  if (!evidence) return null;

  const available: { source: Source; path: string; label: string; note?: string }[] = [];
  if (evidence.survey) {
    available.push({
      source: "survey", path: evidence.survey.path,
      label: evidence.survey.responses === null
        ? t("reflect.survey")
        : t("reflect.surveyCount").replace("{n}", String(evidence.survey.responses)),
      note: evidence.survey.open ? t("reflect.surveyOpen") : undefined,
    });
  }
  if (evidence.demo) {
    available.push({
      source: "demo", path: evidence.demo.path,
      label: t("reflect.demoCount")
        .replace("{sessions}", String(evidence.demo.sessions))
        .replace("{participants}", String(evidence.demo.participants)),
    });
  }
  if (available.length === 0 && !evidence.survey_pending) return null;

  const picked = available.filter((a) => !excluded.has(a.source));
  const left = available.filter((a) => excluded.has(a.source));
  const lines = [t("reflect.draftIntro")];
  for (const a of picked) {
    const line = t(a.source === "survey" ? "reflect.draftSurvey" : "reflect.draftDemo")
      .replace("{path}", a.path);
    lines.push(a.source === "survey" && evidence.survey?.open
      ? `${line} ${t("reflect.draftSurveyOpen")}` : line);
  }
  if (left.length > 0) {
    lines.push(t("reflect.draftExcluded").replace("{paths}", left.map((a) => a.path).join(", ")));
  }
  if (picked.length > 1) lines.push(t("reflect.draftBoth"));
  const href = `/projects/${projectId}/workspace?draft=${encodeURIComponent(lines.join("\n"))}`;

  function toggle(source: Source) {
    const next = new Set(excluded);
    if (next.has(source)) next.delete(source); else next.add(source);
    setExcluded(next);
  }

  return (
    <section className="rounded-lg bg-violet-50 p-3 space-y-2" aria-label={t("reflect.title")}>
      <h2 className="font-bold text-sm">{t("reflect.title")}</h2>
      {available.length > 0 && (
        <p className="text-xs text-slate-600">
          {available.length > 1 ? t("reflect.hintPick") : t("reflect.hintOne")}
        </p>
      )}
      {available.length > 0 && (
        <ul className="space-y-1">
          {available.map((a) => (
            <li key={a.source} className="text-xs text-slate-700">
              {available.length > 1 ? (
                <label className="flex items-start gap-2">
                  <input type="checkbox" className="mt-0.5" checked={!excluded.has(a.source)}
                         onChange={() => toggle(a.source)} />
                  <span>
                    {a.label}
                    {a.note && <span className="ml-1.5 text-amber-700">· {a.note}</span>}
                    <code className="block text-[11px] text-slate-500 break-all">{a.path}</code>
                  </span>
                </label>
              ) : (
                <span>
                  {a.label}
                  {a.note && <span className="ml-1.5 text-amber-700">· {a.note}</span>}
                  <code className="block text-[11px] text-slate-500 break-all">{a.path}</code>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {evidence.survey_pending && (
        <p className="text-xs text-amber-700">{t("reflect.surveyPending")}</p>
      )}
      {evidence.results && available.length > 0 && (
        <p className="text-[11px] text-slate-500 break-all">
          {t("reflect.existing")} <code>{evidence.results}</code>
        </p>
      )}
      {available.length > 0 && (picked.length > 0 ? (
        <Link href={href}
              className="inline-block px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-700 text-white text-xs font-medium">
          {t("reflect.button")}
        </Link>
      ) : (
        <span aria-disabled="true"
              className="inline-block px-3 py-1.5 rounded-lg bg-violet-600 text-white text-xs font-medium opacity-50">
          {t("reflect.button")}
        </span>
      ))}
    </section>
  );
}
