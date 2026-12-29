"""Verify macOS launchd plist generation and locked token-file runner."""
import fcntl
import importlib.util
import json
import os
import plistlib
import sys
from pathlib import Path

import pytest


def _load_schedule_module():
    path = Path(__file__).resolve().parent.parent / "scripts" / "macos_schedule.py"
    spec = importlib.util.spec_from_file_location("macos_schedule", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


schedule = _load_schedule_module()


def _write_token(path: Path, value: str = "hf_test_token_value\n", mode: int = 0o600) -> Path:
    path.write_text(value, encoding="utf-8")
    os.chmod(path, mode)
    return path


def test_plist_renders_hourly_launch_agent_without_run_at_load(tmp_path):
    """Generated launchd plist schedules hourly runs at minute 17 without RunAtLoad."""
    out = tmp_path / "com.edital-aberto.collect.plist"
    code = schedule.main([
        "plist",
        "--python", str(tmp_path / "venv/bin/python"),
        "--script", str(tmp_path / "macos_schedule.py"),
        "--store", "hf:example",
        "--token-file", str(tmp_path / "hf-token"),
        "--lock-file", str(tmp_path / "collect.lock"),
        "--log-dir", str(tmp_path / "logs"),
        "--tessdata", str(tmp_path / "tessdata"),
        "--output", str(out),
    ])
    assert code == 0
    parsed = plistlib.loads(out.read_bytes())
    assert parsed["Label"] == "com.edital-aberto.collect"
    assert parsed["StartCalendarInterval"] == {"Minute": 17}
    assert parsed["RunAtLoad"] is False
    assert "/opt/homebrew/bin" in parsed["EnvironmentVariables"]["PATH"].split(":")
    assert parsed["StandardOutPath"] == str(tmp_path / "logs/stdout.log")
    assert parsed["StandardErrorPath"] == str(tmp_path / "logs/stderr.log")
    assert parsed["ProgramArguments"] == [
        str(tmp_path / "venv/bin/python"),
        str(tmp_path / "macos_schedule.py"),
        "run",
        "--store", "hf:example",
        "--token-file", str(tmp_path / "hf-token"),
        "--lock-file", str(tmp_path / "collect.lock"),
        "--tessdata", str(tmp_path / "tessdata"),
    ]


def test_run_rejects_group_or_world_readable_token_file(tmp_path):
    """Runner refuses a token file readable by group or others."""
    token = _write_token(tmp_path / "hf-token", mode=0o644)
    with pytest.raises(PermissionError):
        schedule.run_once(
            store="hf:example",
            token_file=token,
            lock_file=tmp_path / "collect.lock",
        )


def test_run_injects_token_only_via_env_and_cleans_temp_work(tmp_path, monkeypatch):
    """Runner passes HF_TOKEN only in child env, never argv, and removes temp work."""
    token = _write_token(tmp_path / "hf-token", value="hf_secret_123\n")
    work_root = tmp_path / "work"
    seen = {}

    class Result:
        returncode = 0

    def fake_run(cmd, env, check):
        seen["cmd"] = cmd
        seen["env"] = env
        seen["work_exists_during_run"] = Path(cmd[3]).is_dir()
        seen["work_path"] = Path(cmd[3])
        return Result()

    monkeypatch.setattr(schedule.subprocess, "run", fake_run)
    code = schedule.run_once(
        store="hf:example",
        token_file=token,
        lock_file=tmp_path / "collect.lock",
        python=Path(sys.executable),
        tessdata=tmp_path / "tessdata",
        seconds=120,
        work_root=work_root,
    )
    assert code == 0
    assert seen["cmd"][:3] == [sys.executable, "-m", "edital_aberto.daily"]
    assert seen["cmd"][4:] == ["--store", "hf:example", "--seconds", "120"]
    assert "hf_secret_123" not in " ".join(seen["cmd"])
    assert seen["env"]["HF_TOKEN"] == "hf_secret_123"
    assert seen["env"]["TESSDATA_PREFIX"] == str(tmp_path / "tessdata")
    assert seen["work_exists_during_run"] is True
    assert not seen["work_path"].exists()


def test_run_skips_when_lock_is_already_held(tmp_path, monkeypatch, capsys):
    """Runner exits 0 without starting a second collector when the lock is held."""
    token = _write_token(tmp_path / "hf-token")
    lock_file = tmp_path / "collect.lock"
    called = False

    def fail_if_called(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("collector must not start while lock is held")

    monkeypatch.setattr(schedule.subprocess, "run", fail_if_called)
    with lock_file.open("a+", encoding="utf-8") as held:
        fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        code = schedule.run_once(
            store="hf:example",
            token_file=token,
            lock_file=lock_file,
        )
    assert code == 0
    assert called is False
    assert json.loads(capsys.readouterr().out) == {"skipped": "already running"}
