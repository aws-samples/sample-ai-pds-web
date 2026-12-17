import type { ManualSection } from "../types";

export const workspace: ManualSection = {
  id: "workspace",
  title: "Working in the workspace",
  lede: "This is where the work happens. You talk to the AI, and that conversation produces the documents.",
  blocks: [
    {
      kind: "mockup",
      id: "workspace",
      caption: "The workspace — phase progress · the conversation · answering questions, with the generated document in a drawer at the right edge",
    },
    {
      kind: "md",
      md: `- **Left column · phases** — the six AI-PDS phases (Envision · Use Case Intake · Prioritize · Prototype · Product Strategy · Go-to-Market) and where you are. A phase the path you took does not pass through reads *Not on this path* and is left out of the count. When a validation survey is open in the Prototypes tab, the Prototype phase shows *validation survey(s) open · N responses* with a link to the tab, so a survey still collecting responses is not forgotten and reported as "validated without a survey".
- **Middle column · the conversation** — what you and the AI say to each other. This is where you direct the work and where decisions are made.
- **Right column · answering questions** — where you answer the question sheets the AI raises. When there is no question, the prototype preview or the list of recent artifacts takes its place.
- **The generated document** — not a column. It opens in a drawer that slides over the right side when you press the **Generated documents** tab at the right edge of the screen ([below](/manual#doc-drawer)).

On a narrow window (a small laptop, or a screen split in half) the phase and question columns are
hidden and only the conversation is left. Questions then arrive as a badge above the chat, and the
document drawer covers the full width when it opens.`,
    },
    { kind: "heading", id: "doc-drawer", text: "The generated document" },
    {
      kind: "md",
      md: `The document just written is rendered in a drawer that covers the right side of the screen. It
starts closed, so the question sheet keeps its width. Three things open it:

- The **Generated documents** tab at the right edge, which also shows how many documents there are
- **Open document** in the *The document was updated (vN)* notice in the conversation
- **View {document}** above the question sheet — for rounds where you read the document before answering, such as an approval gate

When a new document is written while the drawer is closed, the tab fills in and reads **New
document**. It does not open by itself, because it would cover the sheet you were answering. Close
it with the same tab, ✕, Esc, or a click outside.

Inside, the dropdown at the top selects a different document and ↻ reloads it. The list is ordered
**most recently changed first** and the top entry is the one open — after a refresh you still land
on the newest document. **Go to the full document review →** at the bottom takes you to
[Document Review](/manual#review).

After you answer a round of questions, the AI revises the documents. Open one again and **what changed
since you answered** is marked — green for added, yellow for edited (**Earlier text** unfolds the
original), red strike-through for removed, and in a table the changed rows are shaded. **Changed** at
the top lists the sections that hold a change; press one to jump there. The comparison is against the latest
submission that changed this document; after several rounds, **Compared with** picks an earlier one. Turn **Show changes**
off to read the document clean. [Document Review](/manual#review) shows the same.

While the AI is writing a document, the progress line above the input box shows **which file and
how many characters so far** (*Writing the document*, with *business-context.md · 1,234 chars* on the
line below). A long document takes one to two minutes and appears in the drawer once it is written.`,
    },
    { kind: "heading", id: "start", text: "Starting the conversation" },
    {
      kind: "md",
      md: `The first time you open it, two paths are offered.

- **Path A — start from pain points**: collect and analyze customer problems, write the PR/FAQ, derive the solution.
- **Path B — start from use cases**: if you already have use cases written up, start by prioritizing them.

Instead of picking either, **you can just start typing.** Paste in what you have and say "start
from this" — the AI works out which path that is.`,
    },
    { kind: "heading", id: "chat", text: "Chat does everything" },
    {
      kind: "md",
      md: `Almost anything a button does, a sentence does too. Common ones:

| What you want | What to say |
|---|---|
| Approve | "Approved", "go ahead with this" |
| Ask for a revision | "Rewrite the customer quote from a team lead's perspective" |
| Go back | "I want to go back to the previous stage" |
| Skip | "Let's skip this stage" |
| Check the reasoning | "Tell me where this conclusion came from" |

Going back and changing the scope can also start from buttons in the left column: **Reopen** on a
finished phase, **Redo** on the current one, and **Request a scope change** below the list. Pressing
one changes nothing by itself — it **only fills the chat input with a request**. Fill in the empty
*Reason* line (*What changes* for a scope change) and send it; the AI follows the AI-PLC change
procedure, tells you which phases have to be redone and which documents are affected, and goes ahead
only after you confirm. The buttons are disabled while the AI is working and hidden for read-only
members.

While the AI works, the progress line **just above the message box** tells you what it is doing
right now — *Thinking*, *Reading source material*, *Writing the document* — with the elapsed time,
and on the line below, what it is working on (the file it reads or writes, the command it runs). It
always shows only the **most recent** thing and never pushes the conversation around. While the
number keeps climbing, nothing is stuck.

When the turn ends, the order it went through is collected into an **activity log** that attaches
below the answer, collapsed. Expand it to see where the model thought, which tools ran and on what
(the file name when it read a file, the command when it ran one), and which files changed. It is
where you can retrace "why did this conclusion appear" without asking in chat.

**N% context left**, above the message box on the right, is how much room the AI has left to hold
the conversation. At 0% the AI summarises the earlier conversation to make room and carries on —
from then on it remembers earlier details only as far as the summary kept them. It turns amber
below 25% and red below 10%; hover to see the token counts.`,
    },
    { kind: "heading", id: "answer-panel", text: "The question panel (right column)" },
    {
      kind: "md",
      md: `The right column shows one of three things, in this order of priority.

| When | The right column shows |
|---|---|
| The AI has raised a question sheet | **The answer sheet** — pick the options, then **Submit answers → AI review** |
| The Prototype phase is in progress | **The prototype preview** — the built screen, right there |
| Anything else | **Recent artifacts** — the files changed in this conversation |

Questions come before everything else. When *Questions presented* appears in the conversation this
column turns into the answer sheet, and Discovery waits there until an answer arrives. More
questions may follow the ones you just submitted, so the column does not slide over to the preview
on its own while the AI is still thinking.

How to fill the sheet in — the option badges, what *★ AI recommended* means, the note field,
changing an answer you already submitted — is covered in
[Answering questions](/manual#questions). You can also skip the sheet and say "question 1 is B" in
the conversation.

When the window is too narrow for this column, a **Questions awaiting answers →** badge appears
above the chat. It opens the same sheet from the bottom; Escape or a click outside closes it.`,
    },
    { kind: "heading", id: "interrupt", text: "Stopping a turn" },
    {
      kind: "md",
      md: `While the AI is writing, the **■** button in the input area stops that turn. Whatever it
already wrote stays, and the conversation is marked *Interrupted*. If you can see it heading the
wrong way, stopping and re-directing is faster than waiting for it to finish.`,
    },
    { kind: "heading", id: "attach", text: "Attaching files" },
    {
      kind: "md",
      md: `The clip button (📎) in the input area opens the attach dialog. It lists the supported types and how the AI
receives each, and takes several files at once; a file that fails shows why, right there. If you already know
the types, drop files straight onto the conversation instead.

- Documents, sheets and slides: \`.md\` · \`.txt\` · \`.csv\` · \`.xlsx\` · \`.docx\` · \`.pptx\` · \`.hwpx\` · \`.pdf\`
- Web pages and HTML documents: \`.html\` · \`.htm\` (a page saved with the browser's "Save as", or a report written as HTML)
- Meeting transcripts: \`.vtt\` · \`.srt\` (captions downloaded from Teams, Zoom or Chime)
- Images: \`.png\` · \`.jpg\` · \`.gif\` · \`.webp\` — screenshots, whiteboard photos, sketches
- Size: up to 10MB per file

The AI reads what you attach and may quote it in the Discovery documents, and it travels with the project
export and the developer handoff package. For confidential originals or material with personal names or
contact details, keep only the parts needed or mask them before attaching.

Documents are **converted to text** before they reach the conversation. Formatting and
pictures inside a document are dropped, and anything past 50,000 characters is cut — a notice
above the input says so when that happens. Images reach the AI as pictures. A PDF is both — the
AI reads the converted text, and looks at the original when it needs a chart or a scanned page. HTML works
the same way — the original keeps the layout, styling and diagrams the text leaves out.

Data files (\`.xlsx\` · \`.csv\`) **keep every row**, however many there are. The AI first reads a
**profile** — for each sheet, its size, each column's kind, blanks, range and most common values,
and the first few rows — and looks up specific values in the full data only when it needs them.
It does not read the whole file, so a large table does not weigh down the conversation. CSVs saved
by Korean Excel, merged cells, and display formats such as \`15%\` or \`00123\` are read as shown.
Formulas are read as the value Excel saved — a file never opened and saved in Excel has no saved
value, so the formula itself is kept.

Legacy formats (\`.doc\` · \`.ppt\` · \`.xls\` · \`.hwp\`) are not accepted. Save them in the newer format first.

Attach a file you already uploaded — same name and same content — and it is not stored again: **the
earlier copy is used.** A notice above the input says so and only one chip stays, so the AI does not
read the same document twice. Same name with changed content is stored as a new version; the earlier
file is not overwritten.

Interview notes, requirement lists and market research go here, and the AI writes from them. If they live in Jira
or Confluence, pick them with [importing external documents](/manual#import-external) instead of downloading them.

While answering a question form, use **Attach files** in its submit bar. Files attached there go
with the answers, so answering "I will attach the data" needs no separate chat message.`,
    },
    { kind: "heading", id: "import-external", text: "Importing external documents (Jira, Confluence)" },
    {
      kind: "md",
      md: `When your administrator has turned on an external document server, the attach dialog shows
**Import from Jira** and **Import from Confluence** (only the ones the server offers). You pick Jira issues and
Confluence pages directly instead of downloading and uploading files.

1. The first time, press **Connect**, sign in with **your own account** and allow read access. When you come back,
   the import dialog opens again.
2. Search. An empty search lists recent documents; a page URL or an issue key (\`ABC-123\`) finds just that
   document.
3. Tick the documents you need (up to 10 at a time) and press **Import**; they are attached as chips.

An imported document is **a copy of its content as it is now (a snapshot)**. It starts with its source, URL and
version (for Jira, the last update time), so the AI can cite it. Later changes at the source are not followed —
import it again when you need them. Importing an unchanged document again reuses the earlier copy.

A Jira issue carries its summary, description, status, priority and labels, plus its **comments** (date and text)
when your administrator turned them on, and the **custom fields** your administrator picked (acceptance criteria,
story points and so on). People's names — assignee, reporter, comment authors — are left out. When you pick an
epic, **include its child issues** puts the child issues (up to 50) with their status, description and fields
inside the epic's document.

You connect with your own account, so you can import **only what that account can read**. Imported documents go
into the project export and the handoff package just like attached files — pick only what you need from
confidential spaces. **Disconnect** in the import dialog ends the connection at any time. The shared viewer
account cannot connect.

When the import dialog suggests **Connect again**, just press it. A connection ends in a few known ways: the source
system withdrew it after a long time unused, your administrator changed the server's address (the token is
deleted, never sent to the new address), or a permission was not allowed when you first connected. In the last
case, allow every permission on the consent screen.`,
    },
    { kind: "heading", id: "work-context", text: "Work context (optional)" },
    {
      kind: "md",
      md: `**Work context**, just above the input box on the right, opens a dialog for two facts. The Discovery
interview does not ask them, but deciding a prototype's [deliverable form](/manual#solution-form) (app, AI tool, or AI
tool on an existing system) needs them. You can leave it blank.

- **Where do this work's history and state live today?** — a system name (document wiki, issue tracker, approvals,
  CRM…) or "personal sheets, mail, nowhere"
- **AI tools the target users can use at work** — Claude · ChatGPT · Kiro · AWS Quick · None · Unknown, plus a note

**Save** alone does not reach the Discovery AI. What you save is read when you press **Get form candidates** on the
Prototypes tab. To have the Discovery conversation use it as well, press **Put into Discovery as material** — a
\`work-context.md\` written in the project's document language is added as an attachment chip, and the AI reads it with
your next message. Like any other attachment, it also goes into the project export.`,
    },
    { kind: "heading", id: "audit", text: "What gets recorded" },
    {
      kind: "md",
      md: `What you type, and the answers you pick in a question form, are kept **verbatim** in \`audit.md\`
with the real time. AI-PDS records them itself rather than having the AI copy them, so nothing is
summarized or tidied up; the AI then appends its own reasoning and decisions. Decisions such as approvals and revision requests are recorded as they happen. Values
that look like API keys or passwords are never recorded.

You can read this record in the Document Review tab — it is what you go back to when someone
asks why a decision was made.`,
    },
    {
      kind: "callout",
      tone: "note",
      md: `You may see *"This document has not been saved yet"* in the document drawer. Documents are saved
**when the turn ends**, so that is expected. If the message is still there after the turn
finishes, reload it with ↻.`,
    },
  ],
};
