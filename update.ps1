param([string]$msg = "Update Ban Loung School Web App")

$ErrorActionPreference = "Stop"

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  Ban Loung School App - Safe Version Stamp & Deploy" -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan

# 1. Verify no .env or secret files are tracked (allow *.env.example templates)
$trackedSecrets = git ls-files | Where-Object { $_ -notmatch '(^|/)\.env\.example$' } | Select-String -Pattern '(^|/)\.env($|\.)|\.(key|pem)$|serviceAccount|firebase-adminsdk'
if ($trackedSecrets) {
    Write-Error "ABORTED: Secret or .env file is tracked in git! Remove it before pushing."
    exit 1
}

# 2. Check node availability & stamp root version.json + index.html cache-busters
if (Get-Command node -ErrorAction SilentlyContinue) {
    node build.js --stamp-root
} elseif (Test-Path "C:\Users\PC\AppData\Local\Programs\Python\Python314\Lib\site-packages\nodejs_wheel\node.exe") {
    & "C:\Users\PC\AppData\Local\Programs\Python\Python314\Lib\site-packages\nodejs_wheel\node.exe" build.js --stamp-root
} else {
    Write-Warning "Node.js not found in PATH; skipping auto cache-buster stamp."
}

# 3. Git add, commit, rebase, and push to origin/main
git status -s
git add -A
$pendingChanges = git status --porcelain
if ($pendingChanges) {
    git commit -m "$msg"
} else {
    Write-Host "No new changes to commit." -ForegroundColor Yellow
}

git pull --rebase origin main
git push origin main

Write-Host "`n[DONE] Pushed to origin/main! Auto-Deploy & Cache-Busting version updated." -ForegroundColor Green
