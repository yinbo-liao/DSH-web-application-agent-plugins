# QA Engineering Suite wrapper (dry-run by default).
$script = Join-Path $PSScriptRoot 'qa_gate.py'
if (Get-Command python -ErrorAction SilentlyContinue) {
  & python $script @args
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
  & py -3 $script @args
} else {
  Write-Error 'Python 3 is required to run the QA gate suite.'
  exit 2
}
