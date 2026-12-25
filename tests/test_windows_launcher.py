from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = REPO_ROOT / "scripts" / "windows" / "start_bosshunter.ps1"
INSTALLER = REPO_ROOT / "scripts" / "windows" / "install_desktop_shortcut.ps1"
DIST_LAUNCHER = REPO_ROOT / "scripts" / "dist" / "start_windows.ps1"


class WindowsLauncherTests(unittest.TestCase):
	def test_launcher_is_portable_and_opens_both_services(self):
		text = LAUNCHER.read_text(encoding="utf-8")
		self.assertIn("$PSScriptRoot", text)
		self.assertIn("bosshunter.main", text)
		self.assertIn("$PythonPath", text)
		self.assertIn("Get-Command", text)
		self.assertIn("remote-debugging-port=9222", text)
		self.assertIn("http://127.0.0.1:8686", text)
		self.assertIn("-WindowStyle Hidden", text)
		self.assertNotIn("C:\\Users\\123", text)

	def test_launcher_tries_the_repository_venv_before_path_python(self):
		text = LAUNCHER.read_text(encoding="utf-8")
		# Mirrors scripts/macos/start_bosshunter.sh: the CLI command on PATH first,
		# then the repository venv, then Python on PATH. A project installed inside
		# the venv is only importable there, so it must be tried before `py`/`python`.
		self.assertIn('Join-Path $RepoRoot ".venv\\Scripts\\python.exe"', text)
		bosshunter_branch = text.index("if ($Bosshunter)")
		venv_branch = text.index("elseif (Test-Path -LiteralPath $VenvPython)")
		path_python = text.index('Get-Command "python"')
		self.assertLess(bosshunter_branch, venv_branch)
		self.assertLess(venv_branch, path_python)

	def test_installer_creates_a_shortcut_to_the_launcher(self):
		text = INSTALLER.read_text(encoding="utf-8")
		self.assertIn("CreateShortcut", text)
		self.assertIn("start_bosshunter.ps1", text)
		self.assertIn('GetFolderPath("Desktop")', text)
		self.assertIn("-WindowStyle Hidden", text)
		self.assertNotIn("C:\\Users\\123", text)

	def test_skip_chrome_guards_chrome_discovery(self):
		text = LAUNCHER.read_text(encoding="utf-8")
		guard_index = text.index("if (-not $SkipChrome)")
		discovery_index = text.index("$ChromeCandidates = @()")
		throw_index = text.index("Could not find Google Chrome.")
		self.assertLess(guard_index, discovery_index)
		self.assertLess(guard_index, throw_index)

	def test_user_data_dir_argument_is_quoted_for_spaces(self):
		text = LAUNCHER.read_text(encoding="utf-8")
		self.assertEqual(text.count('"--user-data-dir=`"$ChromeProfile`""'), 2)
		self.assertNotIn('"--user-data-dir=$ChromeProfile"', text)

	def test_launcher_only_reports_ready_after_health_check(self):
		text = LAUNCHER.read_text(encoding="utf-8")
		# The hidden web process must prove it is BossHunter (not another program
		# on port 8686) before the launcher opens the page or claims success.
		self.assertIn("$WebReady = $false", text)
		self.assertIn('Invoke-RestMethod -Uri "http://127.0.0.1:8686/api/health"', text)
		self.assertIn('$Health.status -eq "ok"', text)
		self.assertIn("$WebReady = $true", text)
		self.assertNotIn('Invoke-WebRequest -Uri "http://127.0.0.1:8686/"', text)
		failure_index = text.index("if (-not $WebReady)")
		warning_index = text.index("Write-Warning", failure_index)
		exit_index = text.index("exit 1", failure_index)
		open_index = text.index('"http://127.0.0.1:8686"', failure_index)
		ready_index = text.index("BossHunter is ready", failure_index)
		self.assertLess(warning_index, exit_index)
		self.assertLess(exit_index, open_index)
		self.assertLess(exit_index, ready_index)

	def test_chrome_profile_base_falls_back_when_localappdata_is_unset(self):
		for path in (LAUNCHER, DIST_LAUNCHER):
			with self.subTest(path=path.name):
				text = path.read_text(encoding="utf-8-sig")
				self.assertNotIn('Join-Path $env:LOCALAPPDATA "BossHunterChrome"', text)
				self.assertIn("$ChromeProfileBase = $env:LOCALAPPDATA", text)
				local_index = text.index("$ChromeProfileBase = $env:LOCALAPPDATA")
				temp_index = text.index("$ChromeProfileBase = $env:TEMP")
				profile_index = text.index("$ChromeProfileBase = $env:USERPROFILE")
				join_index = text.index('Join-Path $ChromeProfileBase "BossHunterChrome"')
				self.assertLess(local_index, temp_index)
				self.assertLess(temp_index, profile_index)
				self.assertLess(profile_index, join_index)


if __name__ == "__main__":
	unittest.main()
