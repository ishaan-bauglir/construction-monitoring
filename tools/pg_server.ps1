# PostgreSQL lifecycle helper for the construction-monitoring site database.
# Portable user-scope server (no admin rights needed) in %LOCALAPPDATA%\pgserver.
#
#   .\tools\pg_server.ps1 init     # one-time: create cluster, roles, database
#   .\tools\pg_server.ps1 start    # start the server (port 5432, localhost only)
#   .\tools\pg_server.ps1 stop     # stop the server
#   .\tools\pg_server.ps1 status   # report state
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('init', 'start', 'stop', 'restart', 'status')]
    [string]$Action
)

$Base     = Join-Path $env:LOCALAPPDATA 'pgserver'
$PgRoot   = Join-Path $Base 'postgresql-18.6.0-x86_64-pc-windows-msvc'
$PgBin    = Join-Path $PgRoot 'bin'
$Data     = Join-Path $Base 'data'
$Log      = Join-Path $Base 'postgres.log'
# Connection file lives OUTSIDE the project: the app server serves the whole
# project root over HTTP, so a password there would be fetchable at
# http://127.0.0.1:8000/config/postgres.json.
$ConnFile = Join-Path $Base 'conn.json'
$AdminFile = Join-Path $Base 'admin.json'
$initdb   = Join-Path $PgBin 'initdb.exe'
$pgctl    = Join-Path $PgBin 'pg_ctl.exe'
$psql     = Join-Path $PgBin 'psql.exe'
$DbName   = 'construction_monitoring'
$AppUser  = 'cm_app'

function New-Password { (New-Guid).Guid.Replace('-', '') + (New-Guid).Guid.Replace('-', '') }

function Write-JsonNoBom($Path, $Obj) {
    $json = $Obj | ConvertTo-Json -Compress
    [System.IO.File]::WriteAllText($Path, $json, (New-Object System.Text.UTF8Encoding($false)))
}

function Invoke-Psql($User, $Password, $Sql, $Db = 'postgres') {
    $env:PGPASSWORD = $Password
    & $psql -h 127.0.0.1 -p 5432 -U $User -d $Db -v ON_ERROR_STOP=1 -c $Sql | Out-Null
    $code = $LASTEXITCODE
    $env:PGPASSWORD = $null
    return $code
}

function Start-PostgresDetached {
    # Launch pg_ctl with DETACHED_PROCESS|CREATE_NEW_PROCESS_GROUP via a
    # throwaway Python helper: postgres then owns NO console, so a Ctrl+C or
    # a closed terminal can never shut it down (a plain `pg_ctl start` would
    # inherit this console and die with it).  `pg_ctl stop` still works from
    # any console - verified empirically.
    $py = @'
import subprocess, sys
sys.exit(subprocess.Popen(sys.argv[1:],
         creationflags=0x00000008 | 0x00000200, close_fds=True).wait())
'@
    $tmp = Join-Path $env:TEMP 'pgserver_start.py'
    [System.IO.File]::WriteAllText($tmp, $py)
    python $tmp $pgctl -D $Data -l $Log -w start
    return $LASTEXITCODE
}

switch ($Action) {
    'init' {
        if (-not (Test-Path (Join-Path $PgBin 'initdb.exe'))) {
            Write-Output 'BINARIES_MISSING - extract postgresql zip first'
            exit 1
        }
        if (Test-Path (Join-Path $Data 'PG_VERSION')) {
            Write-Output 'INIT_ALREADY_DONE (cluster exists; use start)'
            exit 0
        }
        & $initdb -D $Data -U postgres --auth-local=trust --auth-host=trust -E UTF8 --locale=C
        if ($LASTEXITCODE -ne 0) {
            Write-Output "INITDB_FAILED exit=$LASTEXITCODE"
            Get-Content $Log -Tail 25 -ErrorAction SilentlyContinue
            exit 1
        }
        & $pgctl -D $Data -l $Log -w start
        if ($LASTEXITCODE -ne 0) {
            Write-Output "START_FAILED exit=$LASTEXITCODE"
            Get-Content $Log -Tail 25 -ErrorAction SilentlyContinue
            exit 1
        }
        $superPw = New-Password
        $appPw   = New-Password
        if ((Invoke-Psql 'postgres' $superPw "ALTER USER postgres PASSWORD '$superPw';") -ne 0) { Write-Output 'SET_SUPER_PW_FAILED'; exit 1 }
        if ((Invoke-Psql 'postgres' $superPw "CREATE DATABASE $DbName OWNER postgres;") -ne 0) { Write-Output 'CREATE_DB_FAILED'; exit 1 }
        if ((Invoke-Psql 'postgres' $superPw "CREATE ROLE $AppUser LOGIN PASSWORD '$appPw';") -ne 0) { Write-Output 'CREATE_ROLE_FAILED'; exit 1 }
        if ((Invoke-Psql 'postgres' $superPw "ALTER DATABASE $DbName OWNER TO $AppUser;") -ne 0) { Write-Output 'ALTER_OWNER_FAILED'; exit 1 }
        # switch host connections from trust to scram-sha-256
        $hba = Join-Path $Data 'pg_hba.conf'
        (Get-Content $hba) | ForEach-Object {
            $_ -replace '^(host\s+\S+\s+\S+\s+\S+\s+)trust(\s*)$', '${1}scram-sha-256${2}'
        } | Set-Content -Path $hba -Encoding Ascii
        & $pgctl -D $Data -w reload | Out-Null
        $sc = Invoke-Psql 'postgres' $superPw 'SELECT current_user;' $DbName
        $ac = Invoke-Psql $AppUser $appPw 'SELECT current_user;' $DbName
        if ($sc -ne 0 -or $ac -ne 0) {
            Write-Output "AUTH_VERIFY_FAIL super=$sc app=$ac"
            exit 1
        }
        $dir = Split-Path $ConnFile
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        Write-JsonNoBom $ConnFile @{ host = '127.0.0.1'; port = 5432; database = $DbName; user = $AppUser; password = $appPw }
        Write-JsonNoBom $AdminFile @{ host = '127.0.0.1'; port = 5432; database = $DbName; user = 'postgres'; password = $superPw }
        Write-Output 'INIT_OK'
        Write-Output ("app connection -> " + $ConnFile)
        Write-Output ("superuser file -> " + $AdminFile)
    }
    'start' {
        & $pgctl -D $Data status | Out-Null
        if ($LASTEXITCODE -eq 0) { Write-Output 'ALREADY_RUNNING'; exit 0 }
        if (-not (Test-Path (Join-Path $Data 'PG_VERSION'))) {
            Write-Output 'NOT_INITIALIZED - run init first'
            exit 1
        }
        & $pgctl -D $Data -l $Log -w start | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Output "START_FAILED exit=$LASTEXITCODE"
            Get-Content $Log -Tail 25 -ErrorAction SilentlyContinue
            exit 1
        }
        Write-Output 'STARTED'
    }
    'stop' {
        & $pgctl -D $Data status | Out-Null
        if ($LASTEXITCODE -ne 0) { Write-Output 'NOT_RUNNING'; exit 0 }
        & $pgctl -D $Data -m fast -w stop | Out-Null
        if ($LASTEXITCODE -ne 0) { Write-Output "STOP_FAILED exit=$LASTEXITCODE"; exit 1 }
        Write-Output 'STOPPED'
    }
    'restart' {
        & $pgctl -D $Data status | Out-Null
        if ($LASTEXITCODE -eq 0) { & $pgctl -D $Data -m fast -w stop | Out-Null }
        & $pgctl -D $Data -l $Log -w start | Out-Null
        if ($LASTEXITCODE -ne 0) { Write-Output "START_FAILED exit=$LASTEXITCODE"; exit 1 }
        Write-Output 'RESTARTED'
    }
    'status' {
        & $pgctl -D $Data status
        Write-Output ("pg_exit=" + $LASTEXITCODE + " (0=running, 3=stopped)")
        if (Test-Path $ConnFile) { Write-Output ("conn_cfg=" + $ConnFile) } else { Write-Output 'conn_cfg=MISSING' }
    }
}
