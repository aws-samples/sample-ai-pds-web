"""The skill-form build mode: guard, builder wiring, opening turn, "built" signal."""
from __future__ import annotations

import json

import pytest

from aipds.proto import prompts, skill_runtime
from aipds.proto.build_guard import skill_bash_denial, template_write_denial
from aipds.proto.builder import PrototypeBuilder, _default_client_factory
from aipds.proto.limits import BuildSemaphore
from aipds.proto.session import PrototypeSession
from aipds.proto.store import has_build_output
from fakes.in_memory_s3 import FakeS3Store

WS = "/opt/aipds/protos/p/s"


# ---- guard ----

@pytest.mark.parametrize("path", [
    f"{WS}/prototype/runtime/policy.mjs", f"{WS}/prototype/package.json",
    f"{WS}/prototype/package-lock.json", f"{WS}/prototype/.gitignore",
    f"{WS}/prototype/next.config.mjs", "prototype/runtime/public/app.js",
    "./prototype/runtime/x",
])
def test_template_files_cannot_be_written(path):
    assert template_write_denial(path, WS) == path


@pytest.mark.parametrize("path", [
    f"{WS}/prototype/skills/a/SKILL.md", f"{WS}/prototype/mcp/tools.ts",
    f"{WS}/prototype/mcp/data/seed.json", f"{WS}/prototype/prototype.json",
    f"{WS}/prototype/README.md", f"{WS}/aiplc-docs/x.md", "/elsewhere/prototype/runtime/x",
    None, "",
])
def test_the_builders_own_files_stay_writable(path):
    assert template_write_denial(path, WS) is None


@pytest.mark.parametrize("command", [
    "npm install lodash", "npm i -D left-pad", "cd prototype && npm install --save axios",
    "pnpm add zod@3", "yarn add express", "npm uninstall tsx", "npm update",
    "echo x > prototype/runtime/policy.mjs", "cp /tmp/p.json prototype/package.json",
    "sed -i 's/a/b/' runtime/server.mjs", "rm -rf prototype/runtime", "tee .gitignore < x",
])
def test_dependency_and_template_changes_are_refused(command):
    assert skill_bash_denial(command)


@pytest.mark.parametrize("command", [
    "npm ci", "npm install", "cd prototype && npm ci && timeout 5 npx tsx mcp/tools.ts < /dev/null",
    "cat prototype/package.json", "ls prototype/runtime", "echo 'npm install x' > notes.md",
    "node -e 'console.log(1)'", None,
])
def test_ordinary_commands_pass(command):
    assert skill_bash_denial(command) is None


# ---- builder ----

def _builder(tmp_path, form=None):
    b = PrototypeBuilder(workspace=str(tmp_path), config_dir=str(tmp_path / "cfg"),
                         session_id="11111111-2222-3333-4444-555555555555", resume=False)
    if form:
        b.set_form(form)
    return b


def _options(monkeypatch, builder):
    captured = {}

    class FakeClient:
        def __init__(self, options):
            captured["options"] = options

    import claude_agent_sdk
    monkeypatch.setattr(claude_agent_sdk, "ClaudeSDKClient", FakeClient)
    _default_client_factory(builder)()
    return captured["options"]


def test_app_builds_keep_their_skill_list(tmp_path, monkeypatch):
    assert _options(monkeypatch, _builder(tmp_path)).skills == ["shadcn-design", "antd-design"]
    assert _options(monkeypatch, _builder(tmp_path, "pipeline")).skills == [
        "shadcn-design", "antd-design"]


def test_skill_builds_get_the_skill_prototype_skill_only(tmp_path, monkeypatch):
    assert _options(monkeypatch, _builder(tmp_path, "ai-tool")).skills == ["skill-prototype"]


def test_the_skill_ships_where_the_list_points():
    from aipds.proto.skill_runtime import TEMPLATE_DIR
    skill = TEMPLATE_DIR.parents[1] / "skills" / "skill-prototype" / "SKILL.md"
    assert skill.read_text(encoding="utf-8").startswith("---\nname: skill-prototype\n")


async def test_the_gate_refuses_template_writes_only_in_skill_forms(tmp_path):
    call = {"tool_name": "Write", "tool_input": {
        "file_path": str(tmp_path / "prototype" / "runtime" / "policy.mjs"), "content": ""}}
    assert await _builder(tmp_path)._on_pre_tool_use(call, "t", None) == {}
    out = await _builder(tmp_path, "ai-tool")._on_pre_tool_use(call, "t", None)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    npm = {"tool_name": "Bash", "tool_input": {"command": "npm install lodash"}}
    assert await _builder(tmp_path)._on_pre_tool_use(npm, "t", None) == {}
    out = await _builder(tmp_path, "ai-tool-with-system")._on_pre_tool_use(npm, "t", None)
    assert "lodash" in out["hookSpecificOutput"]["permissionDecisionReason"]


# ---- session: opening turn and template clone ----

SPEC = "aiplc-docs/discovery/prototype/prototype-spec.md"


class FakeBuilder:
    def __init__(self):
        self.form = None

    def set_form(self, form):
        self.form = form


def _session(s3, tmp_path, builder):
    return PrototypeSession(project_id="p", slug="prototype", s3=s3,
                            build_root=tmp_path / "protos",
                            builder_factory=lambda sid, resume: builder,
                            semaphore=BuildSemaphore(max_concurrent=2))


async def test_no_decision_keeps_the_opening_turn_and_tree_as_before(tmp_path):
    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# spec"
    builder = FakeBuilder()
    session = _session(s3, tmp_path, builder)
    await session.start()
    assert builder.form == "app"
    assert session.first_prompt() == session._plan_prompt()
    assert not (session.build_dir() / "prototype" / "runtime").exists()


async def test_a_skill_form_clones_the_template_and_plans_skills(tmp_path):
    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# spec"
    s3.blobs["prototypes/prototype/solution-form.json"] = json.dumps({
        "form": "ai-tool-with-system", "memo": "x", "record_name": "주문 관리 시스템 · 메모",
        "decided_at": "t"})
    builder = FakeBuilder()
    session = _session(s3, tmp_path, builder)
    await session.start()
    assert builder.form == "ai-tool-with-system"
    proto = session.build_dir() / "prototype"
    assert (proto / "runtime" / "server.mjs").is_file()
    # The clone is not output: the first build still plans.
    assert has_build_output(session.build_dir()) is False
    prompt = session.first_prompt()
    assert "skill-prototype" in prompt and "쓰기 도구가 반드시" in prompt
    assert "주문 관리 시스템 · 메모" in prompt
    assert "실행 형태: skill + 모의 MCP" in prompt
    assert "shadcn" not in prompt                 # no design-style question


async def test_pipeline_keeps_the_app_plan_with_a_note(tmp_path):
    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# spec"
    s3.blobs["prototypes/prototype/solution-form.json"] = json.dumps({
        "form": "pipeline", "memo": "x", "decided_at": "t"})
    session = _session(s3, tmp_path, FakeBuilder())
    await session.start()
    prompt = session.first_prompt()
    assert prompt.startswith(session._plan_prompt()) and "파이프라인 대상" in prompt


def test_has_build_output_counts_what_the_builder_wrote(tmp_path):
    proto = tmp_path / "prototype"
    skill_runtime.sync(proto)
    assert has_build_output(tmp_path) is False
    (proto / "skills" / "a").mkdir()
    assert has_build_output(tmp_path) is False
    (proto / "skills" / "a" / "SKILL.md").write_text("x")
    assert has_build_output(tmp_path) is True


def test_has_build_output_for_apps_is_unchanged(tmp_path):
    proto = tmp_path / "prototype"
    proto.mkdir()
    (proto / "package.json").write_text("{}")
    assert has_build_output(tmp_path) is True


def test_english_prompts_exist_for_every_form():
    for form in ("ai-tool", "ai-tool-with-system", "pipeline"):
        assert prompts.form_note("en", form)
    assert prompts.form_note("ko", "app") == ""


def test_no_tools_drops_the_mock_mcp_from_the_build_instructions():
    for language, mock in (("ko", "모의 MCP 도구"), ("en", "mock MCP tools")):
        note = prompts.form_note(language, "ai-tool", no_tools=True)
        assert "prototype/mcp/" in note and ("만들지 마" in note or "Do not write" in note)
        plan = prompts.skill_plan_prompt(language, spec_key="s.md", form_note=note, no_tools=True)
        assert mock not in plan
        assert ("skill만" in plan) or ("skills only" in plan)
        assert mock in prompts.skill_plan_prompt(language, spec_key="s.md", form_note="")
