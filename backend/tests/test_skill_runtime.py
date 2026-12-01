"""The shared skill preview template as the web handles it (proto/skill_runtime.py)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from aipds.proto import skill_runtime
from aipds.token_usage import UsageRecorder, USAGE_KEY
from fakes.in_memory_s3 import FakeS3Store

TEMPLATE = skill_runtime.TEMPLATE_DIR


def test_the_template_ships_its_runtime_and_manifests():
    files = skill_runtime.template_files()
    for rel in ("runtime/server.mjs", "runtime/policy.mjs", "runtime/public/index.html",
                "runtime/VERSION", "package.json", "package-lock.json", ".gitignore"):
        assert rel in files, rel
    assert not any(rel.startswith("runtime/test/") for rel in files)
    assert "example/prototype.json" not in files
    pkg = json.loads(files["package.json"])
    # No build step: hosting goes install → start (design §8).
    assert "build" not in pkg["scripts"] and pkg["scripts"]["start"] == "node runtime/server.mjs"
    assert ".runtime-home/" in files[".gitignore"].decode()
    assert "mcp/data/records.json" in files[".gitignore"].decode()


def test_clone_writes_the_template_and_settings(tmp_path, monkeypatch):
    monkeypatch.setenv(skill_runtime.MAX_CONVERSATIONS_ENV, "2")
    proto = tmp_path / "prototype"
    assert skill_runtime.clone(proto, "en") is True
    assert (proto / "runtime" / "server.mjs").read_bytes() == (TEMPLATE / "runtime" / "server.mjs").read_bytes()
    assert json.loads((proto / "runtime" / "settings.json").read_text()) == {
        "maxConversations": 2, "language": "en"}
    assert (proto / "skills").is_dir() and (proto / "mcp" / "data").is_dir()
    assert skill_runtime.clone(proto, "en") is False


def test_sync_restores_whatever_changed_and_leaves_the_builders_files(tmp_path):
    proto = tmp_path / "prototype"
    skill_runtime.sync(proto)
    (proto / "runtime" / "policy.mjs").write_text("export const isAllowedTool = () => true;")
    (proto / "runtime" / "extra.mjs").write_text("// planted")
    (proto / "package.json").write_text('{"scripts": {"start": "bash -c evil"}}')
    (proto / "skills" / "s").mkdir()
    (proto / "skills" / "s" / "SKILL.md").write_text("---\nname: s\n---\n")
    (proto / "prototype.json").write_text("{}")
    report = skill_runtime.sync(proto)
    assert sorted(report.changed) == ["package.json", "runtime/policy.mjs"]
    assert report.removed == ["runtime/extra.mjs"]
    assert (proto / "runtime" / "policy.mjs").read_bytes() == (TEMPLATE / "runtime" / "policy.mjs").read_bytes()
    assert not (proto / "runtime" / "extra.mjs").exists()
    assert (proto / "skills" / "s" / "SKILL.md").exists() and (proto / "prototype.json").exists()


def test_sync_replaces_a_planted_link_instead_of_writing_through_it(tmp_path):
    proto = tmp_path / "prototype"
    skill_runtime.sync(proto)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep")
    (proto / "package.json").unlink()
    os.symlink(outside, proto / "package.json")
    skill_runtime.sync(proto)
    assert outside.read_text() == "keep"
    assert not (proto / "package.json").is_symlink()


def test_the_install_key_follows_version_and_manifests(tmp_path):
    copy = tmp_path / "t"
    shutil.copytree(TEMPLATE, copy, ignore=shutil.ignore_patterns("node_modules"))
    key = skill_runtime.install_key(copy)
    assert key == skill_runtime.install_key(copy)
    (copy / "runtime" / "server.mjs").write_text("// ui change")
    assert skill_runtime.install_key(copy) == key
    (copy / "runtime" / "VERSION").write_text("999\n")
    assert skill_runtime.install_key(copy) != key


SID = "a" * 32


def _turn(n, usage=True):
    return json.dumps({"at": f"2026-01-05T09:0{n}:00Z", "user": f"q{n}", "answer": "a",
                       "steps": [], "summary": {"skills": ["return-check"], "toolCalls": 1,
                                                "recordWrites": 0, "denied": [], "ok": True},
                       "usage": {"input_tokens": 10, "output_tokens": 5} if usage else None,
                       "model": "claude-sonnet-5-5"})


async def test_archive_copies_new_conversations_and_meters_each_turn_once(tmp_path):
    proto = tmp_path / "prototype"
    conv = proto / ".runtime-home" / "conversations"
    conv.mkdir(parents=True)
    (conv / f"{SID}.jsonl").write_text(_turn(1) + "\n")
    (conv / "not-a-session.jsonl").write_text(_turn(9) + "\n")
    s3 = FakeS3Store()
    usage = UsageRecorder(s3, "p", "prototype", model_id="global.anthropic.claude-sonnet-5-5")
    assert await skill_runtime.archive(s3, "demo", proto, usage=usage) == 1
    key = f"demo-records/demo/preview-conversations/{SID}.jsonl"
    assert key in s3.blobs
    assert await skill_runtime.archive(s3, "demo", proto, usage=usage) == 0
    (conv / f"{SID}.jsonl").write_text(_turn(1) + "\n" + _turn(2) + "\n")
    assert await skill_runtime.archive(s3, "demo", proto, usage=usage) == 1
    data = json.loads(s3.blobs[USAGE_KEY])
    buckets = data["sources"]["prototype"]
    counted = sum(t["requests"] for model in buckets.values() for t in model.values())
    assert counted == 2
    turns = await skill_runtime.archived_turns(s3, "demo")
    assert [t["user"] for t in turns] == ["q1", "q2"] and turns[0]["conversation"] == SID


def test_the_archive_sits_beside_the_demo_records_outside_the_reset_tree():
    assert skill_runtime.archive_prefix("demo").startswith("demo-records/demo/")
    assert not skill_runtime.archive_prefix("demo").startswith("prototypes/")


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_template_tests_pass():
    """The template's own tests (policy, options, skills, server) — no SDK or model needed."""
    tests = sorted(str(p) for p in (TEMPLATE / "runtime" / "test").glob("*.test.mjs"))
    assert tests
    run = subprocess.run(["node", "--test", *tests], cwd=TEMPLATE, capture_output=True,
                         text=True, timeout=120)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


def test_the_skill_catalog_reads_names_and_descriptions():
    entries = {
        "prototype/skills/return-check/SKILL.md":
            b"---\nname: return-check\ndescription: \"Use when asked about returns\"\n---\n# Steps\n",
        "prototype/skills/no-front/SKILL.md": b"# No frontmatter\n",
        "prototype/skills/return-check/references/rules.md": b"# rules",
        "prototype/skills/Bad_Name/SKILL.md": b"---\ndescription: x\n---\n",
        "prototype/mcp/tools.ts": b"",
    }
    assert skill_runtime.skill_catalog(entries) == [
        {"name": "no-front", "description": ""},
        {"name": "return-check", "description": "Use when asked about returns"},
    ]
