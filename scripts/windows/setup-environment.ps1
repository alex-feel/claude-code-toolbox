<#
    Setup-Environment-Windows.ps1
    Purpose: Bootstrap uv and run the cross-platform environment setup
    Usage:
      powershell -NoProfile -ExecutionPolicy Bypass -Command "iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')"

    To specify configuration:
      # In PowerShell:
      $env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='python'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')

      # One-liner from CMD or external PowerShell:
      powershell -NoProfile -ExecutionPolicy Bypass -Command "`$env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='python'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')"

    To install it as the isolated profile ~/.claude/<name> (same as --command-names):
      $env:CLAUDE_CODE_TOOLBOX_COMMAND_NAMES='<name>[,<alias>...]'

    To link entries of that profile from another profile (same as --link-dirs and --link-from):
      $env:CLAUDE_CODE_TOOLBOX_LINK_DIRS='all'; $env:CLAUDE_CODE_TOOLBOX_LINK_FROM='<source profile>'

    To re-run an installed profile from its manifest, no configuration needed (same as --profile):
      $env:CLAUDE_CODE_TOOLBOX_PROFILE='<name>'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')

    To make a profile that links content from another profile do its source's machine-wide work itself (same as
    --run-all-commands): install Node.js, run every dependency command, and install Claude Code and the IDE extension,
    except when the source runs a Claude Code release of its own (claude-code-binary: profile), whose file it keeps running:
      $env:CLAUDE_CODE_TOOLBOX_RUN_ALL_COMMANDS='1'

    To remove what earlier runs installed and the configuration no longer installs (same as --remove-leftovers):
      $env:CLAUDE_CODE_TOOLBOX_REMOVE_LEFTOVERS='1'
#>

[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification='Installation script needs console output')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingInvokeExpression', '', Justification='Required for web-based installer pattern')]
param()

$ErrorActionPreference = 'Stop'

# The Python version the setup runs on, named once for the run, the interpreter
# check and the repair hint
$pythonVersion = '3.12'

Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  Claude Code Environment Setup (Bootstrap)" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

# Check if uv is installed
$uvPath = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uvPath) {
    Write-Host "[INFO] Installing uv (Python package manager)..." -ForegroundColor Cyan

    try {
        # Install uv using the official installer
        Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression

        # Update PATH for current session (uv installs to .local\bin)
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"

        Write-Host "[OK]   uv installed successfully" -ForegroundColor Green
    } catch {
        Write-Host "[FAIL] Failed to install uv: $_" -ForegroundColor Red
        Write-Host ""
        Write-Host "Please install uv manually from: https://docs.astral.sh/uv/" -ForegroundColor Yellow
        exit 1
    }
} else {
    Write-Host "[OK]   uv is already installed" -ForegroundColor Green
}

# Run the Python setup script
Write-Host "[INFO] Running Python environment setup..." -ForegroundColor Cyan
Write-Host ""

$setupScriptUrl = "https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/setup_environment.py"
$installScriptUrl = "https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/install_claude.py"

try {
    # Create stable directory for downloaded scripts
    # This prevents PATH pollution from temporary directory execution contexts
    $toolboxDir = Join-Path $env:USERPROFILE '.claude-toolbox'
    if (-not (Test-Path $toolboxDir)) {
        New-Item -ItemType Directory -Path $toolboxDir -Force | Out-Null
    }

    # Download both Python scripts to stable location
    Write-Host "[INFO] Downloading setup scripts..." -ForegroundColor Cyan
    $setupScript = Join-Path $toolboxDir 'setup_environment.py'
    $installScript = Join-Path $toolboxDir 'install_claude.py'

    Invoke-WebRequest -Uri $setupScriptUrl -OutFile $setupScript -UseBasicParsing
    Invoke-WebRequest -Uri $installScriptUrl -OutFile $installScript -UseBasicParsing

    # Check that a configuration is present the way the Python script
    # resolves it: a non-flag first argument, else
    # CLAUDE_CODE_TOOLBOX_ENV_CONFIG. The check only decides whether to go
    # on; the arguments reach the Python script exactly as typed, and the
    # variable stays a variable, which is how the script tells a typed
    # configuration from one set in the environment.
    $forwardArgs = @($args)
    if ($forwardArgs.Count -gt 0 -and -not ([string]$forwardArgs[0]).StartsWith('-')) {
        $config = [string]$forwardArgs[0]
    } else {
        $config = $env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG
    }

    # A --profile re-run needs no configuration: the Python script reads it
    # from the profile's manifest
    $profileRequested = [bool]$env:CLAUDE_CODE_TOOLBOX_PROFILE
    foreach ($arg in $forwardArgs) {
        if ([string]$arg -eq '--profile' -or ([string]$arg).StartsWith('--profile=')) {
            $profileRequested = $true
        }
    }

    if (-not $config -and -not $profileRequested) {
        Write-Host "[ERROR] No configuration specified!" -ForegroundColor Red
        Write-Host "Usage: setup-environment.ps1 <config_name>" -ForegroundColor Yellow
        Write-Host "   or: Set-Item Env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG 'python'; ./setup-environment.ps1" -ForegroundColor Yellow
        Write-Host "   or: setup-environment.ps1 --profile <name>   (re-run an installed profile)" -ForegroundColor Yellow
        Write-Host ""
        Write-Host "Available configurations:" -ForegroundColor Cyan
        Write-Host "  - python    : Python development environment" -ForegroundColor Gray
        Write-Host ""
        exit 1
    }

    if ($config) {
        Write-Host "[INFO] Using configuration: $config" -ForegroundColor Yellow
    } else {
        Write-Host "[INFO] Re-running an installed profile from its manifest" -ForegroundColor Yellow
    }

    # Every user argument passes through to the Python script verbatim, so
    # the wrapper and the Python interface stay identical. The configuration
    # variable and the authentication env vars (GITHUB_TOKEN, GITLAB_TOKEN,
    # REPO_TOKEN, CLAUDE_CODE_TOOLBOX_ENV_AUTH) are read directly by the
    # Python script.

    # Run with uv (it will handle the Python installation automatically)
    # Script runs from stable location so Python can resolve module imports
    Push-Location $toolboxDir
    try {
        & uv run --no-project --python $pythonVersion setup_environment.py @forwardArgs
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) {
            # uv python find never downloads, so after a failed run it tells whether uv
            # can provide the interpreter now. Only its exit status is read, and the
            # wrapper still exits with the code uv run returned. Windows PowerShell turns
            # the redirected stderr of a native command into errors, which 'Stop' would
            # make terminating, so the check runs under 'Continue' in a scope of its own.
            & {
                $ErrorActionPreference = 'Continue'
                & uv python find $pythonVersion *> $null
            }
            if ($LASTEXITCODE -ne 0) {
                Write-Host ""
                Write-Host "[FAIL] uv cannot provide Python $pythonVersion, which the setup runs on." -ForegroundColor Red
                Write-Host "[FAIL] Install it with: uv python install --reinstall $pythonVersion" -ForegroundColor Red
                Write-Host "[FAIL] This installs Python $pythonVersion, or replaces a uv-managed copy whose files are missing; then run this setup command again." -ForegroundColor Red
            }
        }
    } finally {
        Pop-Location
    }

    # Keep scripts in stable location for future use and debugging
    # No cleanup needed - stable location is intentional

    exit $exitCode
} catch {
    Write-Host "[FAIL] Failed to run setup: $_" -ForegroundColor Red
    exit 1
}
