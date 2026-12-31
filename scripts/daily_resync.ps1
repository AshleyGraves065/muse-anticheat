# Muse Dash anticheat - resync quotidien SILENCIEUX (aucune notification)
# scan -> analyze -> tests -> resume dans data/logs/daily_resync.log
$ErrorActionPreference = "Continue"
# repo root = parent of scripts/ (no hardcoded machine path)
$proj = Split-Path -Parent $PSScriptRoot
Set-Location $proj
New-Item -ItemType Directory -Force -Path data\logs | Out-Null

$ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
$summary = @("=== $ts ===")

# 1) refresh complet du cache leaderboard (~2.5h)
python -X utf8 -m museac scan --refresh *> data\logs\scan_daily.txt
$summary += "scan exit=$LASTEXITCODE"

# 2) analyse
python -X utf8 -m museac analyze *> data\logs\analyze_daily.txt
$summary += "analyze exit=$LASTEXITCODE"

# 3) tests detecteurs
python -X utf8 tests/test_detectors.py *> data\logs\tests_daily.txt
$testLine = (Select-String -Path data\logs\tests_daily.txt -Pattern "PASS|FAIL" | Select-Object -Last 1).Line
$summary += "tests: $testLine"

# 4) resume flags par regle + verification des 4 rapports envoyes
$flags = Get-ChildItem data\flags\*.jsonl | Sort-Object LastWriteTime | Select-Object -Last 1
if ($flags) {
    $lines = Get-Content $flags.FullName
    $rules = @{}
    foreach ($l in $lines) {
        try { $r = ($l | ConvertFrom-Json).rule } catch { $r = "invalid" }
        if ($rules.ContainsKey($r)) { $rules[$r]++ } else { $rules[$r] = 1 }
    }
    $ruleStr = ($rules.GetEnumerator() | Sort-Object Value -Descending |
                ForEach-Object { "$($_.Key)=$($_.Value)" }) -join ", "
    $summary += "flags $($flags.Name) total=$($lines.Count) | $ruleStr"
    foreach ($id in @('5e698df06c','16c5ab0a7e','35a357ad6f','2f15810ef2')) {
        $found = [bool](Select-String -Path $flags.FullName -Pattern $id -Quiet)
        $summary += "  sent-id $id : $(if ($found) {'OK'} else {'MISSING!'})"
    }
} else {
    $summary += "flags: AUCUN FICHIER"
}

$summary | Add-Content data\logs\daily_resync.log
