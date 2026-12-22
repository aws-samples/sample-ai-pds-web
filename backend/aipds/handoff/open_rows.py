# backend/aipds/handoff/open_rows.py — vision.md's question table, collected and checked by code.
#
# **Why it exists.** When the model wrote the table itself it searched the whole material for "what nobody decided yet". That search
# has no edge, so it kept finding more — observed (ws-o): three generations from the same originals gave 21, 16 and 13 rows, 7 of
# the first 18 PM questions had been decided in Discovery, and carry-over kept them alive version after version. Sampling cannot
# be pinned (Opus 4.7 and later reject temperature), so the determinism has to come from the structure.
#
# **Collect, then classify.** Code collects candidates from the places that say on their own that something is open: the spec of
# record's open-questions section, the handoff tab's "unknown" and "being checked" answers, topics with no material, a spec that
# lags its change history, and the previous version's quote-backed rows whose quote is still there. The model classifies each one
# (what it blocks, how its answer comes, what to build meanwhile, what a different answer would cost) or closes it with a reason
# code checks. It may add a row only by quoting, verbatim,
# the passage that raises it; code checks that the quote is in that file. Code then renders the table — a candidate the model skips
# becomes a conservative row instead of vanishing, and no row appears without grounds.
#
# **What it blocks, not when.** vision.md specifies one build — the first, or a technical check before it — and the rest of the
# release goes to increments (package `INCREMENTS`). A question is asked before the build it blocks, so "before build" is relative to
# that build: observed (three workshop cases written in this shape), what a run had to ask before its first build fell from seven
# to one, and what was left was mostly facts to obtain (an external check, data to receive) — prerequisites the PM gets before
# AI-DLC starts, not questions AI-DLC can ask. So the row says how its answer comes as well, and the old who/when cells are
# derived from the two for the screens and checks that read them.
#
# **Carry-over by key, not by the model.** Each row has a stable key. The next version reuses a row's wording by key, so the handoff
# tab's answers (keyed by sentence) stay attached, and re-offers a quote-backed row only while its quote is still in the material.
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Literal, cast

from pydantic import BaseModel

from aipds.handoff import supplement as supplement_mod
from aipds.handoff.readiness import Readiness

#: Where the record lives in the package prefix. Web-only, like the options — the harness reads the table in vision.md.
RECORD = "open-questions.json"

Kind = Literal["spec", "reconcile", "topic", "handoff", "quote"]
#: Why a candidate may leave the table. decided: the material or the ledger already settles it (cited) · answered: the PM
#: answered it on the handoff tab · duplicate: another candidate asks the same (named) · out_of_scope: it is only about a
#: feature outside the first release · not_product: a spec's open item about how the spec or its build record was written ·
#: team: a value the prototype's builder chose that the development team sets without asking (a display or format value) ·
#: source_changed: a quote-backed row whose quote is no longer in the material (set by code, never by the model).
#:
#: **Why "team" exists.** A spec of record lists the builder's own values under its open questions, and Discovery often
#: records that they are not requirements. Observed (an AI-DLC workshop on a real package): with only "a question" or
#: "decided" to choose from, the model closed most of them as decided and listed them under Do Not Use — so AI-DLC's
#: Functional Design asked for title lengths, memo limits and list sizes again, Unit after Unit, and the answers were the
#: recommendations 80-100% of the time. Those values are the team's to set; the ones that decide an amount, a judgment or a key
#: metric stay questions (vision rule 12). Code renders what this reason closes as its own section of vision.md.
Reason = Literal["decided", "answered", "duplicate", "out_of_scope", "not_product", "team", "source_changed"]
_MODEL_REASONS = frozenset({"decided", "answered", "duplicate", "out_of_scope", "not_product", "team"})
#: Which reasons each kind may be closed with. What the PM declared open on the handoff tab and a spec that lags its history are
#: facts, not judgments — only the PM or Discovery closes them.
_CLOSABLE: dict[str, frozenset[str]] = {
    # Only a spec's open item can be a builder's value; what the PM declared open stays the PM's.
    "spec": frozenset({"decided", "answered", "duplicate", "out_of_scope", "not_product", "team"}),
    "topic": frozenset({"decided", "answered"}),
    "quote": frozenset({"decided", "answered", "duplicate", "out_of_scope"}),
    "reconcile": frozenset(),
    "handoff": frozenset(),
}
#: A quote shorter than this proves nothing — a word or two is in every document.
_MIN_QUOTE_CHARS = 12
_MAX_QUESTION_CHARS = supplement_mod.MAX_QUESTION_CHARS


class Candidate(BaseModel):
    key: str
    kind: Kind
    #: What the source says — shown to the model, and the wording of last resort.
    text: str
    #: Source cell, in the citation form of vision rule 6 without brackets.
    source: str
    #: Fixed wording: a handoff answer's question, or the previous version's wording of this key.
    question: str = ""
    #: Who a question is being checked with (a handoff answer), kept as is.
    checking: str = ""
    #: Quote-backed rows: the evidence and the file (citation form) it is in.
    quote: str = ""
    file: str = ""


class Row(BaseModel):
    id: str
    key: str
    question: str
    #: Derived from `how` and `blocks` (`derive`) — what the handoff tab and the carry-over read.
    who: str
    when: str
    #: What to build meanwhile — a default kept as a setting — or "—" for none.
    until: str
    source: str
    quote: str = ""
    file: str = ""
    #: What the question blocks: this build, the decision to start the next, an increment ("<label>: <name>"), the release,
    #: the next release, or nothing. Empty in a record from before this column.
    blocks: str = ""
    #: How the answer comes: a PM decision, an external check, a development finding, a measurement, data to receive, or an
    #: organizational decision — or a combination ("측정 → PM 결정").
    how: str = ""
    #: What an answer other than the default would cost: redesign, a smaller feature, little, or not applicable.
    impact: str = ""
    #: Who it is being checked with, from the handoff tab.
    checking: str = ""


class Increment(BaseModel):
    """One later build in the plan the vision reply gives. Its name is what the question table's increment cells and
    increments.md's headings use."""
    name: str
    holds: str = ""


class Closed(BaseModel):
    key: str
    #: The candidate's wording (or text) — what left the table.
    question: str
    reason: Reason
    by: str = ""
    #: Where the material raises it (the candidate's source). What the team-set values section cites. Empty in a record
    #: from before it.
    source: str = ""


class Record(BaseModel):
    rows: list[Row] = []
    closed: list[Closed] = []
    #: The increments after this build, in the order the model proposed (`plan` in the reply).
    plan: list[Increment] = []
    #: Additions the model offered without a quote the material holds. Kept for the log; never shown as rows.
    rejected: list[str] = []


def cite(path: str) -> str:
    """Path used in citations — the relative path under `discovery/` that the originals use with each other."""
    return path.removeprefix("aiplc-docs/discovery/")


def grounded(source: str, known: set[str]) -> bool:
    """Whether the first path in a source is a file the reader has. Reads `path Q3`, `path · section` and `path, …`."""
    path = re.split(r"[\s,;·]", source.strip("`* "), maxsplit=1)[0].strip("`")
    for prefix in ("aiplc-docs/discovery/", "discovery/"):
        path = path.removeprefix(prefix)
    return path in known


def _norm(text: str) -> str:
    return " ".join(text.replace("**", "").replace("`", "").split())


def _hash(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:12]


# ---- Candidates ----

#: The open-questions section a spec writes for itself. The reconciliation pass (discovery-config/CLAUDE.md) says "list it under open
#: questions" and ko projects translate the heading, so both languages' usual words are read. A heading not on this list leaves its
#: items to quote-backed additions.
_SPEC_OPEN = re.compile(
    # "미결 질문" is the heading spec-as-built.md writes its builder decisions under; without it they never became candidates
    # and Values the Team Sets came out empty (second AI-DLC review, 3.2).
    r"^(#{2,4})\s+(?:\d+[.)]\s*)?(미해결 질문|미결 질문|열린 질문|미결 사항|미해결 사항|"
    r"open questions|unresolved questions|open issues)\s*$", re.IGNORECASE)
_HEADING = re.compile(r"^(#{1,6})\s")
#: A list item: "1." or "1)", a sub-number such as spec-as-built's "21-1.", or a bullet.
_ITEM = re.compile(r"^(?:\d+(?:-\d+)*[.)]|[-*+])\s+(.+)$")
#: The number a spec gives its own item ("B17. ", "C1) "). Question numbers (Q3) are citations and stay.
_ITEM_NUMBER = re.compile(r"^(?!Q\d)[A-Z]{1,2}\d{1,2}[.)]\s+(?=\S)")


def unnumbered(text: str) -> str:
    """An item's text without the spec's own number, for what code writes into vision.md. Observed (a workshop run): a spec
    numbered its builder decisions B1 to B56, code copied them into Values the Team Sets after the flagged lines had been
    rewritten, and every regeneration was flagged for the same 23 numbers. The model still sees the number (`Candidate.text`):
    other files refer to the item by it."""
    return _ITEM_NUMBER.sub("", text)


def spec_items(text: str) -> list[tuple[str, str]]:
    """(heading, item) for each top-level list item under a spec's open-questions section."""
    out: list[tuple[str, str]] = []
    level, heading, current = 0, "", ""
    gap = False  # a blank line since the item's last line
    for line in text.splitlines():
        after_gap, gap = gap, not line.strip()
        head = _HEADING.match(line)
        if level and head and len(head.group(1)) <= level:
            break
        if not level:
            if found := _SPEC_OPEN.match(line.strip()):
                level, heading = len(found.group(1)), found.group(2)
            continue
        if head:
            # A subsection (spec-as-built's "### 빌더 결정") ends the item before it; it is not part of its text.
            if current:
                out.append((heading, current))
            current = ""
            continue
        item = _ITEM.match(line)
        if item and not line.startswith((" ", "\t")):
            if current:
                out.append((heading, current))
            current = item.group(1).strip()
        elif current and after_gap and line.strip() and not line.startswith((" ", "\t")):
            # An unindented paragraph after a blank line is not the item's: spec-as-built introduces each build's decisions
            # with one ("`… gen 2`:"), and it ended up at the end of the item before it.
            out.append((heading, current))
            current = ""
        elif current and line.strip():
            current += " " + line.strip()
    if current:
        out.append((heading, current))
    return out


def collect(readiness: Readiness, record: supplement_mod.Supplement, material: Mapping[str, str],
            previous: Record | None, lab: Mapping[str, str], topics: Mapping[str, str],
            ledger_handoff: str) -> tuple[list[Candidate], list[Closed]]:
    """Candidates in a fixed order, and what code closes on its own (answered on the handoff tab, quote gone from the material).

    `material` is vision's material (workspace path → text). `topics` words each supplementary topic in the project language.
    `ledger_handoff` is the ledger's handoff section title — the source of what the PM declared on the handoff tab.
    """
    candidates: list[Candidate] = []
    for p in readiness.prototypes:
        spec = cite(p.spec)
        for heading, item in spec_items(material.get(p.spec, "")):
            candidates.append(Candidate(key="spec:" + _hash(spec, _norm(item)), kind="spec",
                                        text=_norm(item), source=f"{spec} · {heading}"))
        if p.reconcile not in ("not_needed", "current") and p.history:
            candidates.append(Candidate(
                key="reconcile:" + spec, kind="reconcile", source=cite(p.history),
                text=("The spec of record does not reflect every change made after approval. The PM brings it up "
                      "to date with the change history in Discovery before the build.")))
    open_sections = {s.key for s in readiness.sections if s.status in ("partial", "missing")}
    for qid, section in supplement_mod.QUESTIONS:
        answer = record.answers.get(qid)
        if (section in open_sections or qid in supplement_mod.ALWAYS_ASKED) and (answer is None or answer.unknown):
            candidates.append(Candidate(key="topic:" + qid, kind="topic", text=topics.get(qid, qid),
                                        source=ledger_handoff if answer else lab["missing"]))
    # A feature inside an existing service: what it must not change is a fact only the business knows, so it is always a
    # candidate — closed as decided where the material states it, a question where it does not.
    if supplement_mod.is_existing(record):
        qid = "context.must_not_change"
        candidates.append(Candidate(key="topic:" + qid, kind="topic", text=topics.get(qid, qid), source=lab["missing"]))
    declared: list[Candidate] = []
    for key, a in record.open_answers.items():
        if a.unknown or (a.pending_with and not a.text):
            declared.append(Candidate(
                key="handoff:" + key, kind="handoff", text=a.question, question=a.question,
                source=ledger_handoff,
                checking="" if a.unknown else f"{lab['checking']}: {a.pending_with}"))
    closed: list[Closed] = []
    known = {cite(p): _norm(t) for p, t in material.items()}
    for row in (previous.rows if previous else []):
        if not row.quote:
            continue
        if _norm(row.quote) in known.get(row.file, ""):
            candidates.append(Candidate(key=row.key, kind="quote", text=row.quote, source=row.source,
                                        question=row.question, quote=row.quote, file=row.file))
        else:
            closed.append(Closed(key=row.key, question=row.question, reason="source_changed"))
    # The previous version's wording for the same key keeps the handoff tab's answers attached to their question.
    wording = {row.key: row.question for row in (previous.rows if previous else [])}
    for c in candidates:
        if not c.question and c.key in wording:
            c.question = wording[c.key]
    # A question the PM marked unknown or being checked is the same row as the candidate it came from: merge, keeping who checks.
    by_question = {supplement_mod.open_key(c.question): c for c in candidates if c.question}
    for d in declared:
        same = by_question.get(supplement_mod.open_key(d.question))
        if same is not None:
            same.checking = d.checking or same.checking
        else:
            candidates.append(d)
    # Answered on the handoff tab: closed here, not by the model. The answer goes into the body through the PM's answers.
    answered = {k for k, a in record.open_answers.items() if a.text and not a.unknown}
    kept: list[Candidate] = []
    for c in candidates:
        if c.question and supplement_mod.open_key(c.question) in answered:
            closed.append(Closed(key=c.key, question=c.question, reason="answered"))
        else:
            kept.append(c)
    return kept, closed


def prompt_block(candidates: Sequence[Candidate]) -> str:
    """The candidates as the vision prompt lists them, numbered C1…"""
    lines = []
    for i, c in enumerate(candidates, start=1):
        parts = [f"C{i} ({c.kind})", f"source: {c.source}", f"says: {c.text}"]
        if c.question:
            parts.append(f"wording (keep it): {c.question}")
        if c.checking:
            parts.append(f"being checked (keep it): {c.checking}")
        lines.append(" | ".join(parts))
    return "\n".join(lines) if lines else "(none)"


# ---- The model's reply ----

_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def split_reply(text: str) -> tuple[dict, str]:
    """Model response → (open-questions JSON, the document text). An unreadable or missing JSON is `{}` — every candidate then
    becomes a conservative row, so a bad reply costs judgment, not candidates."""
    title = re.search(r"^# ", text, re.MULTILINE)
    head = text[:title.start()] if title else text
    body = text[title.start():] if title else ""
    match = _FENCE.search(head)
    if not match:
        return {}, body or text
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {}, body
    return (data if isinstance(data, dict) else {}), body


def resolve(reply: Mapping, candidates: Sequence[Candidate], closed: Sequence[Closed],
            material: Mapping[str, str], ledger: str, lab: Mapping,
            release_only: Mapping[str, str] | None = None) -> Record:
    """Checks the model's classification and builds the table's rows. Nothing the model says is taken without its grounds:
    a candidate it does not place stays as a conservative row, a closing reason that does not hold reopens it, and an addition whose
    quote is not in the named file is dropped."""
    texts = {cite(p): _norm(t) for p, t in material.items()}
    known = set(texts)
    plan = parse_plan(reply)
    by_cid = {f"C{i}": c for i, c in enumerate(candidates, start=1)}
    rows: list[Row] = []
    out_closed = list(closed)
    rejected: list[str] = []
    placed: set[str] = set()
    seen_keys: set[str] = set()
    taken_ids: set[str] = set()

    def add(row: Row) -> None:
        rows.append(row)
        seen_keys.add(row.key)
        taken_ids.add(row.id)

    for q in _items(reply, "questions"):
        cid = str(q.get("from") or "").strip()
        question = _one_line(q.get("question"))[:_MAX_QUESTION_CHARS]
        cells = classify(q, lab, plan)
        rid = str(q.get("id") or "").strip()
        if cid:
            c = by_cid.get(cid)
            if c is None or cid in placed:
                continue
            placed.add(cid)
            source = _one_line(q.get("source"))
            add(Row(id=rid, key=c.key, question=c.question or question or unnumbered(c.text)[:_MAX_QUESTION_CHARS],
                    **cells, checking=c.checking,
                    source=source if source and grounded(source, known) else c.source,
                    quote=c.quote, file=c.file))
            continue
        raw = q.get("quote")
        evidence: dict = raw if isinstance(raw, dict) else {}
        file = cite(str(evidence.get("file") or "").removeprefix("discovery/").strip())
        quote = _one_line(evidence.get("text"))
        key = "quote:" + _hash(file, _norm(quote))
        if (not question or len(_norm(quote)) < _MIN_QUOTE_CHARS or file not in texts
                or _norm(quote) not in texts[file]):
            rejected.append(question or quote)
            continue
        if key in seen_keys:
            continue
        source = _one_line(q.get("source"))
        add(Row(id=rid, key=key, question=question, **cells,
                source=source if source and grounded(source, known) and source.startswith(file) else file,
                quote=quote, file=file))

    for x in _items(reply, "closed"):
        cid = str(x.get("from") or "").strip()
        c = by_cid.get(cid)
        reason = str(x.get("reason") or "").strip()
        by = _one_line(x.get("by"))
        if c is None or cid in placed or reason not in _MODEL_REASONS or reason not in _CLOSABLE[c.kind]:
            continue
        if reason == "decided" and not _settles(by, known, ledger):
            continue
        if reason == "duplicate":
            target = by_cid.get(by)
            if target is None or target.key not in seen_keys:
                continue
        placed.add(cid)
        out_closed.append(Closed(key=c.key, question=c.question or c.text, reason=cast(Reason, reason), by=by,
                                 source=c.source))

    for cid, c in by_cid.items():
        if cid in placed:
            continue
        # Not placed, or closed without grounds: a conservative row — it blocks this build and has no default. Whoever reads it
        # can still answer it.
        how = lab["how"]["external"] if c.checking else lab["how"]["pm"]
        add(Row(id="", key=c.key, question=(c.question or unnumbered(c.text))[:_MAX_QUESTION_CHARS],
                **derive(lab["blocks"]["this"], how, "—", lab["impact"]["na"], lab),
                checking=c.checking, source=c.source, quote=c.quote, file=c.file))

    # The PM moved these facts to obtain to before release (supplement.OpenAnswer.release_only), with what this build uses
    # meanwhile: that call stands over the model's classification, and the PM's words are the row's "meanwhile". Only for facts
    # to obtain — a PM decision stays where the model put it.
    moved = release_only or {}
    for row in rows:
        key = supplement_mod.open_key(row.question)
        if key in moved and row.who == lab["external"]:
            until = f"{lab['pm']}: {moved[key]}" if moved[key] else row.until
            for name, value in derive(lab["blocks"]["release"], row.how, until, row.impact, lab).items():
                setattr(row, name, value)

    number = 0
    for row in rows:
        if re.fullmatch(r"O-\d{2,3}", row.id) and sum(r.id == row.id for r in rows) == 1:
            continue
        while True:
            number += 1
            candidate_id = f"O-{number:02d}"
            if candidate_id not in taken_ids:
                break
        taken_ids.add(candidate_id)
        row.id = candidate_id
    return Record(rows=rows, closed=out_closed, rejected=rejected, plan=plan)


def _items(reply: Mapping, name: str) -> list[dict]:
    value = reply.get(name)
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _one_line(value) -> str:
    return " ".join(str(value or "").split())


#: Upper bound on increments in a plan, and on a name's length. A plan longer than this is a feature list, not a build order.
MAX_INCREMENTS = 12
_MAX_NAME_CHARS = 60


def parse_plan(reply: Mapping) -> list[Increment]:
    """The increments the reply proposes, in order, names unique and one line each."""
    out: list[Increment] = []
    seen: set[str] = set()
    for item in _items(reply, "plan")[:MAX_INCREMENTS]:
        name = _one_line(item.get("name")).strip("*` ")[:_MAX_NAME_CHARS]
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(Increment(name=name, holds=_one_line(item.get("holds"))[:300]))
    return out


def increment_cell(name: str, lab: Mapping) -> str:
    return f"{lab['blocks']['increment']}: {name}"


def increment_of(cell: str, lab: Mapping) -> str | None:
    """The increment a "blocks" cell names, or None if it names none."""
    label = lab["blocks"]["increment"]
    text = cell.strip("* ")
    for sep in (":", "："):
        head, found, name = text.partition(sep)
        if found and head.strip().lower() == label.lower() and name.strip():
            return name.strip()
    return None


def _blocks(given: str, lab: Mapping, plan: Sequence[Increment]) -> str:
    """The "blocks" cell held to its values. An increment the plan does not name, or an unknown value, falls to the
    conservative side: this build."""
    text = given.strip("* ")
    for value in lab["blocks"].values():
        if value != lab["blocks"]["increment"] and text.lower() == value.lower():
            return value
    name = increment_of(text, lab)
    known = {i.name.lower(): i.name for i in plan}
    if name and name.lower() in known:
        return increment_cell(known[name.lower()], lab)
    return lab["blocks"]["this"]


def _how(given: str, lab: Mapping) -> str:
    """The "how" cell: one value, or values joined by an arrow ("측정 → PM 결정"). Anything else is a PM decision."""
    values = list(lab["how"].values())
    parts = [p.strip("* ") for p in re.split(r"\s*(?:→|->)\s*", given) if p.strip("* ")]
    held = [next((v for v in values if p.lower() == v.lower() or p.lower().startswith(v.lower() + " ")), "")
            for p in parts]
    if held and all(held):
        return " → ".join(dict.fromkeys(held))
    return lab["how"]["pm"]


def derive(blocks: str, how: str, until: str, impact: str, lab: Mapping) -> dict[str, str]:
    """A row's cells with who and when worked out from them. Who: the last step of "how" — a fact to obtain (external, data,
    organization) is the PM's external check, a finding is development's, the rest the PM's. When: before build only for what
    blocks this build with nothing to build meanwhile."""
    last = how.split("→")[-1].strip()
    h = lab["how"]
    who = (lab["external"] if last in (h["external"], h["data"], h["org"])
           else lab["dev"] if last == h["dev"] else lab["pm"])
    before = blocks == lab["blocks"]["this"] and until == "—"
    return {"blocks": blocks, "how": how, "until": until, "impact": impact, "who": who,
            "when": lab["before"] if before else lab["during"]}


def classify(q: Mapping, lab: Mapping, plan: Sequence[Increment] = ()) -> dict[str, str]:
    """A question's cells, each held to its allowed values. Unknown values fall to the conservative side: it blocks this
    build, the PM decides, nothing to build meanwhile."""
    blocks = _blocks(_one_line(q.get("blocks")), lab, plan)
    how = _how(_one_line(q.get("how")), lab)
    until = _one_line(q.get("until"))
    if until.strip("* ").lower() in ("", "—", "-", "–", "n/a", lab["none"].lower()):
        until = "—"
    impact_given = _one_line(q.get("impact")).strip("* ")
    impact = next((v for v in lab["impact"].values() if impact_given.lower() == v.lower()), lab["impact"]["na"])
    return derive(blocks, how, until, impact, lab)


_QUESTION_FILE = re.compile(r"[\w./-]+-questions(?:-\d+)?\.md")
_QUESTION_NO = re.compile(r"Q(\d+)")


def _refs(text: str) -> list[tuple[str, int]]:
    """Question rows a citation names: `go-to-market/gtm-questions.md Q12, Q13` → both."""
    hits = list(_QUESTION_FILE.finditer(text))
    out: list[tuple[str, int]] = []
    for i, hit in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        out += [(hit.group(0), int(n)) for n in _QUESTION_NO.findall(text[hit.end():end])]
    return out


def _settles(by: str, known: set[str], ledger: str) -> bool:
    """A "decided" closing must cite something the reader has: a file in the package, and for a ledger citation a row the
    ledger really has."""
    if not by or not grounded(by, known):
        return False
    return all(re.search(rf"{re.escape(path)} Q{number}\b", ledger) for path, number in _refs(by))


# ---- Rendering ----

def render(record: Record, lab: Mapping) -> str:
    columns = lab["open_columns"]
    head = "| " + " | ".join(columns) + " |\n|" + "---|" * len(columns)
    body = "\n".join("| " + " | ".join(_cell(c) for c in (
        r.id, r.question, r.blocks or lab["blocks"]["this"],
        r.how + (f" ({r.checking})" if r.checking else ""), r.until or "—", r.impact or lab["impact"]["na"],
        r.source)) + " |" for r in record.rows)
    return head + ("\n" + body if body else "")


def render_team(record: Record, lab: Mapping) -> str:
    """The team-set values section's body: a fixed line on how to use them, then one row per candidate closed as "team" — its
    text as the material gives it (the value and the prototype's choice), with its source. Code's, like the question table."""
    rows = [c for c in record.closed if c.reason == "team"]
    if not rows:
        return lab["team_none"]
    columns = lab["team_columns"]
    head = "| " + " | ".join(columns) + " |\n|" + "---|" * len(columns)
    body = "\n".join(f"| {_cell(unnumbered(c.question))} | {_cell(c.source)} |" for c in rows)
    return lab["team_intro"] + "\n\n" + head + "\n" + body


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").split())


#: The question section's heading: this layout's (`질문`, `Questions`) and the earlier layout's `Open Questions`.
OPEN_HEADING = re.compile(r"^(#{2,4})\s+(?:Open Questions|Questions|질문)\s*$", re.IGNORECASE)
_OPEN_HEADING = OPEN_HEADING


def insert(doc: str, table: str) -> str:
    """vision.md with its question section replaced by the table. Whatever the model wrote there goes — the table is code's."""
    lines = doc.rstrip("\n").splitlines()
    for i, line in enumerate(lines):
        if found := _OPEN_HEADING.match(line):
            level = len(found.group(1))
            end = next((j for j in range(i + 1, len(lines))
                        if (h := _HEADING.match(lines[j])) and len(h.group(1)) <= level), len(lines))
            tail = ["", *lines[end:]] if end < len(lines) else []
            return "\n".join([*lines[:i + 1], "", table, *tail]) + "\n"
    return "\n".join([*lines, "", "## Questions", "", table]) + "\n"


def insert_section(doc: str, title: str, body: str, after: str) -> str:
    """vision.md with the level-2 section `title` holding `body` — whatever the model wrote there goes. Without that section
    it goes right after the section `after`, else at the end."""
    lines = doc.rstrip("\n").splitlines()

    def find(name: str) -> int:
        return next((i for i, line in enumerate(lines) if re.fullmatch(rf"##\s+{re.escape(name)}\s*", line.strip(),
                                                                       re.IGNORECASE)), -1)

    def end_of(i: int) -> int:
        return next((j for j in range(i + 1, len(lines)) if (h := _HEADING.match(lines[j])) and len(h.group(1)) <= 2),
                    len(lines))
    at = find(title)
    if at >= 0:
        end = end_of(at)
        tail = ["", *lines[end:]] if end < len(lines) else []
        return "\n".join([*lines[:at + 1], "", body, *tail]) + "\n"
    anchor = find(after)
    if anchor < 0:
        return "\n".join([*lines, "", f"## {title}", "", body]) + "\n"
    end = end_of(anchor)
    tail = ["", *lines[end:]] if end < len(lines) else []
    return "\n".join([*lines[:end], "", f"## {title}", "", body, *tail]) + "\n"
