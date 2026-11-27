param(
    [string]$Branch = "main"
)

$ErrorActionPreference = "Continue"

Write-Host "==> Pushing $Branch to github..." -ForegroundColor Cyan
git push github $Branch

Write-Host "==> Pushing $Branch to gitflic..." -ForegroundColor Cyan
git push gitflic $Branch

Write-Host "==> Done!" -ForegroundColor Green
