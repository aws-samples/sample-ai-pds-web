import type { ManualSection } from "../types";

export const admin: ManualSection = {
  id: "admin",
  title: "Administrator screens",
  lede: "Managing users, the model list, and the prototype brand, and viewing token usage. Visible only to the administrator role.",
  blocks: [
    {
      kind: "md",
      md: `**User management**, **Model management**, **Brand design** and **Token usage** are in the user menu (the round
icon) at the right of the header. They do not appear for non-administrators, and typing the address
directly sends you back.`,
    },
    { kind: "heading", id: "invite", text: "Inviting a user" },
    {
      kind: "steps",
      items: [
        "Enter the **email** on the user management screen.",
        "Pick a **role** — PM (their own projects and the ones they were added to as a viewer) or Administrator (every project plus user management).",
        "Press **Invite** and a temporary password appears on screen.",
        "**Copy** it and pass it to that person. They change it at first sign-in.",
      ],
    },
    {
      kind: "callout",
      tone: "warn",
      md: `**Once you close that dialog the temporary password cannot be seen again.** Copy it and pass it
on before closing. If you lose it, **Reset password** on that user issues a new one.`,
    },
    { kind: "heading", id: "manage-users", text: "Roles, disabling, deleting" },
    {
      kind: "md",
      md: `| Action | Result |
|---|---|
| Change role | PM ↔ Administrator |
| Reset password | Shows a new temporary password once |
| Disable | Keeps the account but blocks sign-in. **Enable** reverses it |
| Delete | Removes the account. Cannot be undone |

Two things are refused. You cannot do any of this to your own account (*You cannot do this to your
own account*), and you cannot do it to the last remaining administrator (*You cannot do this to the
last administrator*). That is what stops an administrator from locking themselves out, or leaving
nobody able to administer anything. To change who administers, **appoint the new administrator
first**.

Deleting a user does not delete their projects. The projects they owned pass to the initial
administrator \`admin@aipds.local\`, and they are taken off every project they were a viewer on.
From [Project access](/manual#project-access) you can then give a handed-over project to someone
else. For the same reason \`admin@aipds.local\` cannot be deleted or turned into a PM (*The initial
administrator cannot be deleted or demoted*). It can be disabled.`,
    },
    { kind: "heading", id: "manage-models", text: "Model management" },
    {
      kind: "md",
      md: `The list you define here becomes the model choices on the
[project creation screen](/manual#model).

- **Display name** — what people see.
- **Model ID** — a Bedrock inference profile id. It must be one that can be invoked in the
  deployment region. For a model the account has never called, Bedrock creates the model's
  subscription automatically on the first call — for those few minutes the first conversation may
  fail with a permission error; send it again shortly after.
- **Effort** — how deeply the model thinks and how much it writes (low · medium · high · xhigh ·
  max). Higher is slower and costs more. The same model can take very different time per turn
  depending on effort, so it is set together with the model. **CLI default** differs by model
  (medium for Opus 5.5, high for the others). The default list is Opus 5.5 · medium,
  Sonnet 5.5 · high, Opus 5.0 · high and Sonnet 5.0 · high.
- **Show in the picker** — you can register many models but expose **at most five** as choices.
- **Order** — the picker follows **the order of this table**, and the topmost shown model is the
  **default choice** on the project creation screen. **↑ / ↓** in the order column moves a model one
  row and saves at once. If a model was added or removed elsewhere in the meantime, nothing is saved
  and *The model list was changed elsewhere* appears — refresh to see the current list, then move it
  again.

Removing a model or changing its effort does **not** move existing projects: **projects already
created keep running on the model and effort they were created with.** The list only governs
projects created from now on.`,
    },
    { kind: "heading", id: "brand-design", text: "Brand design" },
    {
      kind: "md",
      md: `Prototypes are built with the shadcn/ui defaults. Upload one \`DESIGN.md\` here and **every
prototype built afterwards carries your brand** — use it where the demo only convinces people in the
company's own colours and typeface.

There is **one** profile for the whole deployment (you cannot set a different one per project).

Each prototype's **design-context answer still comes first.** Only prototypes whose answer was
"Match my organization's brand" get the brand; a default, existing-product or minimal look keeps it out.
When the answer cannot be read (free-text Other, or a path without that question file) the brand applies as before.
A prototype that already carries the brand (for example, applied during the build at the PM's request) keeps it on
re-hosting, refreshed from the latest profile, even if the answer was a default look. To take the brand off every
prototype, delete the profile here.`,
    },
    {
      kind: "md",
      md: `There are two ways in. **A design document you already have works as-is** — if it states colours
and fonts in prose or tables, AI-PDS Web reads them, shows you the tokens it found, and lets you check
and correct them before saving. Starting from scratch is faster with the template.`,
    },
    {
      kind: "steps",
      items: [
        "**Using a document you already have**: pick the file and click **Next**. The tokens found in it appear in a table with colour swatches.",
        "Check the values. **Where the document does not answer, you decide** — if it uses one colour for brand headings and another for buttons, which one becomes `primary` is yours to set.",
        "**Starting from the template**: click **Download template** for an empty `DESIGN.md`, then in the `tokens` block **delete the leading `#`** on the lines you want and replace the values. A line that keeps its `#` stays a comment and is ignored. A document that has a `tokens` block is used as it is (nothing is extracted).",
        "Write guidance on tone, spacing and what to avoid (optional).",
        "Click **Upload**. If the format is wrong it tells you **which line** to fix, so correct it and upload again.",
      ],
    },
    {
      kind: "md",
      md: `Saving with no tokens at all **leaves a warning on the screen.** In that state only the prose
reaches the build agent and the colours stay at the shadcn defaults — sometimes it lands, sometimes it
does not, so tokens are what make the colours certain.`,
    },
    {
      kind: "md",
      md: `| What goes in | Example |
|---|---|
| Colours (11 of them) | \`primary: #5b2ea6\` — \`#rgb\` or \`#rrggbb\` |
| Corner radius | \`radius: 0.75rem\` — \`rem\` or \`px\` |
| Typeface | \`font_sans: Pretendard\` — a font family name |

Leave a line out and that one keeps the shadcn default. A typeface is **named, not shipped** — we do
not bundle a webfont, so a viewer whose browser lacks that font sees the fallback. Say so in the
prose if it genuinely has to be loaded.`,
    },
    {
      kind: "callout",
      tone: "warn",
      md: `**When it takes effect differs per prototype.** Prototypes built **after** you upload the
profile carry the brand immediately. Prototypes that already carry a brand pick up the new values
**the next time they are hosted**. But **prototypes built before you first uploaded a profile do not
change on a re-host** — the brand files were never put into them. For those, one
[**Continue improving**](/manual#complete-card) session applies it.`,
    },
    {
      kind: "md",
      md: `**Replacing** keeps no copy of the previous file. Download the current one first
(**Download original**) if you want to be able to go back.

**Removing** it means prototypes built afterwards use the shadcn defaults again, and prototypes that
already exist fall back to the default look the next time they are hosted.

Every project reads this one file, English-language projects included — so **do not put instructions
about on-screen text language in it** (the project's language setting decides that).`,
    },
    { kind: "heading", id: "mcp-servers", text: "External documents (MCP)" },
    {
      kind: "md",
      md: `Register an MCP server for a system such as Jira or Confluence on the **External documents** page,
and users can pick documents in the Discovery workspace and import them as snapshots
([Importing external documents](/manual#import-external)). The AI agent never reaches the MCP server — the backend
fetches only the documents a user picked and stores them as attached files.

- **Add server**: picking a kind (Atlassian for now) fills in the URL and tools. Only **read tools** used by import
  can be turned on, and the permissions (scopes) users are asked for follow from the tools you pick. Write tools
  cannot be picked, and the backend never calls them. The Jira comments tool (\`listJiraIssueComments\`) is
  **optional** — turned off, issues are imported without their comments.
- **Jira custom fields**: add up to 10 fields your teams use, such as acceptance criteria or story points, by id
  (like \`customfield_10010\`) and label. Field ids differ per site; find them under Jira settings → Issues →
  Custom fields.
- **Turn on / off**: a new server is saved turned off. A server that is off is hidden from users and refuses
  imports, but users' connections are kept, so turning it back on needs no new consent.
- **Edit**: name and tools change at once. **Changing the URL ends every user's connection** — users consented to
  the previous server, so their tokens are deleted rather than sent to the new address, and they connect again. If
  you add tools, they need new permissions, so ask users to connect again.
- **Delete**: removes every user's connection (token). Documents already imported stay in their projects.

Each user connects with **their own account**, so the source system's permissions apply as they are. Tokens are
stored encrypted with a KMS key, and disabling or deleting a user deletes that user's tokens. If the customer's
Atlassian administrator restricts domains for AI tools, add this app's address to the Rovo MCP server's allowed
domains, or connections are blocked.`,
    },
    { kind: "heading", id: "token-usage", text: "Token usage" },
    {
      kind: "md",
      md: `Shows the tokens each project sent to the model and the **estimated cost**. The most expensive
project comes first; click a row to break it down **by feature**. A project runs on the one model it
was created with, so there is no per-model split. The same cost also appears on each project's
**dashboard**, for administrators only.

- **Cache hit** is the share of the input sent that was read from cache. Cache reads cost far less than
  plain input, so the higher this is, the cheaper the same conversation runs. A low value most likely
  means turns are more than 5 minutes apart and the cache keeps expiring.
- Conversations validation participants have in a [skill preview](/manual#skill-preview) count as **Prototype
  builds** too. Preview conversations are collected when hosting starts or stops, on a reset, and when demo notes load
  the preview conversations, so they may not show up right away.
- Counting starts **when this feature is deployed**. Deleting a project deletes its usage too, and
  export/import does not carry it — only what was spent on this instance is counted.`,
    },
    {
      kind: "callout",
      tone: "warn",
      md: `**The cost is an estimate.** It uses Bedrock on-demand list prices (Seoul region, \`global.\`
inference profiles), so it can differ from the actual bill after discounts, credits and tax. Models
missing from the price table are counted in tokens but left out of the cost, and the screen names them.

Prices are fetched again from the AWS Price List on every \`sudo aipds-update\` run and apply without a
restart; the date they are from is shown at the top of the screen. If it says **built-in table**, no
refresh has succeeded yet — after this feature arrives, one \`cdk deploy\` gives the instance permission
to read prices.`,
    },
  ],
};
