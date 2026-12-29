# macOS one-click launcher

BossHunter includes optional shell helpers for macOS users who want a double-click entry that opens the dedicated Chrome profile and the local workbench together. It mirrors the Windows launcher in `scripts/windows/`.

## Install

Install BossHunter first (see the macOS install section of [QUICKSTART.md](QUICKSTART.md) — a virtual environment is required due to PEP 668):

```bash
cd BossHunter
python3 -m venv .venv
source .venv/bin/activate
npm --prefix src/bosshunter/web/frontend ci
npm --prefix src/bosshunter/web/frontend run build
pip install -e .
```

From the repository root, either run:

```bash
./scripts/macos/install_launcher.command
```

or double-click `scripts/macos/install_launcher.command` in Finder. This creates a `BossHunter.command` file on the current user's Desktop. The launcher writes absolute paths to this repository checkout (re-run the installer if you move the repository) and does not store API keys, passwords, or recruitment-platform credentials.

If the repository was downloaded from the internet rather than cloned with git, macOS quarantine may block the scripts on first run. The installer clears the quarantine flag for its own launcher pair; if Gatekeeper still refuses, run `xattr -d com.apple.quarantine scripts/macos/start_bosshunter.sh` once from the repository root.

## Use

Double-click `BossHunter.command` on the Desktop. A Terminal window will open and the launcher will:

1. Open a dedicated Chrome profile (`~/.bosshunter-chrome`) with `--remote-debugging-port=9222` and navigate to BOSS直聘. Chrome 136+ ignores the debugging port on the default profile, which is why the dedicated `--user-data-dir` is mandatory.
2. Start the local BossHunter Browser Runtime and run the connection check.
3. Start the local workbench at `http://127.0.0.1:8686` and open it in the same dedicated Chrome profile.

Log in manually in the dedicated Chrome profile when required. The launcher does not submit applications or bypass the project's manual confirmation safeguards.

## Options

```bash
./scripts/macos/start_bosshunter.sh --skip-chrome              # reuse an already-running debug browser
./scripts/macos/start_bosshunter.sh --python-path <path>       # force a specific interpreter (e.g. a venv python)
./scripts/macos/start_bosshunter.sh --browser "Microsoft Edge" # choose a specific browser app or executable path
```

To build the native double-click `BossHunter.app` on the Desktop bound to Microsoft Edge:

```bash
./scripts/macos/create_macos_app.sh --browser "/Applications/Microsoft Edge.app"
```

Set `BOSS_HUNTER_CHROME` to point at a non-standard browser app path.

## Stop

To stop the background workbench and CDP proxy services cleanly, run:

```bash
./scripts/macos/stop_bosshunter.sh
```

Or double-click the desktop `BossHunter.app` and choose **关闭退出**.
