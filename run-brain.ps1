param(
    [string]$BrainName = "my-brain",
    [string]$BrainDirectory = "./brain/$BrainName",
    [string]$BindAddress = "127.0.0.1",
    [int]$Port = 8000,
    [double]$LockTimeout = 2,
    [double]$RequestTimeout = 5,
    [string]$PythonExecutable = "./.venv/Scripts/python.exe"
)

$ErrorActionPreference = "Stop"

$Bootstrap = @'
import os
import sys
from dotenv import load_dotenv
from neurons.server import main

load_dotenv('.env', override=False)
for token_name in ('NEURONS_BRAIN_TOKEN', 'NEURONS_ADMIN_TOKEN'):
    if not os.environ.get(token_name):
        sys.exit('Set ' + token_name + ' in the environment or .env before starting the server.')
sys.exit(main())
'@

Push-Location $PSScriptRoot
try {
    $ServerArguments = @(
        "-c", $Bootstrap,
        "--brain", $BrainDirectory,
        "--name", $BrainName,
        "--host", $BindAddress,
        "--port", "$Port",
        "--lock-timeout", $LockTimeout.ToString([Globalization.CultureInfo]::InvariantCulture),
        "--request-timeout", $RequestTimeout.ToString([Globalization.CultureInfo]::InvariantCulture)
    )
    & $PythonExecutable @ServerArguments
    $ServerExitCode = $LASTEXITCODE
}
finally {
    Pop-Location
}
exit $ServerExitCode