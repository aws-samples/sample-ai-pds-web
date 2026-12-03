import type { ManualSection } from "../types";

export const survey: ManualSection = {
  id: "survey",
  title: "Validation surveys",
  lede: "Collect reactions from people who used the prototype and feed them back into the Discovery documents.",
  blocks: [
    {
      kind: "diagram",
      id: "validation-loop",
      caption: "Prototype → survey → revision. Each turn of this loop changes what your judgment rests on.",
      nodes: {
        build: { label: "Build or change the prototype", to: "prototypes" },
        ask: { label: "Collect reactions in a survey", to: "limits-survey" },
        reflect: { label: "Feed the results into the documents", to: "feedback" },
      },
    },
    {
      kind: "md",
      md: `Surveys start from the **Validation** button on a prototype card. One prototype carries one survey.`,
    },
    {
      kind: "mockup",
      id: "survey-panel",
      caption: "The survey panel — generating questions, sharing the link, and the rollup in one place",
    },
    {
      kind: "steps",
      items: [
        "**Generate questions** — built from the validation hypotheses and feature list in the prototype spec, together with the evidence in the Envision artifacts.",
        "**Copy link** and send it to respondents. It opens without an account.",
        "As responses arrive, **Refresh** updates the rollup.",
        "**Synthesize results** — the AI reads the responses and lays out what was confirmed and what was contradicted.",
        "**Export CSV** gives you every individual response.",
      ],
    },
    { kind: "heading", id: "questions-source", text: "What the questions are built from" },
    {
      kind: "md",
      md: `The prototype spec is not enough on its own. Its problem statement and business value are a
one- or two-line summary, and the evidence behind that summary — how severe and how frequent each
pain point is, the workaround people use today, the industry and how the work is done now — exists
only in the Envision artifacts. A survey validates that evidence, so questions written from the
summary alone do not know what they are validating.

So **the pain-point analysis and the business-context document are read along with the spec when
they exist.** Without them the questions still get generated, but only from the spec summary — it is
worth checking that the Envision-stage documents are still there before you generate a survey.

Some specs carry no validation hypothesis (the Path B spec format, the one you get when you start
from use cases, has no such section). In that case the **top-priority** item in the pain-point
analysis becomes the hypothesis to validate.

When the prototype's \`change-history.md\` holds [values the builder decided](/manual#modify),
those are read too. Where a respondent could judge a value from their own work, up to two questions
ask **whether it fits that work** (for example, "The screen's default deadline is 7 days — how does
that compare with your work?"). The questions say the value is a placeholder, and implementation
details such as colours or button placement are not asked about.`,
    },
    { kind: "heading", id: "questions-philosophy", text: "What the questions ask, and what they leave out" },
    {
      kind: "md",
      md: `The questions are written on the assumption that **what the respondent saw was a demo**. Some
things are deliberately not asked:

- Performance and response time
- Security
- The accuracy of the data on screen
- When it could be adopted

The prototype was not built to satisfy any of those, so a low score on them tells you nothing you
can act on. Instead the questions ask, hypothetically, **whether the approach would be right if
this were adopted for real work**.

Feature questions include a **"did not use it / not applicable"** option. Without it, respondents
guess at features they never reached, and the rollup can no longer separate signal from noise. The
notice respondents see says the same thing — judge the direction, not the polish.

When the spec lists target users, **the first question asks for the respondent's role**. The options
are the spec's target users plus **"None of these / Other"**, and the question is required. Synthesizing
results splits every other question by that answer — scores and choices into per-persona tables, and
each free response tagged with the respondent's role, such as \`[store manager]\`. This is where a
good overall average hiding a low score from the actual users shows up.`,
    },
    { kind: "heading", id: "limits-survey", text: "Limits" },
    {
      kind: "md",
      md: `| Item | Limit |
|---|---|
| Responses per survey | 1,000 |
| Length of one answer | 2,000 characters |

This is the only path that is used without signing in, so the limits are deliberately tight. At
the ceiling you see *The response limit has been reached* and the survey has to be closed.`,
    },
    { kind: "heading", id: "close", text: "Closing, and starting another" },
    {
      kind: "md",
      md: `**Close the survey** stops the link from accepting responses (*This survey is closed*).
After a substantial change to the prototype, **Create a new survey** is usually the right move —
it keeps reactions to the new screens out of the same bucket as the old ones.`,
    },
    { kind: "heading", id: "feedback", text: "Feeding it back into Discovery" },
    {
      kind: "md",
      md: `**Synthesize results** does not only put something on screen. It is saved as
\`survey-aggregate.md\` in that prototype's document folder, so you can open it in
[Document Review](/manual#review). **Each prototype gets its own file** — build several prototypes,
run a survey on each, and the results never overwrite one another. Synthesize again after more
responses arrive and only this file is refreshed with the latest numbers. It also records when the
survey started — and, once closed, when it closed — so the AI can place the responses against the
prototype's change history without asking you.

The survey is not a feature that ends at a results screen. **Bring into Discovery** in **Bring validation
feedback into Discovery**, at the bottom of the Validation area, takes you to the workspace chat with a
request naming the aggregate file already in the input.
Send it and the agent uses this aggregate to write the theme analysis, pain point
validation and build decision into \`validation-results.md\` and carries them into the Discovery
document. That synthesis is the agent's document, so synthesizing again or resetting the prototype
never erases it. If you heard feedback outside the survey or have interview notes,
[attach](/manual#attach) them too.

If a hypothesis was contradicted, the point of the loop is not to stop at editing the document —
change the prototype too ([continue improving](/manual#complete-card)) and ask again.

If the same spec was built as [variants by form](/manual#variants), a note takes the place of this box on a variant card, and on the original card until
one is adopted or when another variant was adopted. A variant's
evidence goes to Discovery from the comparison table under the original card, with **Reflect the comparison in
Discovery** once one variant is adopted.`,
    },
    { kind: "heading", id: "demo-notes", text: "Demo notes" },
    {
      kind: "md",
      md: `In a one-day workshop with no time for a survey, show the screens to 3–5 target users in person and
record it under **Demo notes** in the **Validation** area. Record participants by role and count
(no names), each task they tried with an outcome (done, stuck, not tried) and a note, and what
you observed.

If you are not sure what to ask people to try, press **Suggest tasks** under **Suggested tasks**.
Candidates are drawn from the spec's features, flows and validation hypothesis, the change history
and the pain point analysis, each tagged with the pain point it checks. Only the tasks you tick are
added, and you can edit their wording. An outcome has no default — it must be picked before
saving. The list does not change by itself when a build session changes the spec or the change
history; it stays put so several participants can be compared on the same tasks, and **Suggest
again** gets a list for the current build when you choose. While a build is in progress,
suggesting waits until it finishes.

Every save is written next to the spec as \`demo-notes.md\`, with the build generation that was
shown. Send it to Discovery from the same **Bring validation feedback into Discovery** box as the
survey, and the agent reads the file as the "interviews or demos" feedback the validation rule
describes and synthesizes it into \`validation-results.md\`.

**If you used both a survey and demos,** both appear in that box, ticked by default, and are
synthesized together in one request. The same people may have taken part in both, so the response
count and the demo participant count are reported separately rather than added up, and the two are
compared per pain point for agreement or disagreement. Untick anything to leave out this time — a
survey still collecting answers, or a demo of an older build. A left-out file is named in the request
as left out, so whatever \`validation-results.md\` already says from it stays. Records survive a prototype reset. Recording is optional; skipping
validation is still possible.`,
    },
    {
      kind: "md",
      md: `For a [skill-form](/manual#solution-form) prototype, demo notes carry two more things.

**Skill calls are checked per task**, because a right skill that is never invoked is unusable. **Suggest tasks** gives
each task the skill it should invoke (**Expected skill**), taken from the prototype's skill list, and adds one off-scope
task the skills do not cover — its expected skill is *No skill should be invoked*. Tasks come as chat requests, and for
AI tool + existing system at least one continuity task (picking up a record someone left before) is included. You can
change the expected skill or leave it at *Not checked*.

Link a task to the preview **Conversation** used in that demo and **Invoked** shows the skills actually invoked. Comparing
the two and picking the **Call judgment** (Right · Wrong) is up to **the person who watched** — it is never derived and
starts unpicked, and a task with a linked conversation and an expected skill needs one before saving. You still pick each
task's outcome (done, stuck, not tried) yourself.

Under **Preview execution (optional)**, **Load preview conversations** lists the archived conversations. Pick the ones
used in this demo to attach a *N conversation(s) · N turn(s) · skills … · N tool call(s) · N record write(s)* summary to
the record; the conversations you link to tasks come from the same list. Judged records get an *expected → actual*
column in \`demo-notes.md\`, and the handoff package's \`fidelity.md\` reports how the judged calls came out.`,
    },
  ],
};
