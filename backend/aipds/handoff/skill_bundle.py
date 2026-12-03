# backend/aipds/handoff/skill_bundle.py — the extra handoff files for skill-form prototypes.
#
# A prototype decided as `ai-tool` or `ai-tool-with-system` (proto/solution_form.py) is validated
# as skills plus a mock MCP, not as an app, so what development takes over is different too. The
# package's vision.md contract does not change; next to it go:
#
#   skill/            the prototype's `skills/`, as is
#   mcp-spec.md       the mock MCP tools: name, read/write, input and output; where to connect
#                     and with which permissions left blank for the team. Absent for a prototype
#                     validated with no tool connection (solution_form.Decision.no_tools)
#   record-rules.md   (ai-tool-with-system only) what each write tool records, where, under whose
#                     name and with which criteria version
#   fidelity.md       how the preview differs from the real AI tools (fixed text + per target tool),
#                     and how the skill calls judged in the demo records came out
#
# **All of it is assembled by code**, like the decision ledger: the same prototype yields the same
# files, and a person can check them against the source. The tool schemas come from the preview's
# own `tools/list` snapshot (runtime/tools-snapshot.mjs) — the web never runs prototype code to
# get them; without a snapshot (never hosted) the tool names are read from `mcp/tools.ts` and the
# schema column says so.
#
# **A project without skill-form prototypes gets nothing** — its package stays byte for byte what
# it was.
from __future__ import annotations

import re
from pathlib import Path

from aipds.proto import demo_notes, skill_runtime, solution_form
from aipds.proto.source import source_entries

_SKILLS = "prototype/skills/"
_TOOLS_TS = "prototype/mcp/tools.ts"

#: Write tools by name or by what their description says.
_WRITE_NAME = re.compile(
    r"^(?:record|write|create|update|add|save|post|put|set|append|delete|remove|log|submit"
    r"|comment|approve|reject|assign|close|upsert)(?:_|$)", re.I)
_WRITE_WORDS = re.compile(r"\((?:write|쓰기)\)|\bwrites?\b|쓴다|기록한다|남긴다", re.I)

#: Input fields that state the recording rule (skill-prototype/references/mock-mcp.md).
_WHERE = re.compile(r"^(?:location|where|target|page|path|ticket|channel|space|folder|place)", re.I)
_WHO = re.compile(r"^(?:author|by|user|owner|actor|writer|reviewer|assignee|operator)", re.I)
_VERSION = re.compile(r"(?:criteria_?version|rule_?version|version)$", re.I)

_TS_TOOL = re.compile(r"registerTool\(\s*[\"'`]([A-Za-z0-9_-]+)[\"'`]")

_T = {
    "ko": {
        "mcp_title": "# 모의 MCP 명세",
        "mcp_lead": ("검증에 쓴 모의 MCP 서버(`{server}`)의 도구 목록입니다. AI-PDS Web이 미리보기의 "
                     "`tools/list` 결과로 조립했습니다. 실제 시스템으로 바꿀 때 채울 접속 대상과 권한은 "
                     "빈칸으로 두었습니다."),
        "no_snapshot": ("> 미리보기를 한 번도 실행하지 않아 스키마 스냅샷이 없습니다. 도구 이름만 "
                        "`mcp/tools.ts`에서 읽었습니다. 미리보기를 실행한 뒤 다시 내려받으면 입력 스키마가 채워집니다."),
        "connect": "## 실제 시스템 연결 (개발팀이 채움)",
        "connect_rows": ("| 항목 | 값 |\n|---|---|\n| 접속 대상 (시스템·엔드포인트) |  |\n"
                         "| 인증 방식 |  |\n| 읽기 권한 |  |\n| 쓰기 권한 |  |\n| 쓰기 승인 절차 |  |"),
        "kind": "구분", "read": "읽기", "write": "쓰기", "description": "설명",
        "inputs": "입력", "field": "필드", "type": "형식", "required": "필수", "yes": "예",
        "output": "출력: 텍스트(JSON 문자열) 한 개. 모양은 `mcp/data/seed.json`과 같은 표본에서 나옵니다.",
        "rules_title": "# 기록 규칙",
        "rules_lead": ("쓰기 도구의 입력에서 옮긴 기록 규칙입니다. 검증 중에 남은 기록은 미리보기의 기록처 "
                       "칸(`{record}`)에서 볼 수 있었습니다."),
        "what": "무엇을", "where": "어디에", "who": "누구 이름으로", "version": "어떤 기준 버전으로",
        "missing": "(입력에 없음 — 정해야 함)",
        "fid_title": "# 검증 환경과 실제 환경의 차이",
        "fid_fixed": [
            "미리보기는 Claude Agent SDK로 실행했습니다. 쓸 수 있는 도구는 `Skill`과 모의 MCP(`mcp__mock__*`)뿐이었고, 셸·파일 읽기/쓰기·웹 검색은 막혀 있었습니다.",
            "skill 안의 스크립트는 실행되지 않았습니다. 계산은 모의 MCP 도구가 했습니다. 실제 도구에서 스크립트를 쓰려면 다시 검증해야 합니다.",
            "reference 파일은 skill이 불릴 때 SKILL.md와 함께 한 번에 전달됐습니다. Claude Code는 필요할 때 파일을 엽니다. 내용은 같지만 읽는 시점이 다릅니다.",
            "첨부 파일은 Claude 앱이 받는 방식대로 넘겼습니다. 이미지·PDF·텍스트 파일은 그대로, Word는 텍스트만 추출해서 넘겼습니다. Excel은 Claude 앱에서 코드 실행을 켜야 받고 코드로 분석하는데, 미리보기에는 코드 실행이 없어 받지 않았습니다(CSV로만 검증). PowerPoint·한글은 Claude 앱도 받지 않습니다.",
            "모의 MCP의 데이터는 생성한 표본이었고, 기록은 `mcp/data/records.json`에 남았습니다. 실제 시스템의 권한, 승인 절차, 동시 수정은 검증하지 않았습니다.",
            "MCP는 표준이라 도구 정의를 그대로 옮길 수 있습니다. 접속 대상과 권한은 `mcp-spec.md`에서 정합니다.",
        ],
        "fid_fixed_no_tools": [
            "미리보기는 Claude Agent SDK로 실행했습니다. 쓸 수 있는 도구는 `Skill`뿐이었고, 셸·파일 읽기/쓰기·웹 검색은 막혀 있었습니다.",
            "PM이 연결할 도구 없이 검증하기로 했습니다. 입력은 모두 사용자가 대화나 첨부로 줬고, 업무 데이터 조회와 기록은 검증하지 않았습니다. 실제 도구에서 데이터를 연결하려면 다시 검증해야 합니다.",
            "skill 안의 스크립트는 실행되지 않았습니다. 실제 도구에서 스크립트를 쓰려면 다시 검증해야 합니다.",
            "reference 파일은 skill이 불릴 때 SKILL.md와 함께 한 번에 전달됐습니다. Claude Code는 필요할 때 파일을 엽니다. 내용은 같지만 읽는 시점이 다릅니다.",
            "첨부 파일은 Claude 앱이 받는 방식대로 넘겼습니다. 이미지·PDF·텍스트 파일은 그대로, Word는 텍스트만 추출해서 넘겼습니다. Excel은 Claude 앱에서 코드 실행을 켜야 받고 코드로 분석하는데, 미리보기에는 코드 실행이 없어 받지 않았습니다(CSV로만 검증). PowerPoint·한글은 Claude 앱도 받지 않습니다.",
        ],
        "calls_title": "## skill 호출 판단",
        "calls_none": ("시연 기록에서 과업별 skill 호출을 판정하지 않았습니다. skill이 맞아도 불리지 않으면 쓸 수 "
                       "없으니, 대상 도구에서 요청마다 skill이 불리는지 확인해야 합니다."),
        "calls_line": ("시연을 지켜본 사람이 판정한 과업 {judged}개 중 {right}개에서 호출이 맞았습니다(불리지 "
                       "않아야 할 요청에 불리지 않은 경우 포함). 같은 하네스가 아닌 대상 도구에서는 다시 확인합니다."),
        "calls_unjudged": "기대 skill을 정했지만 판정하지 않은 과업이 {n}개 있습니다.",
        "calls_wrong": "틀린 호출:",
        "calls_row": "{task} — 기대 {expected} → 실제 {actual}",
        "fid_tools": "## 대상 AI 도구별",
        "fid_none": "PM이 대상 AI 도구를 정하지 않았습니다.",
        "tools": {
            "claude": "Claude (Claude Code, Claude 데스크톱, claude.ai): 같은 하네스라 skill 호출 판단까지 거의 같습니다. skill 폴더 형식이 같아 옮길 필요가 없고, MCP 서버를 연결합니다.",
            "chatgpt": "ChatGPT: skill을 읽는 방식이 달라 근사치입니다. SKILL.md와 reference를 지침·지식으로 옮기고, MCP 연결을 지원하는 방식으로 도구를 붙입니다. skill이 불리는 판단은 다시 확인해야 합니다.",
            "kiro": "Kiro: skill을 읽는 방식이 달라 근사치입니다. SKILL.md를 steering 문서로 옮기고 MCP 서버를 연결합니다. 불리는 시점은 다시 확인해야 합니다.",
            "amazon-quick": "AWS Quick: skill 폴더를 .md나 .zip으로 그대로 올려 가져오므로 형식을 옮길 필요가 없습니다. MCP 서버는 커넥터로 연결합니다(로컬 MCP 서버는 그 PC가 켜져 있을 때만 쓸 수 있습니다). 하네스가 다르니 요청마다 skill이 불리는지 확인합니다.",
            "none": "대상 사용자가 업무에 쓸 수 있는 AI 도구가 없습니다. 도입 계획이 먼저 필요합니다.",
            "unknown": "대상 AI 도구를 모릅니다. 도입할 도구를 정한 뒤 위 차이를 다시 확인합니다.",
        },
    },
    "en": {
        "mcp_title": "# Mock MCP specification",
        "mcp_lead": ("The tools of the mock MCP server (`{server}`) used in validation, assembled by "
                     "AI-PDS Web from the preview's `tools/list`. Where to connect and with which "
                     "permissions are left blank for the switch to the real system."),
        "no_snapshot": ("> The preview never ran, so there is no schema snapshot; only the tool names "
                        "were read from `mcp/tools.ts`. Run the preview and download again to fill in "
                        "the input schemas."),
        "connect": "## Connecting the real system (filled in by the team)",
        "connect_rows": ("| Item | Value |\n|---|---|\n| Target (system, endpoint) |  |\n"
                         "| Authentication |  |\n| Read permission |  |\n| Write permission |  |\n"
                         "| Approval for writes |  |"),
        "kind": "Kind", "read": "read", "write": "write", "description": "Description",
        "inputs": "Input", "field": "Field", "type": "Type", "required": "Required", "yes": "yes",
        "output": "Output: one text item (a JSON string), shaped by the samples in `mcp/data/seed.json`.",
        "rules_title": "# Recording rules",
        "rules_lead": ("Recording rules taken from the write tools' inputs. During validation the records "
                       "were visible in the preview's system-of-record pane (`{record}`)."),
        "what": "What", "where": "Where", "who": "Under whose name", "version": "Criteria version",
        "missing": "(not in the input — to be decided)",
        "fid_title": "# How validation differs from the real environment",
        "fid_fixed": [
            "The preview ran on the Claude Agent SDK with only `Skill` and the mock MCP (`mcp__mock__*`) available; shell, file reads and writes and web search were blocked.",
            "Scripts inside skills did not run; calculations were done by mock MCP tools. Using scripts in the real tool needs validating again.",
            "Reference files were handed over together with SKILL.md when the skill was invoked. Claude Code opens them when needed: same content, different timing.",
            "Attached files were passed the way the Claude apps take them: images, PDFs and text files as they are, Word as its extracted text. Excel needs code execution in the Claude apps and is analysed with code; the preview has none, so Excel was not accepted (validated through CSV only). The Claude apps do not take PowerPoint or HWP either.",
            "The mock MCP's data were generated samples, and records went to `mcp/data/records.json`. Real permissions, approval steps and concurrent edits were not validated.",
            "MCP is a standard, so the tool definitions carry over as they are; where to connect and with which permissions is set in `mcp-spec.md`.",
        ],
        "fid_fixed_no_tools": [
            "The preview ran on the Claude Agent SDK with only `Skill` available; shell, file reads and writes and web search were blocked.",
            "The PM decided to validate with no tool connection: every input came from the user in chat or as an attachment, and looking up or recording work data was not validated. Connecting data in the real tool needs validating again.",
            "Scripts inside skills did not run. Using scripts in the real tool needs validating again.",
            "Reference files were handed over together with SKILL.md when the skill was invoked. Claude Code opens them when needed: same content, different timing.",
            "Attached files were passed the way the Claude apps take them: images, PDFs and text files as they are, Word as its extracted text. Excel needs code execution in the Claude apps and is analysed with code; the preview has none, so Excel was not accepted (validated through CSV only). The Claude apps do not take PowerPoint or HWP either.",
        ],
        "calls_title": "## Skill invocation",
        "calls_none": ("No demo record judged, task by task, whether the right skill was invoked. A right "
                       "skill that is never invoked is unusable, so check in the target tool that each "
                       "request invokes it."),
        "calls_line": ("Of {judged} tasks judged by the person who watched the demo, the call was right in "
                       "{right} (including off-scope requests that invoked no skill). Check again in target "
                       "tools that are not the same harness."),
        "calls_unjudged": "{n} task(s) had an expected skill but were not judged.",
        "calls_wrong": "Wrong calls:",
        "calls_row": "{task} — expected {expected} → actual {actual}",
        "fid_tools": "## By target AI tool",
        "fid_none": "The PM named no target AI tool.",
        "tools": {
            "claude": "Claude (Claude Code, Claude desktop, claude.ai): the same harness, so even the decision to invoke a skill is almost the same. The skill folder format is the same, so nothing needs converting; connect the MCP server.",
            "chatgpt": "ChatGPT: reads skills differently, so this is an approximation. Move SKILL.md and the references into instructions and knowledge, and attach the tools through its MCP support. Check again when the skill is used.",
            "kiro": "Kiro: reads skills differently, so this is an approximation. Move SKILL.md into a steering document and connect the MCP server. Check again when it is applied.",
            "amazon-quick": "AWS Quick: upload the skill folder as it is, as .md or .zip, so nothing needs converting. Connect the MCP server as a connector (a local MCP server is usable only while its machine is running). The harness differs, so check that each request invokes the skill.",
            "none": "The target users have no AI tool at work; a rollout plan comes first.",
            "unknown": "The target AI tool is unknown; check the differences above once the tool is chosen.",
        },
    },
}


def _lab(language: str) -> dict:
    return _T.get(language, _T["ko"])


def _cell(text: object) -> str:
    return " ".join(str(text).replace("|", "\\|").split())


def is_write(tool: dict) -> bool:
    ann = tool.get("annotations") or {}
    if ann.get("readOnlyHint") is True:
        return False
    if ann.get("destructiveHint") is True or ann.get("readOnlyHint") is False:
        return True
    return bool(_WRITE_NAME.match(str(tool.get("name", "")))
                or _WRITE_WORDS.search(str(tool.get("description", ""))))


def _fields(tool: dict) -> list[tuple[str, str, bool, str]]:
    schema = tool.get("inputSchema") or {}
    props = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    out = []
    for name, spec in props.items():
        spec = spec if isinstance(spec, dict) else {}
        kind = spec.get("type") or ("enum" if "enum" in spec else "")
        if "enum" in spec:
            kind = f"{kind} ({' / '.join(map(str, spec['enum']))})" if kind != "enum" else \
                " / ".join(map(str, spec["enum"]))
        out.append((name, str(kind), name in required, str(spec.get("description", ""))))
    return out


def mcp_spec(snapshot: dict | None, tools_ts: str | None, language: str) -> str:
    lab = _lab(language)
    server = (snapshot or {}).get("server", "mock")
    parts = [lab["mcp_title"], "", lab["mcp_lead"].replace("{server}", server), ""]
    tools = (snapshot or {}).get("tools") if snapshot else None
    if not tools:
        parts += [lab["no_snapshot"], ""]
        tools = [{"name": n} for n in _TS_TOOL.findall(tools_ts or "")]
    for tool in tools:
        kind = lab["write"] if is_write(tool) else lab["read"]
        parts += [f"## `{tool.get('name', '')}` ({kind})", ""]
        if tool.get("description"):
            parts += [f"{lab['description']}: {tool['description']}", ""]
        fields = _fields(tool)
        if fields:
            parts += [f"**{lab['inputs']}**", "",
                      f"| {lab['field']} | {lab['type']} | {lab['required']} | {lab['description']} |",
                      "|---|---|---|---|"]
            parts += [f"| `{n}` | {_cell(k)} | {lab['yes'] if r else ''} | {_cell(d)} |"
                      for n, k, r, d in fields]
            parts.append("")
        parts += [lab["output"], ""]
    parts += [lab["connect"], "", lab["connect_rows"], ""]
    return "\n".join(parts)


def record_rules(snapshot: dict | None, record_name: str, language: str) -> str:
    lab = _lab(language)
    parts = [lab["rules_title"], "", lab["rules_lead"].replace("{record}", record_name or "-"), ""]
    writes = [t for t in ((snapshot or {}).get("tools") or []) if is_write(t)]
    if not writes:
        parts += [lab["missing"], ""]
    for tool in writes:
        fields = _fields(tool)
        def pick(rx):
            return [f"`{n}`" + (f" — {d}" if d else "") for n, _, _, d in fields if rx.search(n)]
        where, who, version = pick(_WHERE), pick(_WHO), pick(_VERSION)
        taken = {n for n, _, _, _ in fields if _WHERE.search(n) or _WHO.search(n) or _VERSION.search(n)}
        what = [f"`{n}`" + (f" — {d}" if d else "") for n, _, _, d in fields if n not in taken]
        parts += [f"## `{tool.get('name', '')}`", ""]
        if tool.get("description"):
            parts += [str(tool["description"]), ""]
        for label, items in ((lab["what"], what), (lab["where"], where), (lab["who"], who),
                             (lab["version"], version)):
            parts.append(f"- **{label}**: " + ("; ".join(items) if items else lab["missing"]))
        parts.append("")
    return "\n".join(parts)


def fidelity(target_tools: list[str], language: str, *, tools: bool = True,
             calls: "demo_notes.SkillCallTally | None" = None) -> str:
    """`tools`: the prototype has a mock MCP (False: validated with no tool connection).
    `calls`: the skill calls judged in its demo records (demo_notes.tally_skill_calls)."""
    lab = _lab(language)
    parts = [lab["fid_title"], ""]
    parts += [f"- {line}" for line in lab["fid_fixed" if tools else "fid_fixed_no_tools"]]
    parts += ["", lab["calls_title"], ""]
    if calls is None or (calls.judged == 0 and calls.unjudged == 0):
        parts.append(lab["calls_none"])
    else:
        parts.append(lab["calls_line"].replace("{judged}", str(calls.judged))
                     .replace("{right}", str(calls.right)))
        if calls.unjudged:
            parts += ["", lab["calls_unjudged"].replace("{n}", str(calls.unjudged))]
        if calls.wrong:
            parts += ["", lab["calls_wrong"], ""]
            parts += ["- " + lab["calls_row"].replace("{task}", _cell(task))
                      .replace("{expected}", _cell(exp)).replace("{actual}", _cell(act))
                      for task, exp, act in calls.wrong]
    parts += ["", lab["fid_tools"], ""]
    if not target_tools:
        parts.append(lab["fid_none"])
    parts += [f"- {lab['tools'][t]}" for t in target_tools if t in lab["tools"]]
    return "\n".join(parts) + "\n"


async def bundle(s3, slug: str, build_dir: Path, decision: solution_form.SolutionForm,
                 language: str) -> dict[str, bytes]:
    """One skill-form prototype's files, by their path inside its bundle folder."""
    entries = dict(await source_entries(build_dir=build_dir, s3=s3, slug=slug))
    out: dict[str, bytes] = {}
    for rel, data in sorted(entries.items()):
        if rel.startswith(_SKILLS):
            out["skill/" + rel[len(_SKILLS):]] = data
    tools_ts = entries.get(_TOOLS_TS)
    snapshot = await skill_runtime.tools_snapshot(s3, slug, build_dir / "prototype")
    # What was built decides, not the decision alone: a prototype with a mock MCP gets its spec
    # even if it was meant to have none, and one without gets no empty spec.
    tools = tools_ts is not None or bool((snapshot or {}).get("tools"))
    if tools:
        out["mcp-spec.md"] = mcp_spec(snapshot, tools_ts.decode("utf-8", "replace") if tools_ts else None,
                                      language).encode()
    if decision.form == "ai-tool-with-system":
        out["record-rules.md"] = record_rules(snapshot, decision.record_name, language).encode()
    calls = demo_notes.tally_skill_calls(await demo_notes.load(s3, slug), language)
    out["fidelity.md"] = fidelity(list(decision.target_tools), language, tools=tools,
                                  calls=calls).encode()
    return out


async def skill_forms(s3, slugs: list[str]) -> dict[str, tuple[str, solution_form.SolutionForm]]:
    """Spec slug → (the id that stands for it, its decision) for the specs decided as a skill form.
    Each spec is represented by its adopted variant (proto/variants.py); the base itself when
    there are no variants or none was adopted. Reads only the decisions, not the sources."""
    from aipds.proto import variants
    chosen = {slug: await variants.adopted_of(s3, slug) for slug in slugs}
    decided = await solution_form.load_many(s3, list(chosen.values()))
    return {slug: (vid, decided[vid]) for slug, vid in sorted(chosen.items())
            if vid in decided and decided[vid].form in solution_form.SKILL_FORMS}


def folders(skill: dict) -> list[str]:
    """Zip-relative folder of each skill-form bundle: the package root ("") for one prototype,
    `<slug>/` each for several. Empty for none. The start prompt, project rules and README point
    at these (handoff/package.py)."""
    return [""] if len(skill) == 1 else [f"{slug}/" for slug in skill]


async def archive_entries(s3, slugs: list[str], proto_root: Path, pid: str,
                          language: str) -> dict[str, bytes]:
    """Zip-relative path → bytes for every skill-form prototype of the project. One prototype puts
    its files at the package root; several put each under its own folder. Empty for none."""
    skill = await skill_forms(s3, slugs)
    out: dict[str, bytes] = {}
    for (slug, (vid, decision)), prefix in zip(skill.items(), folders(skill)):
        files = await bundle(s3, vid, proto_root / pid / vid, decision, language)
        out.update({prefix + rel: data for rel, data in files.items()})
    return out
