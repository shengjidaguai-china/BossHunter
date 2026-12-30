[CmdletBinding()]
param(
	[switch]$SkipChrome,
	[string]$PythonPath
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

if ($PythonPath) {
	if (-not (Test-Path -LiteralPath $PythonPath)) {
		throw "Configured Python was not found: $PythonPath"
	}
	$Runner = (Resolve-Path -LiteralPath $PythonPath).Path
	$RunnerPrefix = @("-m", "bosshunter.main")
} else {
	# Resolve how to invoke bosshunter, mirroring scripts/macos/start_bosshunter.sh:
	# the CLI command on PATH first, then the repository virtual environment, then
	# Python on PATH (run as `python -m bosshunter.main`).
	$Bosshunter = Get-Command "bosshunter" -ErrorAction SilentlyContinue
	$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
	if ($Bosshunter) {
		$Runner = $Bosshunter.Source
		$RunnerPrefix = @()
	} elseif (Test-Path -LiteralPath $VenvPython) {
		# A project installed inside the repository venv is only importable there.
		$Runner = $VenvPython
		$RunnerPrefix = @("-m", "bosshunter.main")
	} else {
		$Python = Get-Command "py" -ErrorAction SilentlyContinue
		if (-not $Python) {
			$Python = Get-Command "python" -ErrorAction SilentlyContinue
		}
		if (-not $Python) {
			throw "Could not find BossHunter or Python. Install the project first with: pip install -e ."
		}
		$Runner = $Python.Source
		$RunnerPrefix = @("-m", "bosshunter.main")
	}
}

function Test-WorkbenchRunning {
	try {
		$null = Invoke-WebRequest -Uri "http://127.0.0.1:8686/" -UseBasicParsing -TimeoutSec 2
		return $true
	} catch {
		return $false
	}
}

function Test-ChromeDebugReady {
	try {
		$null = Invoke-RestMethod -Uri "http://127.0.0.1:9222/json/version" -TimeoutSec 2
		return $true
	} catch {
		return $false
	}
}

if (-not $SkipChrome) {
	$ChromeCandidates = @()
	if ($env:ProgramFiles) {
		$ChromeCandidates += Join-Path $env:ProgramFiles "Google\Chrome\Application\chrome.exe"
	}
	if (${env:ProgramFiles(x86)}) {
		$ChromeCandidates += Join-Path ${env:ProgramFiles(x86)} "Google\Chrome\Application\chrome.exe"
	}
	if ($env:LOCALAPPDATA) {
		$ChromeCandidates += Join-Path $env:LOCALAPPDATA "Google\Chrome\Application\chrome.exe"
	}
	$ChromeCandidates = $ChromeCandidates | Where-Object { Test-Path -LiteralPath $_ }

	if (-not $ChromeCandidates) {
		throw "Could not find Google Chrome. Install Chrome or set up a compatible browser manually."
	}

	$Chrome = $ChromeCandidates | Select-Object -First 1
	$ChromeProfile = Join-Path $env:LOCALAPPDATA "BossHunterChrome"
	$ChromeArguments = @(
		"--remote-debugging-port=9222",
		"--user-data-dir=`"$ChromeProfile`"",
		"https://www.zhipin.com"
	)
}

if (Test-WorkbenchRunning) {
	Write-Host "BossHunter workbench is already running at http://127.0.0.1:8686."
	if ($SkipChrome) {
		Write-Host "Open http://127.0.0.1:8686 in your browser."
	} elseif (Test-ChromeDebugReady) {
		Write-Host "The dedicated Chrome is already running; open http://127.0.0.1:8686 in it."
		Write-Host "No new tab was opened. No duplicate instance was started."
	} else {
		Write-Host "The dedicated Chrome is not running; starting it and opening the workbench page..."
		Start-Process -FilePath $Chrome -ArgumentList @(
			"--remote-debugging-port=9222",
			"--user-data-dir=`"$ChromeProfile`"",
			"http://127.0.0.1:8686"
		)
	}
	exit 0
}

if (-not $SkipChrome) {
	Write-Host "Starting the BossHunter Chrome profile..."
	Start-Process -FilePath $Chrome -ArgumentList $ChromeArguments
	$ChromeReady = $false
	for ($i = 0; $i -lt 20; $i++) {
		Start-Sleep -Milliseconds 500
		try {
			$null = Invoke-RestMethod -Uri "http://127.0.0.1:9222/json/version" -TimeoutSec 2
			$ChromeReady = $true
			break
		} catch {
			# Chrome is still starting.
		}
	}
	if (-not $ChromeReady) {
		Write-Warning "Chrome remote debugging did not become ready within 10 seconds."
	}
}

Write-Host "Starting the Browser Runtime..."
& $Runner @RunnerPrefix "connect"
if ($LASTEXITCODE -ne 0) {
	Write-Warning "Browser connection check returned exit code $LASTEXITCODE. The workbench will still be opened."
}

Write-Host "Starting the local workbench..."
$WebArguments = @($RunnerPrefix) + @("web", "--no-open")
Start-Process -FilePath $Runner -ArgumentList $WebArguments -WorkingDirectory $RepoRoot -WindowStyle Hidden

for ($i = 0; $i -lt 20; $i++) {
	Start-Sleep -Milliseconds 500
	try {
		$null = Invoke-WebRequest -Uri "http://127.0.0.1:8686/" -UseBasicParsing -TimeoutSec 2
		break
	} catch {
		# The local server is still starting.
	}
}

if (-not $SkipChrome) {
	Start-Process -FilePath $Chrome -ArgumentList @(
		"--remote-debugging-port=9222",
		"--user-data-dir=`"$ChromeProfile`"",
		"http://127.0.0.1:8686"
	)
}

Write-Host "BossHunter is ready. Log in manually in the dedicated Chrome window if needed."
