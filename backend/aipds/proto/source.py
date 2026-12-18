# backend/aipds/proto/source.py — the single way to gather one prototype's **source**.
#
# Two zips ask the same question: the developer-team handoff archive
# (download_prototype_archive in routes/prototypes.py) and the project bundle
# (project_export.py). Both ask "give me this prototype's code", and with two copies of the
# answer only one gets fixed — and this answer includes the credential exclusion
# (`.proto-token` in project_bundle.SOURCE_EXCLUDED_FILES).
#
# **Local first, S3 fallback.** The in-process builder writes directly into the local build
# tree and ProtoHost serves from that spot, so the newest copy is on disk. If it is not on
# disk (a replaced instance), the current source generation in S3 is canonical (proto/store.py).
from __future__ import annotations

import asyncio
import os
from pathlib import Path

from aipds.pathsafe import read_bytes_beneath
from aipds.project_bundle import SOURCE_EXCLUDED_DIRS, source_excluded
from aipds.proto import design_sync
from aipds.proto.attachments import ATTACHMENTS_DIR
from aipds.proto.store import PrototypeStore, local_entries, source_prefix
from aipds.s3store import S3StoreLike


async def source_entries(*, build_dir: Path, s3: S3StoreLike,
                         slug: str) -> list[tuple[str, bytes]]:
    """List of (build-tree relative path, bytes). Empty list if there is no source.

    Returning bytes is the point — decoding to text would corrupt images and fonts
    into U+FFFD (the reason get_bytes/put_bytes exist in s3store.py).
    """
    entries = await asyncio.to_thread(local_entries, build_dir)
    if entries:
        return entries
    return [(rel, data) for rel, data in await PrototypeStore(s3).entries(slug)
            if not source_excluded(rel)]


async def design_entries(*, build_dir: Path, s3: S3StoreLike, slug: str) -> dict[str, bytes]:
    """The brand guide the web put into this prototype → `{"DESIGN.md": bytes}` (the admin profile's prose, as the build read
    it), or empty if the prototype was not branded.

    The root theme file is the only evidence the web planted it (proto/design_sync): without it, a root `DESIGN.md` may be the
    build agent's own notes, so nothing is returned. The theme file itself is not returned — CSS variables wired into the
    prototype's own stack are a technical artifact, like the build instructions. A prototype whose user chose a look other than
    the brand has neither file (design_choice). Same source as `source_entries` — the local build tree first, else the current
    generation in S3.
    """
    names = (design_sync.DESIGN_FILENAME, design_sync.THEME_FILENAME)
    found = await asyncio.to_thread(_local_design, build_dir, names)
    if not found:
        found = await _stored_design(s3, slug, names)
    if design_sync.THEME_FILENAME not in found or design_sync.DESIGN_FILENAME not in found:
        return {}
    return {design_sync.DESIGN_FILENAME: found[design_sync.DESIGN_FILENAME]}


async def attachment_entries(*, build_dir: Path, s3: S3StoreLike, slug: str) -> dict[str, bytes]:
    """The files the PM attached in the build chat (proto/attachments: images and Markdown only) → their path under
    `attachments/` → bytes. Same source as `design_entries` — the local build tree first, else the current generation in S3.

    A brand guide or a capture of today's screens the PM attached reached the prototype only this way: observed (an AI-DLC
    review of a real package), brand tokens attached in the chat were applied, yet the package had no `design/`, which holds
    only what the web planted from the admin profile.
    """
    found = await asyncio.to_thread(_local_attachments, build_dir)
    return found if found else await _stored_attachments(s3, slug)


def _local_attachments(build_dir: Path) -> dict[str, bytes]:
    root = build_dir / ATTACHMENTS_DIR
    if not root.is_dir():
        return {}
    out: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(build_dir).as_posix()
        try:
            out[rel] = read_bytes_beneath(build_dir, rel)
        except (OSError, ValueError):
            continue
    return out


async def _stored_attachments(s3: S3StoreLike, slug: str) -> dict[str, bytes]:
    current = await PrototypeStore(s3).current(slug)
    if current is None:
        return {}
    prefix = f"{source_prefix(slug)}{current['gen']:06d}/"
    out: dict[str, bytes] = {}
    for key in sorted(await s3.list(prefix + ATTACHMENTS_DIR + "/")):
        try:
            out[key[len(prefix):]] = await s3.get_bytes(key)
        except FileNotFoundError:
            continue
    return out


def _local_design(build_dir: Path, names: tuple[str, ...]) -> dict[str, bytes]:
    if not build_dir.is_dir():
        return {}
    out: dict[str, bytes] = {}
    for name in names:
        try:
            out[name] = read_bytes_beneath(build_dir, name)
        except (OSError, ValueError):
            continue
    return out


async def _stored_design(s3: S3StoreLike, slug: str, names: tuple[str, ...]) -> dict[str, bytes]:
    current = await PrototypeStore(s3).current(slug)
    if current is None:
        return {}
    prefix = f"{source_prefix(slug)}{current['gen']:06d}/"
    out: dict[str, bytes] = {}
    for name in names:
        try:
            out[name] = await s3.get_bytes(prefix + name)
        except FileNotFoundError:
            continue
    return out


def newest_source_mtime(build_dir: Path) -> float | None:
    """The most recent modification time (epoch seconds) of the **source** in the build tree. None if there is no source.

    Compared against `ProtoHost`'s `built_at` to decide "is the running server an older
    version?". Once running prototypes became editable, there are periods where the server
    keeps running while only the source changes, and if the card then says only "running
    :4007", the user reads it as the change having been applied — while the link sent to
    participants shows the previous version.

    **The exclusion rules are part of the right answer.** Using the plain latest mtime would
    report every prototype as stale forever: `npm install` writes `node_modules/`,
    `npm run build` writes `.next/`, and hosting writes `.proto-host.log`, all **after**
    `built_at`. So this function uses the same set as `source_entries` — that is why this
    module is a consumer of that set; with two copies, only one gets fixed.

    **Directories are pruned rather than walked into.** The list route calls this for every
    card, and that list is polled. `node_modules` is measured at tens of thousands of files,
    so filtering while walking gives the same answer but slows the list response — hence
    pruning `dirnames` with `os.walk` (the same walk as `store.local_entries`).
    """
    if not build_dir.is_dir():
        return None
    newest: float | None = None
    for dirpath, dirnames, filenames in os.walk(build_dir):
        dirnames[:] = [d for d in dirnames if d not in SOURCE_EXCLUDED_DIRS]
        rel_dir = Path(dirpath).relative_to(build_dir)
        for name in filenames:
            rel = (rel_dir / name).as_posix()
            if source_excluded(rel):
                continue
            try:
                mtime = os.stat(os.path.join(dirpath, name)).st_mtime
            except OSError:
                # A file that vanished mid-walk (the agent is writing right now). This
                # check is auxiliary information, so it must not kill the list query.
                continue
            if newest is None or mtime > newest:
                newest = mtime
    return newest
