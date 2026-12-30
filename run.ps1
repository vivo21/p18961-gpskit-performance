# gpskit verifier entry (Windows PowerShell)
# $env:GPSKIT_ADMIN_DSN = 'postgresql://postgres@127.0.0.1:5433/postgres'
# $env:PGPASSWORD = ...   # or pgpass
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$py = $env:GPSKIT_PYTHON; if (-not $py) { $py = 'python' }
& $py 'verifier\run_verifier.py'
exit $LASTEXITCODE
