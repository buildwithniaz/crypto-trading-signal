<#
Back up the database, then prove that the backup can be restored.

    pwsh -File scripts/backup_database.ps1

It only reads the live database. The restore test runs in a temporary container
with no network, which is always deleted. The .env file isn't backed up.
Nothing may write to the database while this runs, or the row counts can differ.
#>
param(
    [string]$Folder = 'D:\crypto-backups',
    [string]$Container = 'crypto-signals-db-1',
    [string]$Image = 'timescale/timescaledb:2.28.3-pg17'
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

function Invoke-Docker {
    # $args passes everything to Docker unchanged. Any failure stops the script.
    $output = & docker @args
    if ($LASTEXITCODE -ne 0) { throw "docker $($args[0]) failed with exit code $LASTEXITCODE" }
    $output
}

$counts = @'
SELECT format('%I.%I', table_schema, table_name) || ' ' ||
    (xpath('/row/n/text()', query_to_xml(
        format('SELECT count(*) AS n FROM %I.%I', table_schema, table_name),
        false, true, '')))[1]::text
FROM information_schema.tables
WHERE table_schema IN ('public', 'research', 'bot') AND table_type = 'BASE TABLE'
ORDER BY 1
'@

$stamp = (Get-Date).ToUniversalTime().ToString('yyyy-MM-dd_HHmmss') + 'Z'
$name = "crypto_signals_$stamp.dump"
$file = Join-Path $Folder $name
$inside = "/tmp/$name"
$readOnly = 'PGOPTIONS=-c default_transaction_read_only=on'
if (-not (Test-Path $Folder -PathType Container)) { throw "$Folder doesn't exist" }
if (Test-Path $file) { throw "$file already exists" }

Write-Output '1. Counting rows in the live database (read-only)'
$before = Invoke-Docker exec -e $readOnly -e "Q=$counts" $Container sh -c 'psql -X -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$Q"'
if (@($before).Count -lt 10) { throw 'too few tables were found' }

Write-Output '2. Making the backup'
try {
    Invoke-Docker exec -e $readOnly -e "F=$inside" $Container sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f "$F"'
    $expected = ((Invoke-Docker exec $Container sha256sum $inside) -split '\s+')[0]
    # docker cp, not a pipe: PowerShell can damage binary data in a pipe.
    Invoke-Docker cp "${Container}:$inside" $file
}
finally {
    & docker exec $Container rm -f $inside
}
$hash = (Get-FileHash $file -Algorithm SHA256).Hash.ToLower()
if ($hash -ne $expected) { throw "the copy doesn't match the original: don't use $file" }
Set-Content "$file.sha256" "$hash  $name" -Encoding ascii
Write-Output ("   {0} ({1:N0} MB), SHA-256 {2}" -f $file, ((Get-Item $file).Length / 1MB), $hash)

Write-Output '3. Restoring it into a temporary container with no network'
$test = "signalbot-restore-test-$(([guid]::NewGuid()).ToString('N').Substring(0, 8))"
$owner = Invoke-Docker exec $Container sh -c 'printf %s "$POSTGRES_USER"'
try {
    Invoke-Docker run -d --name $test --network none --memory 2g -e "POSTGRES_USER=$owner" -e POSTGRES_HOST_AUTH_METHOD=trust -e TIMESCALEDB_TELEMETRY=off $Image | Out-Null
    $ready = $false
    for ($i = 0; $i -lt 60 -and -not $ready; $i++) {
        # TCP on purpose: the temporary first-start server only uses a socket.
        & docker exec $test pg_isready -q -h 127.0.0.1 -U $owner
        $ready = $LASTEXITCODE -eq 0
        if (-not $ready) { Start-Sleep -Seconds 2 }
    }
    if (-not $ready) { throw "the temporary database didn't start" }

    $psql = 'exec', $test, 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-h', '127.0.0.1', '-U', $owner
    Invoke-Docker @psql -d postgres -c 'CREATE DATABASE restore_test TEMPLATE template0'
    # Roles aren't in the backup. These can't log in.
    foreach ($role in 'signalbot_readonly', 'signalbot_research', 'signalbot_bot') {
        Invoke-Docker @psql -d postgres -c "CREATE ROLE $role NOLOGIN"
    }
    Invoke-Docker @psql -d restore_test -c 'CREATE EXTENSION timescaledb'
    Invoke-Docker @psql -d restore_test -c 'SELECT timescaledb_pre_restore()' | Out-Null
    Invoke-Docker cp $file "${test}:$inside" | Out-Null
    Invoke-Docker exec $test pg_restore --exit-on-error -h 127.0.0.1 -U $owner -d restore_test $inside
    Invoke-Docker @psql -d restore_test -c 'SELECT timescaledb_post_restore()' | Out-Null
    $restored = Invoke-Docker @psql -At -d restore_test -c $counts
}
finally {
    & docker rm -f -v $test | Out-Null
}

Write-Output '4. Comparing the row counts'
$after = Invoke-Docker exec -e $readOnly -e "Q=$counts" $Container sh -c 'psql -X -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$Q"'
if (($before -join "`n") -ne ($after -join "`n")) {
    throw 'the live database changed during the backup, so run this again'
}
if (($before -join "`n") -ne ($restored -join "`n")) {
    throw "the restored row counts don't match: don't rely on $file"
}
Write-Output "   All $(@($before).Count) tables match."
Write-Output "BACKUP VERIFIED: $file"
