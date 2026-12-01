# backend/aipds/proto/skill_runtime.py — the shared skill preview template, as the web handles it.
#
# **One template, cloned per prototype.** Prototypes of the `ai-tool` forms (proto/solution_form.py)
# are not apps: the build session writes only `skills/`, `mcp/` and `prototype.json`, and the
# chat screen plus the Agent SDK runner come from `proto-config/templates/skill-runtime/`. The web
# clones it into `prototype/` before the first build session and, on every hosting start,
# **overwrites** it with the copy the web holds (design §4): the template carries the tool policy
# shown to outside validation users, so whatever the build agent or anything else did to it must
# not survive a restart. A difference found by hash is noted in the host log.
#
# **Fast restart.** The template has no build step, and its dependencies only change with the
# template. Hosting passes `install_key()` to `ProtoHost.start`, which skips `npm install` when
# the key matches the last successful install and `node_modules` is there — editing a skill's
# criteria table and hosting again is a server restart (≈0.15s, design §5 measurements).
#
# **Conversations are evidence.** The runtime writes one JSONL file per browser session under
# `prototype/.runtime-home/conversations/`. `archive()` copies them to
# `demo-records/{slug}/preview-conversations/` — beside the demo records, outside the tree a reset
# wipes — and meters the turns it has not seen before as the prototype's token usage.
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from aipds.pathsafe import read_bytes_beneath, read_text_beneath, stat_beneath, write_beneath
from aipds.proto.demo_notes import records_prefix
from aipds.proto.limits import PREVIEW_MAX_CONVERSATIONS_DEFAULT, PREVIEW_MAX_CONVERSATIONS_ENV

#: The template in the app tree (the deployed tree is the repository).
TEMPLATE_DIR = Path(__file__).resolve().parents[3] / "proto-config" / "templates" / "skill-runtime"

#: Top-level entries of `prototype/` that belong to the template. The build agent may not write
#: them (proto/build_guard.py) and hosting overwrites them.
PROTECTED = ("runtime", "package.json", "package-lock.json", ".gitignore")

#: Written by the web on every start, never part of the template comparison.
SETTINGS = "runtime/settings.json"

#: Directories inside the template that do not ship to prototypes.
_SKIP_DIRS = ("runtime/test/",)

DEFAULT_MAX_CONVERSATIONS = PREVIEW_MAX_CONVERSATIONS_DEFAULT
MAX_CONVERSATIONS_ENV = PREVIEW_MAX_CONVERSATIONS_ENV

_CONVERSATIONS = ".runtime-home/conversations"
_SID = re.compile(r"^[a-f0-9]{32}$")


def max_conversations() -> int:
    try:
        value = int(os.environ.get(MAX_CONVERSATIONS_ENV, DEFAULT_MAX_CONVERSATIONS))
    except ValueError:
        return DEFAULT_MAX_CONVERSATIONS
    return max(1, value)


def template_files(template: Path = TEMPLATE_DIR) -> dict[str, bytes]:
    """Relative path → content of every file the template ships."""
    out: dict[str, bytes] = {}
    for name in PROTECTED:
        src = template / name
        if src.is_file():
            out[name] = src.read_bytes()
        elif src.is_dir():
            for path in sorted(src.rglob("*")):
                rel = path.relative_to(template).as_posix()
                if path.is_file() and not rel.startswith(_SKIP_DIRS) and rel != SETTINGS:
                    out[rel] = path.read_bytes()
    return out


def template_version(template: Path = TEMPLATE_DIR) -> str:
    return (template / "runtime" / "VERSION").read_text(encoding="utf-8").strip()


def install_key(template: Path = TEMPLATE_DIR) -> str:
    """Changes exactly when `npm install` has to run again: the template version and its
    dependency manifests."""
    h = hashlib.sha256()
    h.update(template_version(template).encode())
    for name in ("package.json", "package-lock.json"):
        p = template / name
        h.update(b"\0" + (p.read_bytes() if p.is_file() else b""))
    return h.hexdigest()[:32]


def _settings(language: str) -> bytes:
    return (json.dumps({"maxConversations": max_conversations(),
                        "language": "en" if language == "en" else "ko"}) + "\n").encode()


def _read_bytes(root: Path, rel: str) -> bytes | None:
    try:
        if stat_beneath(root, rel) is None:
            return None
        return read_bytes_beneath(root, rel)
    except (OSError, ValueError):
        return None


@dataclass
class SyncReport:
    #: Template files that existed with other content (someone changed them).
    changed: list[str] = field(default_factory=list)
    #: Template files that were missing (first clone, or deleted).
    added: list[str] = field(default_factory=list)
    #: Files under runtime/ the template does not have (removed).
    removed: list[str] = field(default_factory=list)


def sync(proto_dir: Path, language: str = "ko", template: Path = TEMPLATE_DIR) -> SyncReport:
    """Make `prototype/`'s template part exactly the web's copy. Also the first clone.

    The tree is written by the build agent and the sandboxed prototype, so nothing is read or
    written through a link (pathsafe).
    """
    proto_dir = Path(proto_dir)
    proto_dir.mkdir(parents=True, exist_ok=True)
    report = SyncReport()
    files = template_files(template)
    for rel, body in files.items():
        current = _read_bytes(proto_dir, rel)
        if current == body:
            continue
        (report.added if current is None else report.changed).append(rel)
        write_beneath(proto_dir, rel, body)
    runtime = proto_dir / "runtime"
    if runtime.is_dir() and not runtime.is_symlink():
        for path in sorted(runtime.rglob("*"), reverse=True):
            rel = path.relative_to(proto_dir).as_posix()
            if rel in files or rel == SETTINGS:
                continue
            if path.is_symlink() or path.is_file():
                path.unlink()
                report.removed.append(rel)
            elif path.is_dir():
                try:
                    path.rmdir()
                except OSError:
                    pass
    write_beneath(proto_dir, SETTINGS, _settings(language))
    for rel in ("skills", "mcp/data"):
        target = proto_dir / rel
        if not target.exists():
            target.mkdir(parents=True)
    return report


def clone(proto_dir: Path, language: str = "ko", template: Path = TEMPLATE_DIR) -> bool:
    """Clone the template into an empty or partial `prototype/` before a build session.
    True when anything was written. Same operation as `sync` — kept as a name for the call site."""
    report = sync(proto_dir, language, template)
    return bool(report.added or report.changed or report.removed)


# ---- conversations ----

def archive_prefix(slug: str) -> str:
    return f"{records_prefix(slug)}preview-conversations/"


def local_conversations(proto_dir: Path) -> dict[str, str]:
    """sid → JSONL text of the conversations the runtime wrote."""
    root = Path(proto_dir) / _CONVERSATIONS
    out: dict[str, str] = {}
    if not root.is_dir() or root.is_symlink():
        return out
    for path in sorted(root.iterdir()):
        sid = path.name.removesuffix(".jsonl")
        if not path.name.endswith(".jsonl") or not _SID.match(sid):
            continue
        try:
            out[sid] = read_text_beneath(Path(proto_dir), f"{_CONVERSATIONS}/{path.name}")
        except (OSError, ValueError, UnicodeDecodeError):
            continue
    return out


def parse_turns(text: str) -> list[dict]:
    turns = []
    for line in text.splitlines():
        try:
            turn = json.loads(line)
        except ValueError:
            continue
        if isinstance(turn, dict):
            turns.append(turn)
    return turns


async def archive(s3, slug: str, proto_dir: Path, usage=None) -> int:
    """Copy conversations that grew since the last archive. Returns how many files were written.

    `usage` (token_usage.UsageRecorder) is given each new turn's SDK usage once: a turn is new
    when its line is past what the archived copy already held.
    """
    written = 0
    for sid, text in local_conversations(proto_dir).items():
        key = f"{archive_prefix(slug)}{sid}.jsonl"
        try:
            previous = await s3.get(key)
        except FileNotFoundError:
            previous = ""
        if previous == text:
            continue
        if usage is not None:
            seen = len(parse_turns(previous))
            for turn in parse_turns(text)[seen:]:
                if isinstance(turn.get("usage"), dict):
                    usage.add_sdk_usage(turn["usage"], turn.get("model"))
        await s3.put(key, text)
        written += 1
    tools = _local_tools(proto_dir)
    if tools is not None:
        key = tools_key(slug)
        try:
            previous = await s3.get(key)
        except FileNotFoundError:
            previous = None
        if previous != tools:
            await s3.put(key, tools)
    if written and usage is not None:
        await usage.flush()
    return written


def tools_key(slug: str) -> str:
    """The archived `tools/list` snapshot of the mock MCP (runtime/tools-snapshot.mjs)."""
    return f"{records_prefix(slug)}preview-tools.json"


def _local_tools(proto_dir: Path) -> str | None:
    try:
        text = read_text_beneath(Path(proto_dir), ".runtime-home/tools.json")
        json.loads(text)
        return text
    except (OSError, ValueError, UnicodeDecodeError):
        return None


async def tools_snapshot(s3, slug: str, proto_dir: Path) -> dict | None:
    """The mock MCP's tools as the preview last listed them: the local snapshot first, else the
    archived one. None if the preview never ran."""
    text = _local_tools(proto_dir)
    if text is None:
        try:
            text = await s3.get(tools_key(slug))
        except FileNotFoundError:
            return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) and isinstance(data.get("tools"), list) else None


async def archived_turns(s3, slug: str) -> list[dict]:
    """Every archived preview turn of this prototype, oldest first, with its conversation id."""
    out: list[dict] = []
    for key in sorted(await s3.list(archive_prefix(slug))):
        if not key.endswith(".jsonl"):
            continue
        sid = key.rsplit("/", 1)[-1].removesuffix(".jsonl")
        try:
            text = await s3.get(key)
        except FileNotFoundError:
            continue
        out.extend({**t, "conversation": sid} for t in parse_turns(text))
    out.sort(key=lambda t: str(t.get("at", "")))
    return out


def summarize(turns: list[dict]) -> dict:
    """Totals over preview turns, in the shape of demo_notes.PreviewSummary."""
    skills: list[str] = []
    out = {"conversations": len({t.get("conversation") for t in turns}), "turns": len(turns),
           "tool_calls": 0, "record_writes": 0}
    for t in turns:
        summary = t.get("summary") if isinstance(t.get("summary"), dict) else {}
        for name in summary.get("skills") or []:
            if isinstance(name, str) and name not in skills:
                skills.append(name[:80])
        out["tool_calls"] += int(summary.get("toolCalls") or 0)
        out["record_writes"] += int(summary.get("recordWrites") or 0)
    return {**out, "skills": skills[:20]}


def conversations_view(turns: list[dict]) -> list[dict]:
    """One row per conversation, newest first: when it ran and what it did."""
    by: dict[str, list[dict]] = {}
    for t in turns:
        by.setdefault(str(t.get("conversation")), []).append(t)
    rows = []
    for sid, items in by.items():
        rows.append({"id": sid, "first_at": items[0].get("at"), "last_at": items[-1].get("at"),
                     "first_request": str(items[0].get("user", ""))[:120],
                     **summarize(items)})
    rows.sort(key=lambda r: str(r["last_at"]), reverse=True)
    return rows


# ---- skill catalog ----

#: Same folder-name rule as the runtime's `skillNames` (runtime/skills.mjs): only these are invoked.
_SKILL_DIR = re.compile(r"^prototype/skills/([a-z0-9][a-z0-9-]*)/SKILL\.md$")
_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_DESCRIPTION = re.compile(r"^description:\s*(.*?)\s*$", re.MULTILINE)

#: Kept short: the catalog goes into a prompt and to the demo panel, and the description is what
#: decides whether the skill is invoked, so its opening is what matters.
MAX_DESCRIPTION = 300


def skill_catalog(entries: dict[str, bytes]) -> list[dict]:
    """The skills the preview can invoke, from the source entries (proto/source.source_entries):
    `[{"name", "description"}]` sorted by name. `name` is the folder name the runtime registers
    and the execution summary records; `description` comes from the SKILL.md frontmatter, which is
    what decides whether the skill is invoked."""
    out = []
    for rel, data in entries.items():
        m = _SKILL_DIR.match(rel)
        if not m:
            continue
        text = data.decode("utf-8", "replace")
        front = _FRONTMATTER.match(text)
        desc = _DESCRIPTION.search(front.group(1)) if front else None
        description = (desc.group(1).strip().strip("\"'") if desc else "")
        out.append({"name": m.group(1), "description": description[:MAX_DESCRIPTION]})
    return sorted(out, key=lambda s: s["name"])


async def catalog(s3, slug: str, build_dir: Path) -> list[dict]:
    """`skill_catalog` of the prototype's current source (local build tree first, else S3)."""
    from aipds.proto.source import source_entries
    return skill_catalog(dict(await source_entries(build_dir=build_dir, s3=s3, slug=slug)))
