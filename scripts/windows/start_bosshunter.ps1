[CmdletBinding()]
param(
	[switch]$SkipChrome,
	[string]$PythonPath,
	[string]$BrowserPath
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

function Resolve-DefaultChromiumBrowser {
	# Prefer the Windows system default browser when it is Chromium-based.
	$ChromiumProgIdPatterns = @("ChromeHTML*", "MSEdgeHTM*", "BraveHTML*", "VivaldiHTM*", "OperaStable*", "OperaGX*", "ChromiumHTM*")
	try {
		$choice = Get-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice" -ErrorAction Stop
		$progId = [string]$choice.ProgId
		$isChromium = $false
		foreach ($pattern in $ChromiumProgIdPatterns) {
			if ($progId -like $pattern) {
				$isChromium = $true
				break
			}
		}
		if ($isChromium) {
			$cmdKey = "Registry::HKEY_CLASSES_ROOT\$progId\shell\open\command"
			$rawCmd = [string](Get-ItemProperty -Path $cmdKey -ErrorAction Stop)."(default)"
			if ($rawCmd -match '^"([^"]+\.exe)"') {
				return $Matches[1]
			}
			if ($rawCmd -match '^([^\s]+\.exe)') {
				return $Matches[1]
			}
		}
	} catch {
		# Fall back to well-known Chromium install paths below.
	}
	return $null
}

if (-not $SkipChrome) {
	$ChromeCandidates = @()
	if ($BrowserPath) {
		$ChromeCandidates += $BrowserPath
	} elseif ($env:BOSS_HUNTER_CHROME) {
		$ChromeCandidates += $env:BOSS_HUNTER_CHROME
	} else {
		$DefaultBrowser = Resolve-DefaultChromiumBrowser
		if ($DefaultBrowser) {
			$ChromeCandidates += $DefaultBrowser
		}
		$RelativePaths = @(
			"Google\Chrome\Application\chrome.exe",
			"Microsoft\Edge\Application\msedge.exe",
			"Chromium\Application\chrome.exe",
			"BraveSoftware\Brave-Browser\Application\brave.exe",
			"Vivaldi\Application\vivaldi.exe"
		)
		foreach ($rel in $RelativePaths) {
			if ($env:ProgramFiles) {
				$ChromeCandidates += Join-Path $env:ProgramFiles $rel
			}
			if (${env:ProgramFiles(x86)}) {
				$ChromeCandidates += Join-Path ${env:ProgramFiles(x86)} $rel
			}
			if ($env:LOCALAPPDATA) {
				$ChromeCandidates += Join-Path $env:LOCALAPPDATA $rel
			}
		}
	}
	$ChromeCandidates = $ChromeCandidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) }

	if (-not $ChromeCandidates) {
		throw "Could not find Google Chrome. Install Google Chrome, Microsoft Edge, or another Chromium-based browser, or pass -BrowserPath."
	}

	$Chrome = $ChromeCandidates | Select-Object -First 1
	$ChromeProfile = if ($env:BOSSHUNTER_CHROME_PROFILE) { $env:BOSSHUNTER_CHROME_PROFILE } else { Join-Path $env:LOCALAPPDATA "BossHunterChrome" }
	$env:BOSSHUNTER_CHROME_PROFILE = $ChromeProfile
	$ChromeArguments = @(
		"--remote-debugging-port=9222",
		"--user-data-dir=`"$ChromeProfile`"",
		"https://www.zhipin.com"
	)

	Write-Host "Starting the BossHunter Chromium profile ($Chrome)..."
	Start-Process -FilePath $Chrome -ArgumentList $ChromeArguments
	$ChromeReady = $false
	for ($i = 0; $i -lt 20; $i++) {
		Start-Sleep -Milliseconds 500
		try {
			$null = Invoke-RestMethod -Uri "http://127.0.0.1:9222/json/version" -TimeoutSec 2
			$ChromeReady = $true
			break
		} catch {
			# Browser is still starting.
		}
	}
	if (-not $ChromeReady) {
		Write-Warning "Chromium remote debugging did not become ready within 10 seconds."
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

Write-Host "BossHunter is ready. Log in manually in the dedicated Chromium window if needed."
