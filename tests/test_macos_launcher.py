from pathlib import Path
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest


def _free_port() -> int:
	with socket.socket() as sock:
		sock.bind(("127.0.0.1", 0))
		return int(sock.getsockname()[1])


REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = REPO_ROOT / "scripts" / "macos" / "start_bosshunter.sh"
INSTALLER = REPO_ROOT / "scripts" / "macos" / "install_launcher.command"
# The launcher supports any Chromium-based browser on macOS; the PATH-shim test
# uses --skip-chrome so it can run wherever bash is available.
_CHROMIUM_INSTALLED = any(
	(base / app_name).is_dir()
	for base in (Path("/Applications"), Path.home() / "Applications")
	for app_name in (
		"Google Chrome.app",
		"Microsoft Edge.app",
		"Chromium.app",
		"Brave Browser.app",
		"Vivaldi.app",
		"Opera.app",
		"ego lite.app",
	)
)


class MacOSLauncherTests(unittest.TestCase):
	def test_launcher_is_portable_and_opens_both_services(self):
		text = LAUNCHER.read_text(encoding="utf-8")
		self.assertIn("#!/bin/bash", text)
		self.assertIn("BASH_SOURCE", text)
		self.assertIn("bosshunter.main", text)
		self.assertIn("--python-path", text)
		self.assertIn("command -v bosshunter", text)
		self.assertIn("remote-debugging-port=9222", text)
		self.assertIn("--user-data-dir", text)
		self.assertIn("http://127.0.0.1:8686", text)
		self.assertIn("web --no-open", text)
		# Interpreter and prefix must expand as quoted arrays so that paths with
		# spaces survive word splitting (review fix on PR for #236). The prefix
		# uses the ${name[@]+...} form because `bosshunter` on PATH leaves it as
		# an empty array, and `set -u` on macOS bash 3.2 aborts on that (#293).
		self.assertIn('"${RUNNER[@]}" ${RUNNER_PREFIX[@]+"${RUNNER_PREFIX[@]}"}', text)
		self.assertNotIn('"${RUNNER[@]}" "${RUNNER_PREFIX[@]}"', text)
		self.assertNotIn("$RUNNER $RUNNER_PREFIX", text)
		self.assertNotIn("shellcheck disable=SC2086", text)
		# Dedicated profile is mandatory: Chrome 136+ blocks debug ports on it.
		self.assertIn(".bosshunter-chrome", text)
		self.assertEqual(text.count("curl -fsS --noproxy '127.0.0.1,localhost' --max-time 2"), 2)
		self.assertIn('if [ -f "$CHROME_APP" ]; then', text)
		self.assertNotIn("/Users/pikachu", text)

	def test_installer_creates_a_double_click_entry(self):
		text = INSTALLER.read_text(encoding="utf-8")
		self.assertIn("#!/bin/bash", text)
		self.assertIn("BASH_SOURCE", text)
		self.assertIn("start_bosshunter.sh", text)
		self.assertIn("$HOME/Desktop", text)
		self.assertIn("BossHunter.command", text)
		self.assertIn("chmod +x", text)
		self.assertNotIn("/Users/pikachu", text)

	# Git checkouts on Windows do not restore the executable bit, and the
	# launcher under test is a POSIX shell script — both cases are meaningless
	# there, so skip instead of failing for platform reasons.
	@unittest.skipIf(sys.platform == "win32", "executable bit is not preserved on Windows checkouts")
	def test_launcher_scripts_are_executable(self):
		for script in (LAUNCHER, INSTALLER):
			mode = script.stat().st_mode
			self.assertTrue(mode & 0o100, f"{script.name} is not executable")

	@unittest.skipIf(sys.platform == "win32", "launches /bin/bash scripts, unavailable on Windows")
	def test_runner_handles_spaces_in_interpreter_path(self):
		"""Fake interpreter under a space-containing directory must receive intact argv."""
		with tempfile.TemporaryDirectory(prefix="Job Search ") as tmp:
			fake_python = Path(tmp) / "My Env" / "python"
			fake_python.parent.mkdir()
			log_path = Path(tmp) / "argv.log"
			fake_python.write_text(
				"#!/bin/bash\n"
				f"printf '%s\\n' \"$0\" \"$@\" >> '{log_path}'\n",
				encoding="utf-8",
			)
			os.chmod(fake_python, 0o755)
			# macOS tempdirs live behind the /var -> /private/var symlink; hand the
			# launcher the canonical path so argv equality checks are meaningful.
			resolved_python = str(fake_python.resolve())
			env = dict(os.environ)
			env["BOSSHUNTER_WEB_PORT"] = str(_free_port())
			env["BOSSHUNTER_BROWSER_PROXY_PORT"] = str(_free_port())
			env["BOSSHUNTER_DEBUG_PORT"] = str(_free_port())
			env["BOSSHUNTER_STATE_FILE"] = str(Path(tmp) / "state.json")

			proc = subprocess.Popen(
				[
					"/bin/bash",
					str(LAUNCHER),
					"--skip-chrome",
					"--python-path",
					resolved_python,
				],
				stdout=subprocess.DEVNULL,
				stderr=subprocess.DEVNULL,
				env=env,
			)
			try:
				calls = self._wait_for_calls(log_path)
			finally:
				proc.terminate()
				proc.wait(timeout=15)

			# Each call logs one argv per line; the interpreter path must never
			# be word-split and both invocations must be present.
			self.assertIn("connect", calls)
			self.assertIn("--no-open", calls)
			self.assertEqual(calls.count("web"), 1)
			self.assertEqual(calls.count("-m"), 2)
			self.assertEqual(calls.count("bosshunter.main"), 2)
			self.assertEqual(calls.count(resolved_python), 2)

	@unittest.skipUnless(
		_CHROMIUM_INSTALLED,
		"no supported macOS Chromium browser installed",
	)
	def test_runner_on_path_leaves_no_prefix_and_still_runs(self):
		"""`bosshunter` on PATH needs no `-m` prefix, so the prefix array is empty.

		macOS ships bash 3.2 where `set -u` aborts on an empty array expansion, so
		this branch used to exit 1 with `RUNNER_PREFIX[@]: unbound variable` after
		`source .venv/bin/activate` — the path the docs recommend. Cover it by
		putting a `bosshunter` shim on PATH and passing no `--python-path`.
		"""
		with tempfile.TemporaryDirectory(prefix="bh path ") as tmp:
			shim_dir = Path(tmp) / "bin"
			shim_dir.mkdir()
			log_path = Path(tmp) / "argv.log"
			shim = shim_dir / "bosshunter"
			shim.write_text(
				"#!/bin/bash\n"
				f"printf '%s\\n' \"$0\" \"$@\" >> '{log_path}'\n",
				encoding="utf-8",
			)
			os.chmod(shim, 0o755)

			env = dict(os.environ)
			env["PATH"] = f"{shim_dir}{os.pathsep}{env.get('PATH', '')}"
			env["BOSSHUNTER_WEB_PORT"] = str(_free_port())
			env["BOSSHUNTER_BROWSER_PROXY_PORT"] = str(_free_port())
			env["BOSSHUNTER_DEBUG_PORT"] = str(_free_port())
			env["BOSSHUNTER_STATE_FILE"] = str(Path(tmp) / "state.json")
			# A repo-relative .venv would win over python3 but not over the PATH
			# shim, so the empty-prefix branch is the one actually exercised.
			proc = subprocess.Popen(
				["/bin/bash", str(LAUNCHER), "--skip-chrome"],
				stdout=subprocess.PIPE,
				stderr=subprocess.PIPE,
				text=True,
				env=env,
			)
			try:
				calls = self._wait_for_calls(log_path)
			finally:
				proc.terminate()
				proc.wait(timeout=15)
			_, stderr = proc.communicate(timeout=15)

			self.assertNotIn("unbound variable", stderr)
			self.assertIn("connect", calls)
			self.assertIn("--no-open", calls)
			# No `-m bosshunter.main` prefix: the shim is invoked directly.
			self.assertNotIn("-m", calls)
			self.assertEqual(calls.count(str(shim)), 2)

	@staticmethod
	def _wait_for_calls(log_path, timeout=30):
		deadline = time.monotonic() + timeout
		while time.monotonic() < deadline:
			if log_path.exists():
				lines = log_path.read_text(encoding="utf-8").splitlines()
				if "--no-open" in lines:
					return lines
			time.sleep(0.2)
		return []


if __name__ == "__main__":
	unittest.main()
