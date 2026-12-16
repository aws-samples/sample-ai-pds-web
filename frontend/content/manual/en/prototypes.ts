import type { ManualSection } from "../types";

export const prototypes: ManualSection = {
  id: "prototypes",
  title: "Building prototypes",
  lede: "Turn a spec into an app that actually runs, then share a link so people can try it.",
  blocks: [
    {
      kind: "md",
      md: `Once Discovery has written a prototype spec, it shows up as a card in the
Prototypes tab. One card is one prototype, and the status badge tells you how far it has got.
The card's title is the product name written in the spec, with the spec's file path beneath it; a
spec that names no product shows its identifier instead.

The colours and typeface come from whatever the administrator uploaded under
[Brand design](/manual#brand-design). With nothing uploaded, prototypes use the default look.`,
    },
    {
      kind: "mockup",
      id: "prototype-card",
      caption: "A prototype card, and the completion card that appears when the build finishes",
    },
    {
      kind: "md",
      md: `| Status | Meaning | What to do next |
|---|---|---|
| Not built | Nothing has been built yet | **Start build** |
| Building | It is being built right now | **Open session** to watch |
| Built | It exists but is not running | **Start hosting** · **Modify** |
| Running | The preview is live | **Open preview** · **Copy link** · **Modify** |
| Failed | The build did not finish | Check **Logs**, then **Continue** |

A **Built** card that also shows *Hosting failed* means the last **Start hosting** failed. Check
**Logs** for the cause, then press **Start hosting** again. **Stop hosting** cleans up anything the
failed start may have left behind. When a start fails, the log opens on its own.`,
    },
    {
      kind: "md",
      md: `Next to the status badge the card also says whether a **validation survey** exists.
It reads *No survey* until you create one, then *Survey · N responses* — a survey with zero
responses is a different state from having no survey at all.

That indicator matters most when you build several prototypes to compare. **Each card gets
its own survey** — creating one on a prototype does not create one on the others, so make one
for every prototype you want to validate.`,
    },
    {
      kind: "steps",
      items: [
        "**Start build** — a build session opens and the AI reads the spec and starts working.",
        "It asks questions when it needs to. You answer the same way as in the workspace.",
        "When it is done the session closes itself and a **Build complete** card appears.",
        "**Start hosting** actually runs the app — the badge moves through *Installing dependencies* → *Building* → *Starting the server*. It can take a few minutes.",
        "**Open preview** to check it, **Copy link** to send it to someone.",
        "See something to fix? **Modify** — you do not have to stop hosting first.",
      ],
    },
    { kind: "heading", id: "solution-form", text: "Deciding the deliverable form" },
    {
      kind: "md",
      md: `Not every prototype has to be a new app. Work that ends when a result is read, such as a review or a
lookup, can test the same hypothesis as a **skill** in the AI tool the users already have. So every card, before
its first build, carries a **Decide the deliverable form** box ahead of the build button. **Without a decision it
is built as an app, as before** — the box never blocks the build.

| Form | When | Built as |
|---|---|---|
| **App** | A workflow with no system to hold it | An app with screens and storage (as before) |
| **Personal AI tool** | Work that ends when the result is read | A skill + a read-only mock MCP |
| **AI tool + existing system** | Work whose history stays in an existing system | A shared skill + a mock MCP that writes to that system + recording rules |
| **Pipeline** | Volume too large for people to handle in conversation | An app build that validates the decision logic; the handoff records it as a pipeline candidate |

Along with the form you fill in the **Scope** (task or workflow), the **System holding the flow and records**
(exists, none, not needed), the system of record name (shown as is in the preview's record pane) and the
**Target AI tools**. **Save form** works only once you write **why the PM chose it** in one line. That reason
goes as is into the package's decision ledger (\`decisions.md\`).

Picking **Personal AI tool** shows a **Validate with no tool connection** checkbox (unticked by default). Tick it
only when every input comes from the user in chat or as an attachment and there is no work data to look up or
record — only skills are built, with no mock MCP. If the spec needs data the user cannot hand over, the build AI
tells you so.

Not sure which form fits? Press **Get form candidates**. It reads the spec, the Discovery document, the pain point
analysis and the [work context](/manual#work-context) saved in the workspace, and shows each candidate with its
reason and what it *leaves out*. Candidates are made only when you ask, and **none is preselected** — the PM picks
the form. If the documents change after the candidates were made, a note says so and **Get candidates again**
appears. When the target users have no AI tool (*None*), a warning asks you to check the rollout plan too.

Deciding a skill form (Personal AI tool, AI tool + existing system) changes the build session as well. The AI reads
the spec as skills, mock MCP tools and scenarios instead of screens, and does not ask about a design style. The result
is hosted as a [skill preview](/manual#skill-preview), not an app.

**Once a prototype has build history its form is locked**, so validation evidence from builds of different forms never
mixes. Changing it needs a [reset](/manual#proto-reset); the record name and the reason can still be changed with
**Edit**. A card built without a decision shows one line, *Form: App (not decided)*, with **Record a form**. It was
already built as an app, so there you can only record the app decision and its reason. To build the same spec in
another form and compare, use a [variant](/manual#variants) rather than a reset.`,
    },
    { kind: "heading", id: "modify", text: "Changing a prototype you already built" },
    {
      kind: "md",
      md: `**Modify** does **not** throw away what was built. A build session opens with the AI
waiting, and **you say what to change first** — write it plainly ("move the cart button to the top
right", "make this screen mobile-first") and the AI gets on with it instead of asking you to pick
from a list. Attach **images** such as a logo, or **Markdown** notes, with 📎 in the input box (5MB per file). Real
business data (Excel, CSV and the like) is not accepted: files in the prototype reach its source history,
downloads, exports and the shared preview. If the prototype needs data, ask for generated sample data. The earlier builds' conversation stays on screen above, but the AI is handed **only a
summary** of it, so changing one button's colour does not drag the entire build's context with it.

What each finished build changed against the spec is kept as well, in \`change-history.md\` next to the
spec, and every later session reads it first. Where it disagrees with the spec the history wins, so a
feature you had taken out does not come back. When the Discovery conversation decides to proceed past
validation, it applies that history to the approved spec as \`spec-as-built.md\` — the approved spec
itself stays as it was — and asks you to approve it before carrying on.
To bring the spec up to date before that, press **Update the spec** when a card says the changes are
*not in the spec yet*. The request is drafted into the Discovery chat and goes through the same approval.

When Discovery decides to **iterate** after validation, it rewrites the build instructions
(\`build-instructions.md\`) with that iteration and records it in \`iteration-log.md\`. A session opened
with **Modify** gets both, along with the validation results behind them (\`validation-results.md\`),
and if the instructions changed since the last finished build the AI offers that iteration as the work
to do first. There is no need to paste the iteration log into the chat.

The **values the builder decided** where the spec was silent are kept apart too — input fields,
default deadlines, option lists, eligibility rules. Every finished build has to list them, one per
line (or *none*), and they go into that entry of \`change-history.md\` as a *Builder decisions (not
in the spec)* block. Validation participants see these values on screen as if they were designed,
but nobody chose them on purpose, so \`spec-as-built.md\` carries them as **open questions** rather
than requirements, and the [survey](/manual#survey) checks them as well.

What **you asked for in the build chat** goes the other way: it is quoted at the top of that entry as a
*User requests (verbatim, from the build chat)* block. Discovery can then tell a rule you decided from a
value the builder picked, and where a request departs from an approved decision (a new business rule, a
different design direction) it raises that at the gate.

Data entered during a demo **stays** through improvement builds. When the data model changes the builder
carries the existing rows over, and resets the data only when it truly has to, noting that in the
history. Ask for fresh data if you want it.

You can press it while the prototype is running. The server stays up and the link you sent to
participants keeps working, but what that link shows is the **previous version** — the card says
*Preview shows the previous version* and offers a **Re-host** button there. Re-hosting closes the
participant link for a few minutes, so during a workshop pick your moment.

**To start over from nothing**, the button is **Reset**, not Modify. That is the only one that
discards what was built; the design document stays, so you can build again right away.`,
    },
    { kind: "heading", id: "session", text: "The build session" },
    {
      kind: "md",
      md: `A build is a conversation. The session view shows progress and changed files, and **■** stops
it exactly as in the workspace. You can direct it mid-build — "do the sign-in screen first",
"make this one mobile-first".

The AI splits a large build across several agents. When it does, the progress line above the input
expands into **one row per agent**, each showing the piece of work it owns, the file it is touching
and its own elapsed time, with a count such as *3 agents working*. Several rows moving at once is
normal; a finished agent leaves the rows and stays in the **activity log** under the message.

A session lasts **one build**. When the AI declares it finished, the session closes itself — that
is a normal ending, not a dropped connection. The conversation does not close with it: reopen the
panel (after a refresh, the next day, even after a server replacement) and everything from the
first build on is there, in order. **Reset** clears that conversation too.

A session the AI has not declared finished stays open. While the AI is working in it or waiting for
an answer to its questions, **Start hosting** and [exporting the project](/manual#transfer-project)
are refused, and the reason appears on the card itself. The card's button then reads **Open session**
— open the panel and let the build finish, or press **Done** to close the session, and try again. A
session the AI has stopped working in (say, the browser was closed in the middle of a modification)
does not block anything: Start hosting or export closes it and goes ahead, and the conversation stays,
so the next **Modify** picks it up.

**N% context left** above the message box is the same indicator as in the workspace. A build runs
many tools, so it drops quickly. Opening a finished build with **Modify** starts a fresh
conversation, so the indicator is blank until the first reply brings it back.`,
    },
    { kind: "heading", id: "complete-card", text: "The completion card" },
    {
      kind: "md",
      md: `- **Start hosting** — runs what was built and opens the preview.
- **Continue improving** — opens a fresh session to change things. Only a summary of the previous build is carried over, which keeps it light.
- **Close** — collapses the card. **Open session** brings you back later.

The buttons may be briefly unavailable (*Finishing the build*). They become active a few
seconds later.

Once a build is done and its session is closed, the list shows the next steps — check the preview,
show it to 3–5 target users or open a [validation survey](/manual#survey), then report the results in
Discovery. Its **Back to Discovery** link takes you to the workspace. None of it is required; skipping
validation is still possible.`,
    },
    { kind: "heading", id: "share", text: "Sharing the preview" },
    {
      kind: "md",
      md: `**Copy link** produces a **share link that opens without an account**. Whoever receives it can
try the prototype without signing in — send it straight to the customers or colleagues whose
reactions you want.

The link's address is **not the app's address.** A prototype is code the AI wrote, so it opens only
on a separate preview address — that keeps the code away from the viewer's sign-in and from the app
itself. A link on the app's address still works: it moves on to the same prototype's preview
address. If a customer network only lets people reach allowlisted addresses, give them **both the
app address and the preview address**.

When you are done, **Stop hosting** takes it down. After that the share link stops opening too.`,
    },
    {
      kind: "callout",
      tone: "note",
      md: `Typing a preview path into the address bar yourself **returns 404, and that is correct.**
Access is granted to your browser when you open the share link, so you have to enter through the
copied link.`,
    },
    { kind: "heading", id: "skill-preview", text: "The skill preview" },
    {
      kind: "md",
      md: `A prototype decided as a skill form is hosted as a **skill preview** instead of an app. **Start hosting**,
**Open preview** and **Copy link** work as for an app, and the share link opens without an account too. Hosting again
after editing one of a skill's criteria tables is usually just a server restart, so it is much faster than an app.

The screen has three panes.

- **Chat** — validation participants ask the way they would at work. **Enter** sends and **Shift+Enter** starts a new
  line (an Enter that confirms Korean IME input does not send). Answers are rendered from Markdown (tables, lists,
  code), and the example request buttons the build AI put in can start a conversation.
- **Execution** — for each turn, in order: the skills invoked with the reference files they loaded, each mock tool call
  with its input and output, and the AI's thinking summaries. A line underneath sums it up as *skills … · N tool call(s)
  · N record write(s)*.
- **System of record** — what the mock MCP wrote to the existing system. Its title is the record name given when the
  form was decided.

**Each browser tab has its own conversation.** Participants sharing one laptop, or a tab opened per role, do not mix
their conversations, and a reload continues the same one. The header shows *My session #xxxx*; **New chat** starts a
new conversation after a confirmation. The earlier one only leaves the screen — it stays archived for the demo notes.
**The system of record is shared by every conversation**: starting a new chat leaves what earlier participants wrote in
place. That is by design, so continuity (the next person picking up the record the previous one left) can be seen.

**Files can be attached with 📎.** The preview validates behaviour in the target AI tool, so files are not converted the
way the Discovery chat converts them; they reach the AI the way the Claude apps take them.

| Format | How it is passed | Size |
|---|---|---|
| Images \`.png\` · \`.jpg\` · \`.gif\` · \`.webp\` | As the image | 3.75MB |
| \`.pdf\` | As the original | 4.5MB |
| Text \`.md\` · \`.txt\` · \`.csv\` · \`.tsv\` · \`.json\` · \`.html\` · \`.xml\` · \`.yaml\` · \`.vtt\` · \`.srt\` · \`.log\` | As plain text | 2MB |
| Word \`.docx\` | Body text only, extracted | 10MB |

Excel is refused (Claude takes it only with code execution on) — save it as CSV. PowerPoint and HWP (\`.hwp\` ·
\`.hwpx\`) are formats Claude does not take, so save them as PDF; save old Word files (\`.doc\`) as \`.docx\`. Up to
3 files go with one message, and the first attachment in a tab asks you to **confirm it is sample data only**. Attached
files are not stored; the conversation log keeps only their name, kind and size. Do not upload real data, customer
documents or files with personal information.

The preview runs on the Claude Agent SDK and can use only the skills and the mock tools — no shell, file access or web
search, and the data is generated samples. A note at the bottom says Claude-family tools behave almost the same and
other AI tools are an approximation. One preview answers up to 4 conversations at the same time by default; beyond that
it says *Many conversations are running*, and sending again shortly works.`,
    },
    { kind: "heading", id: "variants", text: "Building it in another form to compare" },
    {
      kind: "md",
      md: `The best evidence for a form is having tried the same spec in another one. Under the original card, press
**Also build it in another form**, pick the form, write *what this form is meant to check* (one line, required) and
press **Create variant**.

- **Up to 3 per spec, the original included**, each in a different form. Forms the spec already has cannot be picked.
- A variant appears as an indented card right under the original, with a *Variant · {original}* badge. It reads the
  original's spec, but its build, build session, preview link, demo notes, survey and reset are **its own**.
- Variants are made from the original prototype only.

As soon as there is a variant, a **Variants by form** table appears under the original card: build sessions, build tokens
(input + output), demo done/stuck/not tried, survey responses, and preview conversations · turns (skill) · record writes,
side by side. **The table states counts only; it never says which is better.** Demo records are the default comparison
(see [Demo notes](/manual#demo-notes)).

Once you have decided, press **Adopt** on that row and confirm with *why adopt it* (one line, required). The table then
reads *Adopted: {variant} — {reason}*, and **only the adopted variant goes into the handoff package and the Discovery
reflection.** You can adopt a different variant later.

While variants are being compared, the usual [reflect box](/manual#feedback) in this prototype's validation area is
replaced by a note. **Nothing reaches Discovery before one is adopted**, and the [handoff package](/manual#handoff-forms)
cannot be generated either. After adopting, **Reflect the comparison in Discovery** in the table attaches the comparison
summary (\`variant-comparison.md\`) and shows **Open the request draft in Discovery**. The draft also says not to base
the validation conclusion on evidence of variants that were not adopted.

**Delete variant** is on every row except the original. The build and the preview link go away; demo records and surveys
stay in the same evidence copy a reset keeps. The original cannot be deleted as a variant — use
[Reset](/manual#proto-reset).`,
    },
    { kind: "heading", id: "limits", text: "How many can build at once" },
    {
      kind: "md",
      md: `A server allows a limited number of builds at the same time. When they are all taken you see
*Another team is building a prototype* or *The concurrent-build limit has been reached*. A slot
frees up when a running build finishes, so pressing the button again shortly works.`,
    },
    { kind: "heading", id: "proto-reset", text: "Resetting" },
    {
      kind: "md",
      md: `**Reset** on a card returns that prototype to **Not built**. The spec stays.

Deleted — the build output and any running server · the build conversation · the validation
survey and its responses · the change history.
Kept — the design document (\`PROTOTYPE-*.md\`), which is why you can build again.

Before deleting, a copy of the survey responses, the change history and the source of the last
build is kept aside, so records the Discovery documents cite do not vanish; the copy goes into the
project export file. If Discovery already wrote \`spec-as-built.md\`, reconcile it again after
the rebuild.
The [deliverable form](/manual#solution-form) decision is kept in that copy and then freed, so after a
reset you can pick the form again. Skill preview conversations are archived beside the demo records and
survive a reset.

Use it when the direction changed enough that starting over is cleaner. For smaller changes,
**Modify** is the right button, not Reset — it keeps what was built.`,
    },
    {
      kind: "callout",
      tone: "warn",
      md: `**A reset removes survey responses from the survey, and they cannot be restored from the
screen.** The copy lives only in the export file, so export the CSV before resetting a prototype
that has collected responses. The confirmation dialog tells you the current response count.`,
    },
    { kind: "heading", id: "download", text: "Downloading" },
    {
      kind: "md",
      md: `**Download** gives you the built prototype's source as an archive. Use it when a build team
wants that code as a starting point, or when you want to run it somewhere else yourself. The file
name starts with the project ID (\`{project ID}-prototype.zip\`, or
\`{project ID}-{use case}-prototype.zip\` for a Path B prototype built per use case), so downloads
from different projects do not collide.`,
    },
  ],
};
