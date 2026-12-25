# BossHunter portable launcher (Windows).
# Bundled Python, dependencies, frontend assets, and a Node.js runtime
# (via patchright's bundled driver) live inside this directory. No Git,
# pip, npm, or system Python is required.
[CmdletBinding()]
param(
	[switch]$SkipChrome,
	[int]$Port = 8686
)

$ErrorActionPreference = "Stop"
if ($Port -lt 1 -or $Port -gt 65535) {
	throw "Invalid port: $Port"
}

$DistRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PythonExe = Join-Path $DistRoot "python\python.exe"
if (-not (Test-Path -LiteralPath $PythonExe)) {
	throw "Bundled Python was not found: $PythonExe. The distribution package may be incomplete."
}

# patchright ships a private Node.js runtime; point BossHunter at it so the
# Browser Runtime (.mjs) works without a system Node.js installation.
$BundledNode = Join-Path $DistRoot "python\Lib\site-packages\patchright\driver\node.exe"
if (Test-Path -LiteralPath $BundledNode) {
	$env:BOSSHUNTER_NODE_PATH = $BundledNode
}

# Data (config.yaml, data/) is stored in the distribution directory and
# survives restarts and version upgrades.
Set-Location -LiteralPath $DistRoot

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
	if (-not $SkipChrome) {
		Write-Warning "Google Chrome was not found. BossHunter needs Chrome with remote debugging to collect jobs. Install Chrome from https://www.google.com/chrome/ and start this launcher again."
		Write-Host "Opening the workbench without Chrome setup. You can retry after installing Chrome."
	}
	$SkipChrome = $true
} else {
	$Chrome = $ChromeCandidates | Select-Object -First 1
	$ChromeProfileBase = $env:LOCALAPPDATA
	if (-not $ChromeProfileBase) {
		$ChromeProfileBase = $env:TEMP
	}
	if (-not $ChromeProfileBase) {
		$ChromeProfileBase = $env:USERPROFILE
	}
	if (-not $ChromeProfileBase) {
		throw "Could not determine a directory for the BossHunter Chrome profile: LOCALAPPDATA, TEMP and USERPROFILE are all unset."
	}
	$ChromeProfile = Join-Path $ChromeProfileBase "BossHunterChrome"
}

if (-not $SkipChrome) {
	# Reuse an already-running BossHunter Chrome profile instead of spawning a duplicate.
	$ChromeRunning = $false
	try {
		$null = Invoke-RestMethod -Uri "http://127.0.0.1:9222/json/version" -TimeoutSec 2
		$ChromeRunning = $true
	} catch {
		# Chrome is not running yet.
	}
	if (-not $ChromeRunning) {
		Write-Host "Starting the BossHunter Chrome profile..."
		$ChromeArgs = @("--remote-debugging-port=9222", "--user-data-dir=`"$ChromeProfile`"", "https://www.zhipin.com")
		Start-Process -FilePath $Chrome -ArgumentList $ChromeArgs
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
}

# Start or verify the workbench. The helper only reuses an instance that
# reports this exact directory and exits non-zero otherwise, so we never
# report success for another program on the port.
$LogFile = Join-Path $DistRoot "workbench.log"
& $PythonExe -m bosshunter.portable_launcher --dist-root $DistRoot --port $Port --python $PythonExe --log $LogFile
if ($LASTEXITCODE -ne 0) {
	[Console]::Error.WriteLine("The local workbench could not be started or verified. See $LogFile for details.")
	exit 1
}

$WorkbenchUrl = "http://127.0.0.1:$Port"
if (-not $SkipChrome) {
	$ChromeArgs = @("--remote-debugging-port=9222", "--user-data-dir=`"$ChromeProfile`"", $WorkbenchUrl)
	Start-Process -FilePath $Chrome -ArgumentList $ChromeArgs
}

Write-Host "BossHunter is ready at $WorkbenchUrl. Log in manually in the dedicated Chrome window if needed."
