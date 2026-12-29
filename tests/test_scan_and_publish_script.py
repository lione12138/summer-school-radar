from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


SCRIPT = Path(__file__).parents[1] / "scripts" / "scan_and_publish.ps1"
REGISTER_SCRIPT = Path(__file__).parents[1] / "scripts" / "register_task.ps1"
GITIGNORE = Path(__file__).parents[1] / ".gitignore"


def test_scheduled_scan_retries_git_and_recovers_pending_publish() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert "function Run-WithRetry" in source
    assert "function Configure-GitNetworkProxy" in source
    assert "GIT_CONFIG_COUNT" in source
    assert "Publish-PendingAutomationCommit" in source
    assert "Save-PendingAutomationCommit" in source
    assert "Test-AutomationGeneratedPath" in source
    assert "BRAVE_SEARCH_API_KEY" in source
    assert "search_healthcheck --provider brave --strict" in source
    assert (source.index("search_healthcheck --provider brave --strict")
            < source.index("--brave-quota")
            < source.index("import sentence_transformers")
            < source.index("ai_healthcheck --provider deepseek --strict")
            < source.index("research_school_radar.cli scan"))
    assert "function Test-MissedScheduledFullScan" in source
    assert "A scheduled source scan was missed" in source


def test_generated_record_audit_reports_cannot_lock_the_scheduled_scan() -> None:
    ignored = GITIGNORE.read_text(encoding="utf-8")

    assert "reports/*.record-audit.json" in ignored
    assert "reports/*.record-audit.md" in ignored


def test_scheduled_task_is_allowed_to_run_on_battery() -> None:
    source = REGISTER_SCRIPT.read_text(encoding="utf-8")

    assert "-AllowStartIfOnBatteries" in source
    assert "-DontStopIfGoingOnBatteries" in source
    assert "-RestartCount 3" in source
    assert "-RestartInterval (New-TimeSpan -Minutes 15)" in source
    assert "-WindowStyle Hidden" in source


@pytest.mark.skipif(os.name != "nt", reason="The production automation is a Windows PowerShell script")
def test_only_healthy_production_manifests_cover_the_scheduled_date(tmp_path):
    # Isolate the date predicate from the script's Git and network commands.
    source = SCRIPT.read_text(encoding="utf-8")
    function = source[source.index("function Test-MissedScheduledFullScan"):source.index("# Native tools")]
    script = tmp_path / "check.ps1"
    script.write_text(function + """
$days = @([DayOfWeek]::Monday, [DayOfWeek]::Wednesday, [DayOfWeek]::Friday)
foreach ($now in @("2026-12-28", "2026-12-29", "2026-12-30")) {
    foreach ($name in 0..9) {
        Test-MissedScheduledFullScan -ManifestPath "$name.json" -ScheduledDays $days -Now ([datetime]$now)
    }
}
""", encoding="utf-8-sig")
    monday = {"mode": "full", "healthy": True, "generated": "2026-12-28"}
    for index, change in enumerate((
        {}, {"generated": "2026-12-27"}, {"generated": "2027-01-01"}, {"mode": "quota_audit"},
        {"mode": "status-refresh"}, {"healthy": False}, {"healthy": "true"}, {"published": False},
    )):
        (tmp_path / f"{index}.json").write_text(json.dumps({**monday, **change}))
    (tmp_path / "8.json").write_text("{")
    # File 9 is missing. Monday's healthy scan also covers Tuesday, then
    # Wednesday must collect again regardless of Monday's success.
    result = _run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)], cwd=tmp_path)
    assert result.stdout.splitlines() == (["False"] + ["True"] * 9) * 2 + ["True"] * 10


@pytest.mark.skipif(os.name != "nt", reason="The production automation is a Windows PowerShell script")
def test_status_refresh_queues_commit_until_git_remote_recovers(tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    repo = tmp_path / "repo"
    fake_bin = tmp_path / "bin"
    repo.mkdir()
    fake_bin.mkdir()
    (repo / "scripts").mkdir()
    (repo / "data").mkdir()
    shutil.copy2(SCRIPT, repo / "scripts" / SCRIPT.name)
    (repo / ".gitignore").write_text("logs/\nsite/\n", encoding="utf-8")
    (repo / "data" / "latest_candidates.json").write_text("{}\n", encoding="utf-8")
    (repo / "data" / "latest_sources.json").write_text("{}\n", encoding="utf-8")
    (repo / "data" / "latest_scan_manifest.json").write_text("{}\n", encoding="utf-8")
    (repo / "data" / "review_queue.json").write_text(
        '{"state":"old"}\n', encoding="utf-8"
    )
    (fake_bin / "python.cmd").write_text(
        "@echo off\r\n"
        "if not exist site mkdir site\r\n"
        "copy /y data\\latest_candidates.json site\\candidates.json >nul\r\n"
        "powershell -NoProfile -Command \"Set-Content -LiteralPath "
        "'data/review_queue.json' -Value '{\\\"state\\\":\\\"new\\\"}'\"\r\n"
        "exit /b 0\r\n",
        encoding="ascii",
    )

    _run(["git", "init", "--bare", str(remote)], cwd=tmp_path)
    _run(["git", "init", "-b", "main"], cwd=repo)
    _run(["git", "config", "user.name", "Summa Test"], cwd=repo)
    _run(["git", "config", "user.email", "summa-test@example.invalid"], cwd=repo)
    _run(["git", "add", "."], cwd=repo)
    _run(["git", "commit", "-m", "Initial snapshot"], cwd=repo)
    _run(["git", "remote", "add", "origin", str(remote)], cwd=repo)
    _run(["git", "push", "-u", "origin", "main"], cwd=repo)
    initial_head = _run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()

    missing_remote = tmp_path / "missing.git"
    _run(["git", "remote", "set-url", "origin", str(missing_remote)], cwd=repo)
    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"
    env["SUMMA_GIT_RETRY_DELAY_SECONDS"] = "0"
    first = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(repo / "scripts" / SCRIPT.name),
            "-Mode",
            "Status",
        ],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    pending = repo / ".git" / "summa-pending-publish.json"
    assert first.returncode == 1
    assert pending.exists()
    assert _run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip() == initial_head
    assert _run(["git", "status", "--porcelain"], cwd=repo).stdout == ""

    _run(["git", "remote", "set-url", "origin", str(remote)], cwd=repo)
    second = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(repo / "scripts" / SCRIPT.name),
            "-Mode",
            "Status",
        ],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert second.returncode == 0, second.stderr
    assert not pending.exists()
    published = _run(
        ["git", f"--git-dir={remote}", "show", "main:data/review_queue.json"],
        cwd=tmp_path,
    ).stdout
    assert '"state":"new"' in published.replace(" ", "")


def _run(command: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )


@pytest.mark.skipif(os.name != "nt", reason="Windows scheduler isolation")
def test_runtime_runs_committed_code_while_developer_tree_is_dirty(tmp_path):
    repo = tmp_path / "development"
    repo.mkdir()
    (repo / "scripts").mkdir()
    launcher = SCRIPT.with_name("run_scheduled_scan.ps1")
    shutil.copy2(launcher, repo / "scripts" / launcher.name)
    (repo / "scripts" / SCRIPT.name).write_text(
        'param([string]$Mode)\nWrite-Output "ISOLATED:$Mode"\nexit 0\n', encoding="utf-8")
    _run(["git", "init", "-b", "main"], cwd=repo)
    _run(["git", "config", "user.name", "Test"], cwd=repo)
    _run(["git", "config", "user.email", "test@example.invalid"], cwd=repo)
    _run(["git", "add", "."], cwd=repo)
    _run(["git", "commit", "-m", "Production runner"], cwd=repo)
    _run(["git", "remote", "add", "origin", str(tmp_path / "remote.git")], cwd=repo)
    (repo / "scripts" / SCRIPT.name).write_text('throw "Developer edits must not run"', encoding="utf-8")
    (repo / "untracked.txt").write_text("Keep this", encoding="utf-8")
    before = _run(["git", "status", "--porcelain"], cwd=repo).stdout
    result = _run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                   str(repo / "scripts" / launcher.name), "-RuntimePath", str(tmp_path / "runtime"),
                   "-Mode", "Full"], cwd=repo)
    assert "ISOLATED:Full" in result.stdout
    assert _run(["git", "status", "--porcelain"], cwd=repo).stdout == before
    assert (repo / "untracked.txt").read_text() == "Keep this"
    assert _run(["git", "config", "user.name"], cwd=tmp_path / "runtime").stdout.strip() == "Test"
    assert _run(["git", "config", "user.email"], cwd=tmp_path / "runtime").stdout.strip() == "test@example.invalid"


def test_runtime_path_is_shared_with_task_scheduler():
    source = SCRIPT.with_name("run_scheduled_scan.ps1").read_text(encoding="utf-8")
    assert 'Join-Path $env:USERPROFILE' in source
    assert 'Join-Path $env:LOCALAPPDATA' not in source


@pytest.mark.skipif(os.name != "nt", reason="Windows scheduler isolation")
@pytest.mark.parametrize("state", ["other-branch", "local-ahead", "diverged", "offline-ahead"])
def test_launcher_reports_unsafe_runtime_before_scan(tmp_path, state):
    """Use local Git remotes and a sentinel in place of all scanner and API work."""
    development = tmp_path / "development"
    runtime = tmp_path / "runtime"
    remote = tmp_path / "origin.git"
    launcher = SCRIPT.with_name("run_scheduled_scan.ps1")
    (development / "scripts").mkdir(parents=True)
    for script in (launcher, SCRIPT):
        shutil.copy2(script, development / "scripts" / script.name)
    (development / ".gitignore").write_text("logs/\n")
    (tmp_path / "python.cmd").write_text(
        "@echo off\r\necho called >> logs\\python-called.txt\r\nexit /b 9\r\n", encoding="ascii")
    _run(["git", "init", "--bare", str(remote)], cwd=tmp_path)
    for command in (["init", "-b", "main"], ["config", "user.name", "Test"],
                    ["config", "user.email", "test@example.invalid"], ["add", "."],
                    ["commit", "-m", "Shared baseline"], ["remote", "add", "origin", remote.as_posix()],
                    ["push", "-u", "origin", "main"]):
        _run(["git", *command], cwd=development)
    _run(["git", "clone", "-b", "main", remote.as_posix(), str(runtime)], cwd=tmp_path)
    if state == "other-branch":
        _run(["git", "switch", "-c", "local-work"], cwd=runtime)
    else:
        _run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
              "commit", "--allow-empty", "-m", "Local work"], cwd=runtime)
    if state == "diverged":
        _run(["git", "commit", "--allow-empty", "-m", "Remote work"], cwd=development)
        _run(["git", "push", "origin", "main"], cwd=development)
    if state == "offline-ahead":
        for checkout in (development, runtime):
            _run(["git", "remote", "set-url", "origin", (tmp_path / "unreachable.git").as_posix()], cwd=checkout)
    before = _run(["git", "rev-parse", "HEAD"], cwd=runtime).stdout
    published = _run(["git", "rev-parse", "main"], cwd=remote).stdout
    env = dict(os.environ, SUMMA_GIT_RETRY_DELAY_SECONDS="0", GIT_ALLOW_PROTOCOL="file")
    env["PATH"] = str(tmp_path) + os.pathsep + env["PATH"]
    run = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                          "-File", str(development / "scripts" / launcher.name), "-RuntimePath", str(runtime),
                          "-Mode", "Full"], cwd=development, env=env, capture_output=True, timeout=30)
    assert run.returncode != 0
    # Write-Error wraps at the console width, even inside a word when the
    # temporary checkout path consumes most of the first line.
    assert b"Isolatedscanfailed" in b"".join(run.stderr.split())
    assert not (runtime / "logs/python-called.txt").exists()
    assert not (runtime / ".git/summa-pending-publish.json").exists()
    assert _run(["git", "status", "--porcelain"], cwd=runtime).stdout == ""
    assert _run(["git", "rev-parse", "HEAD"], cwd=runtime).stdout == before
    assert _run(["git", "rev-parse", "main"], cwd=remote).stdout == published


@pytest.mark.skipif(os.name != "nt", reason="The production automation is a Windows PowerShell script")
def test_auto_keeps_production_gates_for_confirmed_quota_then_recovers(tmp_path):
    repo = tmp_path / "repo"
    remote = tmp_path / "origin.git"
    for part in ["scripts", "bin", "data"]:
        (repo / part).mkdir(parents=True)
    script = SCRIPT.read_text(encoding="utf-8").replace(
        "$scanStarted = Get-Date", '$scanStarted = [datetime]"2026-12-28T10:00:00"',
    )
    (repo / "scripts" / SCRIPT.name).write_text(script, encoding="utf-8-sig")
    (repo / ".gitignore").write_text("logs/\nsite/\n")
    for name in ["latest_candidates", "latest_scan_manifest", "latest_sources", "review_queue", "seen"]:
        (repo / f"data/{name}.json").write_text('{"generated":"2026-12-27","mode":"full","healthy":true}\n')
    (repo / "bin/new.json").write_text('{"generated":"2026-12-28","mode":"full","healthy":true}\n')
    # Windows copy preserves timestamps. A failed scan can have exactly
    # the same file size and modification time as the previous commit.
    for path in [*repo.glob("data/*.json"), repo / "bin/new.json"]:
        os.utime(path, (1600000000, 1600000000))
    (repo / "bin/python.cmd").write_text(
        "@echo off\r\necho %* >> logs\\calls.txt\r\n"
        'if "%1"=="-c" exit /b 0\r\n'
        'if "%2"=="research_school_radar.search_healthcheck" exit /b %BRAVE_EXIT%\r\n'
        'if "%2"=="research_school_radar.ai_healthcheck" exit /b %AI_EXIT%\r\n'
        'if "%2"=="research_school_radar.cli" goto scan\r\n'
        'if "%2"=="research_school_radar.%FAIL_AT%" exit /b 5\r\n'
        "exit /b 0\r\n"
        ":scan\r\n"
        'if not "%3"=="scan" exit /b 7\r\n'
        'if not exist site mkdir site\r\n'
        'copy /y bin\\new.json site\\candidates.json >nul\r\n'
        'copy /y bin\\new.json site\\sources.json >nul\r\n'
        'copy /y bin\\new.json site\\scan-manifest.json >nul\r\n'
        'copy /y bin\\new.json data\\latest_scan_manifest.json >nul\r\n'
        'copy /y bin\\new.json data\\review_queue.json >nul\r\n'
        'copy /y bin\\new.json data\\seen.json >nul\r\n'
        'if "%FAIL_AT%"=="cli" exit /b 7\r\n'
        "exit /b 0\r\n", encoding="ascii")
    _run(["git", "init", "--bare", str(remote)], cwd=tmp_path)
    for command in (["init", "-b", "main"], ["config", "user.name", "Test"],
                    ["config", "user.email", "test@example.invalid"], ["add", "."],
                    ["commit", "-m", "Baseline"], ["remote", "add", "origin", str(remote)],
                    ["push", "-u", "origin", "main"]):
        _run(["git", *command], cwd=repo)
    first = _run(["git", "rev-parse", "HEAD"], cwd=repo).stdout
    calls = repo / "logs/calls.txt"

    def simulate(brave, mode="Auto", fail_at="cli", ai=0):
        env = dict(os.environ, BRAVE_EXIT=str(brave), FAIL_AT=fail_at, AI_EXIT=str(ai),
                   SUMMA_GIT_RETRY_DELAY_SECONDS="0", GIT_ALLOW_PROTOCOL="file")
        env["PATH"] = str(repo / "bin") + os.pathsep + env["PATH"]
        if calls.exists():
            calls.write_text("")
        run = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                              "-File", str(repo / "scripts" / SCRIPT.name), "-Mode", mode],
                             cwd=repo, env=env, timeout=35, capture_output=True)
        return run.returncode, calls.read_text() if calls.exists() else ""

    for brave, mode in [(1, "Auto"), (42, "Full")]:
        code, args = simulate(brave, mode)
        assert code != 0 and "quota_audit" not in args and "research_school_radar.cli" not in args
        assert "ai_healthcheck" not in args and "sentence_transformers" not in args
    for brave in (0, 42):
        code, args = simulate(brave, ai=1)
        assert code != 0 and "cli scan" not in args and "quota_audit" not in args
        assert args.index("search_healthcheck") < args.index("ai_healthcheck --provider deepseek --strict")
    code, args = simulate(0)
    assert code != 0 and "cli scan" in args and "--brave-quota" not in args
    assert args.index("search_healthcheck") < args.index("ai_healthcheck") < args.index("cli scan")
    assert json.loads((repo / "data/latest_scan_manifest.json").read_text())["generated"] == "2026-12-27"
    assert _run(["git", "status", "--porcelain"], cwd=repo).stdout == ""
    assert _run(["git", "rev-parse", "HEAD"], cwd=repo).stdout == first
    assert _run(["git", f"--git-dir={remote}", "rev-parse", "main"], cwd=tmp_path).stdout == first

    legacy_attempt = repo / "logs/quota-audit/reports/2026-12-28.started"
    legacy_attempt.parent.mkdir(parents=True)
    legacy_attempt.touch()
    code, args = simulate(42)
    assert code == 0 and not args
    legacy_attempt.rename(legacy_attempt.with_name("2026-12-27.started"))
    code, args = simulate(42, fail_at="ai_output_validation")
    assert code != 0 and "--brave-quota" in args and "ai_output_validation" in args
    assert "site_integrity" not in args
    for path in repo.glob("data/*.json"):
        assert json.loads(path.read_text())["generated"] == "2026-12-27"
    assert _run(["git", f"--git-dir={remote}", "rev-parse", "main"], cwd=tmp_path).stdout == first
    for brave in (42, 0):
        code, args = simulate(brave)
        assert code != 0 and not args
    # An attempt from an earlier date cannot prevent the next catch-up.
    marker = repo / "logs/brave-quota-2026-12-28.started"
    marker.rename(marker.with_name("brave-quota-2026-12-27.started"))
    code, args = simulate(42, fail_at="site_integrity")
    assert code != 0 and "site_integrity" in args and "snapshot_validation --candidate-json site" not in args
    assert "source_impact" not in args
    assert json.loads((repo / "data/latest_scan_manifest.json").read_text())["generated"] == "2026-12-27"
    marker.rename(marker.with_name("brave-quota-2026-12-26.started"))
    # Local metrics are optional and cannot fail an already synchronized scan.
    code, args = simulate(42, fail_at="source_impact")
    assert code == 0 and "quota_audit" not in args
    assert "cli scan --include-discovery" in args and "--brave-quota" in args
    assert args.index("ai_healthcheck") < args.index("cli scan") < args.index("ai_output_validation")
    assert args.count("--brave-quota") == 2
    assert "site_integrity --site-dir site --allow-build-artifacts" in args
    assert "snapshot_validation --candidate-json site/candidates.json" in args
    assert f"source_impact --previous-commit {first.strip()}" in args
    published_id = _run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
    assert f"source-impact-2026-12-28-{published_id[:12]}.json" in args
    for artifact in ("latest_candidates", "latest_sources", "latest_scan_manifest"):
        published = _run(["git", f"--git-dir={remote}", "show", f"main:data/{artifact}.json"], cwd=repo)
        assert json.loads(published.stdout)["generated"] == "2026-12-28"

    # The published collection covers Monday even with Brave suspended.
    code, args = simulate(42)
    assert code != 0 and "cli refresh-status" in args  # fake CLI stops before writes
    assert "source_impact" not in args
    assert "healthcheck" not in args and "quota_audit" not in args and "cli scan" not in args
    code, args = simulate(0, mode="Full")
    assert code != 0 and "cli scan" in args and "cli refresh-status" not in args and "--brave-quota" not in args

    # An offline rerun on the same day must get its own comparison only
    # when the queued output is successfully pushed on the next invocation.
    (repo / "bin/new.json").write_text('{"generated":"2026-12-28","mode":"full","healthy":true,"n":2}\n')
    _run(["git", "commit", "-am", "Change simulated scan response"], cwd=repo)
    _run(["git", "push"], cwd=repo)
    previous = _run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
    _run(["git", "remote", "set-url", "origin", str(tmp_path / "offline.git")], cwd=repo)
    code, args = simulate(0, mode="Full", fail_at="")
    assert code != 0 and "source_impact" not in args and (repo / ".git/summa-pending-publish.json").exists()
    _run(["git", "remote", "set-url", "origin", str(remote)], cwd=repo)
    code, args = simulate(0, mode="Status")
    recovered = _run(["git", f"--git-dir={remote}", "rev-parse", "main"], cwd=repo).stdout.strip()
    assert recovered not in {previous, published_id}
    assert f"source_impact --previous-commit {previous}" in args
    assert f"source-impact-2026-12-28-{recovered[:12]}.json" in args
    assert args.index("source_impact") < args.index("cli refresh-status")
