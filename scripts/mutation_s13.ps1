<#
.SYNOPSIS
    Session-13 mutation gate: mutmut over the task-hours + graph decision logic.

.DESCRIPTION
    `pyproject.toml` carries ONE [tool.mutmut] block mutated as a single scope, so
    the Session-10/12/13 targets live together. This script narrows `source_paths`
    to the six Session-13 targets for the duration of the run, restores the file
    afterwards, and prints the numbers to quote in the report:

        app/generation/rag/task_hours.py
        app/generation/rag/quality/synthesis.py
        app/domain/graph/nodes.py
        app/domain/graph/build.py
        app/domain/graph/artifacts.py
        app/domain/agent_estimation.py
        app/domain/graph/agents/_common.py
        app/domain/graph/agents/gates.py
        app/domain/graph/build_live.py
        app/domain/graph/state.py
        app/domain/graph/live_state.py

    The gate is judged on the MAPPED rate: a mutant no selected test reaches is a
    coverage finding, reported, never counted as a kill. Presentation code (the
    Streamlit tab, the report renderer) is NOT mutated.

.PARAMETER Threshold
    Minimum killed-mutant percentage (0-100) of the mutants mutmut applies.

.PARAMETER DryRun
    Print the plan and the exact container command, change nothing.

.NOTES
    mutmut does not run on native Windows (gotcha 79). Run it inside the container:

        docker compose exec api sh -c "cd /srv/app && uv run mutmut run"

    mutmut 3.8.1 mis-reports some mutants it fails to apply; verify a survivor by
    applying its diff by hand before calling it a gap. Results are cached per mutant
    hash, so `rm -rf mutants` before a re-run that follows a test change.
#>
param(
    [int]$Threshold = 90,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$targets = @(
    "app/generation/rag/task_hours.py",
    "app/generation/rag/quality/synthesis.py",
    "app/domain/graph/nodes.py",
    "app/domain/graph/build.py",
    "app/domain/graph/artifacts.py",
    "app/domain/agent_estimation.py",
    "app/domain/graph/agents/_common.py",
    "app/domain/graph/agents/gates.py",
    "app/domain/graph/build_live.py",
    "app/domain/graph/state.py",
    "app/domain/graph/live_state.py"
)

Write-Host "Session-13 mutation gate (threshold ${Threshold}% of applied mutants)"
$targets | ForEach-Object { Write-Host "  target: $_" }
Write-Host ''
Write-Host 'Container command:'
Write-Host '  docker compose exec api sh -c "cd /srv/app && rm -rf mutants && uv run mutmut run"'
Write-Host ''
Write-Host 'Numbers to read (killed / skipped / timeout / survived):'
Write-Host '  docker compose exec api sh -c "cd /srv/app && uv run mutmut results"'

if ($DryRun) { exit 0 }

Write-Host ''
Write-Host 'Narrowing source_paths to the Session-13 targets...'
$backup = 'var/pyproject.mutation-backup.toml'
New-Item -ItemType Directory -Force -Path var | Out-Null
Copy-Item pyproject.toml $backup -Force

$text = [System.IO.File]::ReadAllText("pyproject.toml")
$start = $text.IndexOf('source_paths = [')
$end = $text.IndexOf(']', $start) + 1
$block = "source_paths = [`n" + (($targets | ForEach-Object { "    `"$_`"," }) -join "`n") + "`n]`n"
$text = $text.Substring(0, $start) + $block + $text.Substring($end)
# [System.IO.File], NOT Set-Content: a PowerShell text round-trip adds a BOM and can
# rewrite UTF-8 as cp1252 (the encoding trap this repo has hit twice).
[System.IO.File]::WriteAllText(
    (Join-Path (Get-Location) "pyproject.toml"), $text, (New-Object System.Text.UTF8Encoding($false))
)

try {
    docker compose exec -T api sh -c 'cd /srv/app && rm -rf mutants && uv run mutmut run --max-children 4'
} finally {
    Copy-Item $backup pyproject.toml -Force
    Remove-Item $backup -Force
    Write-Host 'source_paths restored.'
}

Write-Host ''
Write-Host 'Judge the survivors before lowering anything: apply a diff by hand with'
Write-Host '  docker compose exec api sh -c "cd /srv/app && uv run mutmut show <name>"'
Write-Host 'and confirm the selected tests fail. mutmut 3.8.1 mis-reports some.'
exit 0
