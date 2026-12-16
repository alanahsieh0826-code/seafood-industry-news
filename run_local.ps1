# 本機每日更新：抓取(含台灣政府網站) -> 推到 GitHub -> 觸發網頁發布
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
$log = Join-Path $PSScriptRoot "run_local.log"
"==== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ====" | Out-File $log -Append -Encoding utf8
git pull --rebase -X theirs 2>&1 | Out-File $log -Append -Encoding utf8
python fetch.py 2>&1 | Out-File $log -Append -Encoding utf8
git add data docs
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
  git commit -m "本機更新產業情報 $(Get-Date -Format yyyy-MM-dd)" 2>&1 | Out-File $log -Append -Encoding utf8
  git push 2>&1 | Out-File $log -Append -Encoding utf8
}
