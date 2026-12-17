# backend/aipds/routes/handoff.py — API for the handoff tab.
#
# Assessment, supplementation, and generation all live in aipds/handoff/; this module only
# reads from the workspace and passes things along.
from __future__ import annotations

import asyncio
import io
import zipfile

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

import aipds.app as app_module
from aipds import doc_revisions
from aipds.agent import prompts
from aipds.answer_summary import answer_summary
from aipds.audit_log import UserInput
from aipds.handoff import ledger, package, readiness, skill_bundle, supplement
from aipds.parsers.questions import parse_question_file
from aipds.proto.layout import discover as discover_prototypes
from aipds.proto.source import attachment_entries, design_entries
from aipds.question_files import is_question_file
from aipds.routes.deps import ensure_workspace
from aipds.routes.turns import ensure_idle, start_turn

router = APIRouter()

_DISCOVERY = "aiplc-docs/discovery/"
_UPLOADS = "uploads/"


async def _paths(pid: str) -> list[str]:
    ws = await ensure_workspace(pid)
    return await ws.runner.list_files("aiplc-docs/**/*")


async def _readiness(pid: str, paths: list[str] | None = None) -> readiness.Readiness:
    ws = await ensure_workspace(pid)
    paths = paths if paths is not None else await _paths(pid)
    wanted = readiness.contents_needed(paths)
    texts = await asyncio.gather(*(ws.runner.read_file(p) for p in wanted))
    state = readiness.assess(paths, dict(zip(wanted, texts)))
    # A spec built as variants needs the PM's adoption first: otherwise the package would carry a
    # form nobody chose (the base stands in when none is adopted).
    from aipds.proto import variants
    s3 = app_module.s3_store_factory(pid)
    regs = await asyncio.gather(*(variants.load_for_listing(s3, p.id) for p in state.prototypes))
    state.unadopted = [r.base for r in regs if r.variants and r.adopted not in r.members()]
    if state.unadopted:
        state.blockers.append("variant_not_adopted")
    return state


@router.get("/projects/{pid}/handoff/readiness", response_model=readiness.Readiness)
async def get_handoff_readiness(pid: str):
    """Which materials for building the handoff package exist and which are missing — the
    readiness screen of the handoff tab."""
    return await _readiness(pid)


async def _view(pid: str, s3, state: readiness.Readiness,
                record: supplement.Supplement) -> supplement.SupplementView:
    """Supplement screen. If there is a last package, its open decisions that are the PM's
    share are included along with their options — read from the documents each time, not
    stored."""
    decisions = await _decisions(pid)
    manifest = await package.load_manifest(s3)
    doc, kind = None, "vision"
    if manifest is not None and manifest.status == "ready":
        doc, kind = await package.stored_decisions(s3)
    if doc is None:
        return supplement.view(state, record, decisions=decisions)
    language = app_module.project_language(pid)
    view = supplement.view(state, record, package.open_questions(doc, language, kind=kind),
                           await package.load_options(s3), has_package=True, decisions=decisions)
    view.start = package.start_conditions(record, await package.load_open_record(s3), language)
    return view


async def _decisions(pid: str) -> list[supplement.Decision]:
    """Every answered Discovery question, read from the question files the ledger reads — where the tab lets the PM change a
    decision."""
    ws = await ensure_workspace(pid)
    texts = await package.read_sources(ws.runner.read_file, package.select_sources(await _paths(pid)))
    return ledger.decisions(texts)


@router.get("/projects/{pid}/handoff/supplement", response_model=supplement.SupplementView)
async def get_handoff_supplement(pid: str):
    """Supplementary questions (empty sections, open decisions that are the PM's share) and
    their answers."""
    state = await _readiness(pid)
    s3 = app_module.s3_store_factory(pid)
    return await _view(pid, s3, state, await supplement.load(s3))


class ReviseBody(BaseModel):
    #: Workspace path of the question file (`aiplc-docs/discovery/…-questions.md`).
    file: str
    number: int
    #: The new value, in the question form's contract (`"B"`, `"B: note"`, `"A,C"`, free text for Other).
    answer: str


@router.post("/projects/{pid}/handoff/revise")
async def revise_answer(pid: str, body: ReviseBody):
    """Changes the answer to a question a finished stage settled, then starts the turn that carries the change through.

    The `[Answer]:` tags are the web's to write, so the change goes through here, by the same path as the question form
    (`Workspace.put_answers`) — a change asked for in chat had nowhere to land: one agent kept the rule and left the old answer,
    another broke it (prompts.answer_revised). The agent then handles what relies on the answer, by the upstream procedure.

    Only an answered Discovery question file is accepted, and only a different answer: the endpoint changes decisions, it does not
    answer open rounds — those stay the question form's. A running turn is refused with 409 before the file is touched.
    """
    name = body.file
    if name not in package.select_sources([name]):
        raise HTTPException(status_code=400, detail="not a discovery question file")
    answer = body.answer.strip()
    if not answer:
        raise HTTPException(status_code=400, detail="empty answer")
    ws = await ensure_workspace(pid)
    ensure_idle(ws)
    try:
        text = await ws.runner.read_file(name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="question file not found")
    # The path rule admits Discovery documents too; a question file is told by its content (aipds/question_files).
    if not is_question_file(name, text):
        raise HTTPException(status_code=400, detail="not a discovery question file")
    before = parse_question_file(name.rsplit("/", 1)[-1], text)
    old = next((q.answer for q in before.questions if q.number == body.number), None)
    if not (old or "").strip():
        raise HTTPException(status_code=409, detail="question not answered")
    if old.strip() == answer:
        raise HTTPException(status_code=400, detail="answer unchanged")
    after = await ws.put_answers(name, {body.number: answer})
    # Same boundary as the question form (routes/answers.py): the documents this change is about to rewrite.
    await doc_revisions.capture_before_answers(ws.runner, kind=doc_revisions.KIND_REVISION,
                                               source=name)
    language = app_module.project_language(pid)
    old_summary = answer_summary(before, {body.number: old.strip()}, language)
    new_summary = answer_summary(after, {body.number: answer}, language)
    text = prompts.answer_revised(language, name, old_summary, new_summary)
    record = UserInput(text=prompts.revision_change(language, old_summary, new_summary),
                       source="revision", language=language, detail=name.rsplit("/", 1)[-1])
    job = start_turn(ws, "message", lambda: ws.runner.send_message(text, record), record.text)
    return {"turn_id": job.id}


@router.put("/projects/{pid}/handoff/supplement", response_model=supplement.SupplementView)
async def put_handoff_supplement(pid: str, body: supplement.SupplementUpdate):
    """Saves the whole form. Only answers are recorded; AI-PLC artifacts are not touched."""
    state = await _readiness(pid)
    s3 = app_module.s3_store_factory(pid)
    try:
        record = supplement.apply(await supplement.load(s3), body)
    except supplement.InvalidSupplement as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await supplement.save(s3, record)
    return await _view(pid, s3, state, record)


class GenerateRequest(BaseModel):
    #: Keeps the finished stages of a previous failed or interrupted attempt and does only
    #: the rest. If the sources changed in the meantime, the server starts over from scratch
    #: (handoff/package.run).
    resume: bool = False
    #: Writes vision.md anew instead of editing the last version (handoff/previous).
    fresh: bool = False


@router.post("/projects/{pid}/handoff/package", status_code=202,
             response_model=package.Manifest)
async def generate_handoff_package(pid: str, body: GenerateRequest | None = None):
    """Starts generation and returns immediately. The screen watches progress via GET
    (handoff/package header)."""
    paths = await _paths(pid)
    state = await _readiness(pid, paths)
    if state.blockers:
        raise HTTPException(status_code=409, detail={"blockers": state.blockers})
    if package.jobs.running(pid):
        raise HTTPException(status_code=409, detail="already generating")
    s3 = app_module.s3_store_factory(pid)
    # The PM judges the handoff before the package is built (supplement.GateDecision): a lock found in vision.md afterwards
    # told the PM nothing they could act on.
    record = await supplement.load(s3)
    if record.gate is None or not record.gate.decision:
        raise HTTPException(status_code=409, detail="judgment_needed")
    ws = await ensure_workspace(pid)
    started = await package.start(s3, state, resume=bool(body and body.resume))
    package.jobs.spawn(pid, package.run(
        s3, read=ws.runner.read_file, paths=paths, readiness=state, language=app_module.project_language(pid),
        call=app_module.handoff_writer_factory(pid), started=started,
        folder=package.archive_folder(pid), fresh=bool(body and body.fresh)))
    return started


@router.get("/projects/{pid}/handoff/package", response_model=package.PackageView)
async def get_handoff_package(pid: str):
    """The last package built: status, file contents, check results, and sources changed
    since it was built."""
    paths = await _paths(pid)
    ws = await ensure_workspace(pid)
    view = await package.view(app_module.s3_store_factory(pid), read=ws.runner.read_file,
                              paths=paths, running=package.jobs.running(pid))
    if view.files:
        skill_files = await _skill_files(pid, paths)
        s3 = app_module.s3_store_factory(pid)
        record = await supplement.load(s3)
        _fresh_fixed_files(pid, view.files, design=bool(await _design(pid, paths)),
                           skill_dirs=_skill_dirs(skill_files), track=_track(paths, skill_files),
                           existing=supplement.is_existing(record), start=await _start(pid, s3, record),
                           reference=bool(await _reference(pid, paths)))
        # The tab shows what the zip will hold: the skill-form bundle's documents too. The
        # skills' other files (scripts, data) are only in the zip — the tab renders Markdown.
        view.files.update({path: data.decode("utf-8", "replace")
                           for path, data in skill_files.items() if path.endswith(".md")})
    return view


async def _skill_files(pid: str, paths: list[str]) -> dict[str, bytes]:
    """The skill-form prototypes' bundle by its path in the zip (handoff/skill_bundle.py); empty for none."""
    return await skill_bundle.archive_entries(
        app_module.s3_store_factory(pid), sorted(discover_prototypes(paths)), app_module._proto_root(),
        pid, app_module.project_language(pid))


def _skill_dirs(skill_files: dict[str, bytes]) -> list[str]:
    """The bundle folders (skill_bundle.folders) read back from the bundle: each holds one
    `fidelity.md` (`mcp-spec.md` is absent for a prototype with no tool connection)."""
    return sorted(path[:-len("fidelity.md")] for path in skill_files
                  if path == "fidelity.md" or path.endswith("/fidelity.md"))


def _track(paths: list[str], skill_files: dict[str, bytes]) -> package.Track:
    """How the package says to start (package.track), from the specs and the bundles the zip holds."""
    return package.track(len(discover_prototypes(paths)), _skill_dirs(skill_files),
                         any(p == "mcp-spec.md" or p.endswith("/mcp-spec.md") for p in skill_files))


async def _start(pid: str, s3, record: supplement.Supplement) -> supplement.StartConditions:
    """The last package's start conditions as the record stands now (package.start_conditions)."""
    return package.start_conditions(record, await package.load_open_record(s3), app_module.project_language(pid))


def _fresh_fixed_files(pid: str, files: dict[str, str], *, design: bool,
                       skill_dirs: list[str] | None = None, track: package.Track = "app",
                       existing: bool = False, start: supplement.StartConditions | None = None,
                       reference: bool = False) -> None:
    """Rewrites the start prompt, the project rules and the README from what the zip holds now. What is stored is
    the text at build time, so this keeps them consistent with the downloaded zip — the
    folder name in the start prompt (even for packages built before the naming rule changed)
    and, in the README, whether there is a `design/` folder to point at. `skill_dirs` is where
    skill-form bundles sit, so all three point at them (empty: none). `track` decides which of them
    ship: on the `skills` track `rollout.md` replaces the AI-DLC files. The forms are read now, not
    at build time, so a reset that changed a form since shows here and in the zip alike. All are
    fixed text, with no model."""
    fixed = package.fixed_files(app_module.project_language(pid), package.archive_folder(pid), design=design,
                                skill_dirs=skill_dirs or [], track=track, present=list(files), existing=existing,
                                start=start, reference=reference)
    for name, text in fixed.items():
        if text is None:
            files.pop(name, None)
        else:
            files[name] = text


async def _design(pid: str, paths: list[str]) -> dict[str, bytes]:
    """The brand files of the project's branded prototypes, by their path in the zip
    (handoff/package.design_archive). Read when the zip is, like the originals: the
    prototype's own copy — the admin profile may have changed or gone since, and an
    unbranded prototype has none (proto/source.design_entries)."""
    s3 = app_module.s3_store_factory(pid)
    slugs = sorted(discover_prototypes(paths))
    found = await asyncio.gather(*(
        design_entries(build_dir=app_module._proto_root() / pid / slug, s3=s3, slug=slug)
        for slug in slugs))
    return package.design_archive(dict(zip(slugs, found)))


async def _reference(pid: str, paths: list[str]) -> dict[str, bytes]:
    """What the PM attached in each prototype's build chat, by its path in the zip (handoff/package.reference_archive)."""
    s3 = app_module.s3_store_factory(pid)
    slugs = sorted(discover_prototypes(paths))
    found = await asyncio.gather(*(
        attachment_entries(build_dir=app_module._proto_root() / pid / slug, s3=s3, slug=slug) for slug in slugs))
    return package.reference_archive(dict(zip(slugs, found)))


class ResetResult(BaseModel):
    deleted: int


@router.delete("/projects/{pid}/handoff", response_model=ResetResult)
async def reset_handoff(pid: str):
    """Fully resets the handoff tab: package, previous versions and supplementary answers.
    Discovery artifacts are not touched. Rejected while
    generation is running — the running job would rewrite the manifest after the
    deletion."""
    await ensure_workspace(pid)
    if package.jobs.running(pid):
        raise HTTPException(status_code=409, detail="generating")
    return ResetResult(deleted=await package.reset(app_module.s3_store_factory(pid)))


def _content_disposition(pid: str) -> str:
    """The zip name equals the name of its top-level folder (package.archive_folder). Both
    are names converted to ASCII, so there is no need to supply a separate UTF-8 name."""
    return f'attachment; filename="{package.archive_folder(pid)}.zip"'


@router.get("/projects/{pid}/handoff/package/archive")
async def download_handoff_package(pid: str):
    """Under `{pid}-handoff/`: package files + Discovery sources (`discovery/`, evidence
    only) + uploaded source materials (`uploads/`) + the brand guide a prototype applied
    (`design/`, if any). Prototype sources are not included."""
    s3 = app_module.s3_store_factory(pid)
    manifest = await package.load_manifest(s3)
    if manifest is None or manifest.status != "ready":
        raise HTTPException(status_code=404, detail="no package")
    paths = await _paths(pid)
    ws = await ensure_workspace(pid)
    built = await package.read_package(s3, manifest)
    design = await _design(pid, paths)
    # Skill-form prototypes add their bundle (handoff/skill_bundle.py); none adds nothing.
    skill_files = await _skill_files(pid, paths)
    record = await supplement.load(s3)
    reference = await _reference(pid, paths)
    _fresh_fixed_files(pid, built, design=bool(design), skill_dirs=_skill_dirs(skill_files),
                       track=_track(paths, skill_files), existing=supplement.is_existing(record),
                       start=await _start(pid, s3, record), reference=bool(reference))
    raw = package.archive_originals(
        await package.read_sources(ws.runner.read_file, package.archive_candidates(paths)))
    uploads = await s3.list(_UPLOADS)
    buf = io.BytesIO()
    # Every entry goes under a single folder with the same name as the zip — the paths in
    # the start prompt point to it.
    root = package.archive_folder(pid) + "/"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in built.items():
            zf.writestr(root + name, text)
        for path, text in raw.items():
            zf.writestr(root + "discovery/" + path[len(_DISCOVERY):], text)
        # Uploads are kept byte-for-byte — the original shape of forms and regulations is
        # the input that development receives.
        for key in uploads:
            zf.writestr(root + key, await s3.get_bytes(key))
        # The brand guide the prototype applied, as reference for the team's technical
        # environment document — it reached the prototype only through the build workspace.
        for path, data in design.items():
            zf.writestr(root + path, data)
        # What the PM attached in the build chat: reference for layout, flow and look (README says so).
        for path, data in reference.items():
            zf.writestr(root + path, data)
        for path, data in skill_files.items():
            zf.writestr(root + path, data)
    return Response(content=buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": _content_disposition(pid)})
