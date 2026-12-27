import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from threading import Event
from unittest.mock import patch

from bosshunter.ai import local_cli
from bosshunter.ai.credentials import AIRequestError, call_anthropic_text, get_ai_api_key
from bosshunter.cancellation import OperationCancelled
from bosshunter.config import credentials_path_for, load_config, save_config
from bosshunter.web import server
from bosshunter.web.preflight import _check_ai_connection

FAKE_CLI = '''import json, sys, time
from pathlib import Path
args = sys.argv[1:]
prompt = sys.stdin.buffer.read().decode("utf-8")
if prompt == "fail":
    print("sensitive-provider-error", file=sys.stderr)
    sys.exit(1)
if prompt == "wait":
    time.sleep(30)
reply = "BOSSHUNTER_AI_OK" if "Reply with exactly" in prompt else prompt
if prompt == "bad-encoding":
    Path(args[args.index("--output-last-message") + 1]).write_bytes(b"\\xef\\xbb\\xbf{\\"score\\": 90}\\xff")
    sys.exit(0)
if prompt == "huge-answer":
    Path(args[args.index("--output-last-message") + 1]).write_bytes(b"x" * (16 * 1024 * 1024 + 1))
    sys.exit(0)
if prompt == "unreadable-answer":
    answer = Path(args[args.index("--output-last-message") + 1])
    answer.write_text("ok", encoding="utf-8")
    answer.chmod(0)
    sys.exit(0)
if prompt == "bom-json":
    if "--output-last-message" in args:
        Path(args[args.index("--output-last-message") + 1]).write_bytes(b"\\xef\\xbb\\xbfok")
    else:
        sys.stdout.buffer.write(b"\\xef\\xbb\\xbf" + json.dumps({"result": "ok"}).encode())
    sys.exit(0)
if "--output-last-message" in args:
    Path(args[args.index("--output-last-message") + 1]).write_text(reply, encoding="utf-8")
else:
    print(json.dumps({"result": reply}))
'''


class LocalAiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        environment_patch = patch.dict("os.environ", {"CODEX_CLI_PATH": "", "CODEX_HOME": str(self.root)})
        environment_patch.start()
        self.addCleanup(environment_patch.stop)
        script = self.root / "fake_cli.py"
        script.write_text(FAKE_CLI, encoding="utf-8")
        self.command = [sys.executable, str(script)]
        self.command_patch = patch.object(local_cli, "_command", return_value=self.command)
        self.command_patch.start()
        self.addCleanup(self.command_patch.stop)
        self.config = {"ai": {"service": "codex_cli", "provider": "local_cli", "model": ""}}
        old_base = server.BASE_DIR
        server.set_base_dir(self.root)
        self.addCleanup(server.set_base_dir, old_base)

    def request(self, path, body=None, overrides=None):
        payload = json.dumps(body).encode() if body is not None else b""
        environ = {
            "REMOTE_ADDR": "127.0.0.1", "HTTP_HOST": "127.0.0.1:8686",
            "REQUEST_METHOD": "POST" if body is not None else "GET",
            "PATH_INFO": path, "QUERY_STRING": "", "SERVER_NAME": "127.0.0.1",
            "SERVER_PORT": "8686", "wsgi.version": (1, 0), "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(payload), "wsgi.errors": io.StringIO(),
            "wsgi.multithread": False, "wsgi.multiprocess": False, "wsgi.run_once": False,
            "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(payload)),
        }
        environ.update(overrides or {})
        status = []
        def start_response(value, headers, exc_info=None):
            status.append(value)
        response = server.app(environ, start_response)
        try:
            text = b"".join(response).decode()
        finally:
            if hasattr(response, "close"):
                response.close()
        return int(status[0].split()[0]), text

    def test_probe_authorization_and_unicode_text_dispatch_for_both_tools(self):
        for service in local_cli.LOCAL_SERVICES:
            with self.subTest(service=service):
                self.config["ai"] = {"service": service, "provider": "local_cli", "model": ""}
                self.assertFalse(local_cli.local_ai_authorized(self.config))
                with self.assertRaises(AIRequestError):
                    call_anthropic_text("简历正文", self.config, 100)
                self.config["ai"]["local_cli_grant"] = local_cli.verify_local_ai(self.config)
                self.assertTrue(local_cli.local_ai_authorized(self.config))
                self.assertEqual(call_anthropic_text("简历正文", self.config, 100), "简历正文")
                self.assertIsNone(get_ai_api_key(self.config))

    def test_probe_and_generation_only_inherit_the_selected_cli_login_environment(self):
        overrides = dict.fromkeys((
            "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL",
            "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
            "CLAUDE_CODE_USE_FOUNDRY", "AWS_BEARER_TOKEN_BEDROCK", "GOOGLE_APPLICATION_CREDENTIALS",
            "OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY", "CODEX_SESSION_ID", "CLAUDECODE",
            "NODE_OPTIONS", "HTTPS_PROXY", "http_proxy", "ALL_PROXY", "unrelated_secret",
        ), "test-only")
        profiles = {"CODEX_HOME": str(self.root / "codex"), "CLAUDE_CONFIG_DIR": str(self.root / "claude")}
        system = {"PATH": "test-path", "HOME": str(self.root), "USERPROFILE": str(self.root)}
        for service, profile in (("claude_cli", "CLAUDE_CONFIG_DIR"), ("codex_cli", "CODEX_HOME")):
            with (
                self.subTest(service=service),
                patch.dict(os.environ, {**overrides, **profiles, **system}, clear=True),
                patch.object(local_cli.subprocess, "Popen") as launch,
            ):
                process = launch.return_value
                process.returncode = 0
                process.poll.return_value = 0

                def respond(input, timeout):
                    args = launch.call_args.args[0]
                    reply = local_cli.PROBE_REPLY if local_cli.PROBE_REPLY in input else input
                    if "--output-last-message" in args:
                        Path(args[args.index("--output-last-message") + 1]).write_text(reply, encoding="utf-8")
                    return json.dumps({"result": reply}), ""

                process.communicate.side_effect = respond
                self.config["ai"]["service"] = service
                self.config["ai"]["local_cli_grant"] = local_cli.verify_local_ai(self.config)
                os.environ["ANTHROPIC_BASE_URL"] = "https://changed.invalid"
                self.assertEqual(local_cli.call_local_text("hello", self.config), "hello")
                self.assertEqual(launch.call_count, 2)
                for call in launch.call_args_list:
                    self.assertEqual(call.kwargs["env"], {**system, profile: profiles[profile]})
                self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "test-only")
                os.environ[profile] = str(self.root / "different-login")
                self.assertFalse(local_cli.local_ai_authorized(self.config))

    def test_corrupt_config_or_credentials_blocks_an_existing_task(self):
        self.config["ai"]["local_cli_grant"] = local_cli.verify_local_ai(self.config)
        for path in (server.CONFIG_PATH, credentials_path_for(server.CONFIG_PATH)):
            with self.subTest(path=path):
                save_config(self.config, server.CONFIG_PATH)
                snapshot = load_config(server.CONFIG_PATH)
                path.write_text("ai: [", encoding="utf-8")
                self.assertFalse(local_cli.local_ai_authorized(snapshot))
                self.assertEqual(_check_ai_connection(snapshot, True)[0]["status"], "error")
                with patch.object(local_cli, "_invoke") as invoke, self.assertRaises(AIRequestError):
                    local_cli.call_local_text("blocked", snapshot)
                invoke.assert_not_called()

    def test_same_size_replacement_with_preserved_mtime_invalidates_grant(self):
        self.config["ai"]["local_cli_grant"] = local_cli.verify_local_ai(self.config)
        script = Path(self.command[-1])
        stat = script.stat()
        script.write_bytes(script.read_bytes().replace(b"fail", b"oops"))
        os.utime(script, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertFalse(local_cli.local_ai_authorized(self.config))

    def test_unexpected_probe_response_does_not_authorize(self):
        with (
            patch.object(local_cli, "_invoke", return_value="some unrelated text"),
            self.assertRaises(AIRequestError),
        ):
            local_cli.verify_local_ai(self.config)
        self.assertFalse(local_cli.local_ai_authorized(self.config))

    def test_changed_model_or_installation_invalidates_grant(self):
        self.config["ai"]["local_cli_grant"] = local_cli.verify_local_ai(self.config)
        self.config["ai"]["model"] = "other-model"
        self.assertFalse(local_cli.local_ai_authorized(self.config))
        self.config["ai"]["model"] = ""
        Path(self.command[-1]).write_text(FAKE_CLI + "\n# new version", encoding="utf-8")
        self.assertFalse(local_cli.local_ai_authorized(self.config))

    def test_failed_process_output_is_not_exposed(self):
        self.config["ai"]["local_cli_grant"] = local_cli.verify_local_ai(self.config)
        with self.assertRaises(AIRequestError) as raised:
            local_cli.call_local_text("fail", self.config)
        self.assertNotIn("sensitive-provider-error", str(raised.exception))

    def test_timeout_and_cancellation_kill_started_process(self):
        original_popen = subprocess.Popen
        processes = []
        def launch(*args, **kwargs):
            process = original_popen(*args, **kwargs)
            if args[0][:2] == self.command:
                processes.append(process)
            return process
        with patch.object(local_cli.subprocess, "Popen", side_effect=launch):
            with self.assertRaises(AIRequestError):
                local_cli._invoke("wait", self.config, local_cli._prepare_launch(self.config), 0.1)
            self.assertIsNotNone(processes[-1].poll())
            event = Event()
            self.config["_workbench_stop_event"] = event
            def cancel_after_start(*args, **kwargs):
                process = launch(*args, **kwargs)
                event.set()
                return process
            with (
                patch.object(local_cli.subprocess, "Popen", side_effect=cancel_after_start),
                self.assertRaises(OperationCancelled),
            ):
                local_cli._invoke("wait", self.config, local_cli._prepare_launch(self.config), 5)
            self.assertIsNotNone(processes[-1].poll())

    def test_prompt_uses_stdin_and_cli_restrictions_are_enabled(self):
        original_popen = subprocess.Popen
        for service in local_cli.LOCAL_SERVICES:
            self.config["ai"]["service"] = service
            with patch.object(local_cli.subprocess, "Popen", wraps=original_popen) as launch:
                result = local_cli._invoke("private-resume $(echo secret)", self.config,
                                           local_cli._prepare_launch(self.config), 5)
            self.assertEqual(result, "private-resume $(echo secret)")
            args = launch.call_args.args[0]
            self.assertFalse(launch.call_args.kwargs["shell"])
            self.assertNotIn("private-resume $(echo secret)", args)
            self.assertNotEqual(Path(launch.call_args.kwargs["cwd"]), Path.cwd())
            if service == "codex_cli":
                self.assertIn("read-only", args)
                self.assertIn("features.shell_tool=false", args)
                self.assertIn("--ignore-user-config", args)
            else:
                self.assertEqual(args[args.index("--tools") + 1], "")
                self.assertIn("--strict-mcp-config", args)
                self.assertIn("--no-session-persistence", args)

    def test_route_verifies_then_persists_private_grant_and_revocation_blocks_old_snapshot(self):
        save_config(self.config, server.CONFIG_PATH)
        status, body = self.request("/api/config/local-ai/authorize", {"confirm": True})
        self.assertEqual(status, 200, body)
        loaded = deepcopy(load_config(server.CONFIG_PATH))
        self.assertTrue(local_cli.local_ai_authorized(loaded))
        self.assertEqual(loaded["_local_ai_config_path"], str(server.CONFIG_PATH.resolve()))
        save_config(loaded, server.CONFIG_PATH)
        self.assertNotIn("_local_ai_config_path", server.CONFIG_PATH.read_text(encoding="utf-8"))
        grant = loaded["ai"]["local_cli_grant"]
        self.assertNotIn(grant, server.CONFIG_PATH.read_text(encoding="utf-8"))
        self.assertIn(grant, credentials_path_for(server.CONFIG_PATH).read_text(encoding="utf-8"))
        self.assertNotIn(grant, self.request("/api/config")[1])
        self.assertNotIn(grant, server._config_download_payload(loaded))
        self.assertNotIn("_local_ai_config_path", self.request("/api/config")[1])
        self.assertEqual(_check_ai_connection(loaded, True)[0]["status"], "pass")
        self.assertEqual(self.request("/api/config/local-ai/revoke", {})[0], 200)
        self.assertFalse(local_cli.local_ai_authorized(loaded))
        server._write_config(loaded)
        self.assertNotIn("local_cli_grant", load_config(server.CONFIG_PATH)["ai"])
        with self.assertRaises(AIRequestError):
            local_cli.call_local_text("old task snapshot", loaded)

    def test_unrelated_save_preserves_grant_but_model_change_removes_it(self):
        save_config(self.config, server.CONFIG_PATH)
        self.assertEqual(self.request("/api/config/local-ai/authorize", {"confirm": True})[0], 200)
        displayed = json.loads(self.request("/api/config")[1])
        displayed["ai"]["timeout_seconds"] = 100
        self.assertEqual(self.request("/api/config", displayed)[0], 200)
        self.assertTrue(local_cli.local_ai_authorized(load_config(server.CONFIG_PATH)))
        displayed["ai"]["model"] = "another-model"
        self.assertEqual(self.request("/api/config", displayed)[0], 200)
        self.assertNotIn("local_cli_grant", load_config(server.CONFIG_PATH)["ai"])

    def test_forged_grant_is_discarded_and_failed_probe_does_not_persist(self):
        save_config(self.config, server.CONFIG_PATH)
        forged = {"ai": {**self.config["ai"], "local_cli_grant": "forged", "local_cli_authorized": True}}
        self.assertNotIn("local_cli_grant", server._sanitize_config_for_write(forged)["ai"])
        with patch.object(server, "verify_local_ai", side_effect=AIRequestError("local_tool", "not logged in")):
            self.assertEqual(self.request("/api/config/local-ai/authorize", {"confirm": True})[0], 400)
        self.assertNotIn("local_cli_grant", load_config(server.CONFIG_PATH)["ai"])
        self.assertEqual(self.request("/api/config/local-ai/authorize", {})[0], 400)

    def test_config_change_during_probe_prevents_authorization(self):
        save_config(self.config, server.CONFIG_PATH)
        def changed(config):
            updated = {**config, "ai": {**config["ai"], "model": "changed"}}
            save_config(updated, server.CONFIG_PATH)
            return "outdated-grant"
        with patch.object(server, "verify_local_ai", side_effect=changed):
            self.assertEqual(self.request("/api/config/local-ai/authorize", {"confirm": True})[0], 409)
        self.assertNotIn("local_cli_grant", load_config(server.CONFIG_PATH)["ai"])

    def test_authorization_routes_require_loopback_and_same_origin(self):
        for override in ({"REMOTE_ADDR": "192.168.1.5"}, {"HTTP_HOST": "attacker.example"},
                         {"HTTP_ORIGIN": "https://attacker.example"}):
            for action in ("authorize", "revoke"):
                with self.subTest(override=override, action=action):
                    self.assertEqual(self.request(f"/api/config/local-ai/{action}", {"confirm": True}, override)[0], 403)

    def test_windows_npm_wrapper_is_replaced_with_node_argv(self):
        wrapper = self.root / "codex.cmd"
        wrapper.write_text("do not run this shell wrapper", encoding="utf-8")
        script = self.root / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        script.parent.mkdir(parents=True)
        script.write_text("// fake npm entry", encoding="utf-8")
        self.command_patch.stop()
        with patch.object(local_cli.shutil, "which", side_effect=[str(wrapper), sys.executable]):
            command = local_cli._command(self.config)
        self.assertEqual(command, [str(Path(sys.executable).resolve()), str(script.resolve())])

    def test_missing_tool_does_not_fall_back_to_api_credentials(self):
        self.command_patch.stop()
        self.config["ai"]["api_key"] = "unused-api-key"
        with patch.object(local_cli.shutil, "which", return_value=None), self.assertRaises(AIRequestError):
            call_anthropic_text("prompt", self.config, 100)
        self.assertIsNone(get_ai_api_key(self.config))

    def test_empty_codex_model_uses_configured_model_instead_of_cli_builtin_default(self):
        codex_home = self.root / "codex-home"
        codex_home.mkdir()
        settings = codex_home / "config.toml"
        settings.write_text('model = "account-supported-model" # current choice\n[hooks]\ncommand = "must-not-run"\n', encoding="utf-8")
        original_popen = subprocess.Popen
        with patch.dict("os.environ", {"CODEX_HOME": str(codex_home)}):
            with patch.object(local_cli.subprocess, "Popen", wraps=original_popen) as launch:
                self.assertEqual(local_cli._invoke("hello", self.config, local_cli._prepare_launch(self.config), 5), "hello")
            args = launch.call_args.args[0]
            self.assertEqual(args[args.index("--model") + 1], "account-supported-model")
            self.assertIn("--ignore-user-config", args)
            self.assertIn("features.apps=false", args)
            self.assertIn("features.remote_plugin=false", args)
            self.config["ai"]["local_cli_grant"] = local_cli.verify_local_ai(self.config)
            settings.write_text('model = "another-account-model"\n', encoding="utf-8")
            self.assertFalse(local_cli.local_ai_authorized(self.config))

    def test_explicit_model_wins_and_table_models_are_not_used_as_defaults(self):
        codex_home = self.root / "codex-home"
        codex_home.mkdir()
        (codex_home / "config.toml").write_text("# no root model\n[profiles.other]\nmodel = 'unselected-model'\n", encoding="utf-8")
        with patch.dict("os.environ", {"CODEX_HOME": str(codex_home)}):
            self.assertEqual(local_cli._prepare_launch(self.config).model, "")
            self.config["ai"]["model"] = "explicit-model"
            with patch.object(Path, "open", side_effect=AssertionError("must not read settings")):
                self.assertEqual(local_cli._prepare_launch(self.config).model, "explicit-model")

    def test_desktop_cli_is_preferred_to_an_older_global_npm_install(self):
        bundled = self.root / "codex.exe"
        bundled.write_bytes(b"test executable identity; do not execute")
        self.command_patch.stop()
        with (
            patch.dict("os.environ", {"CODEX_CLI_PATH": str(bundled)}),
            patch.object(local_cli.shutil, "which", side_effect=AssertionError("must not use global CLI")),
        ):
            self.assertEqual(local_cli._command(self.config), [str(bundled.resolve())])

    def test_terminal_model_failure_is_not_confused_with_startup_auth_warnings(self):
        error = local_cli._process_error("", 'WARN model cache 401\nERROR: {"message": "The model is not supported when using Codex with a ChatGPT account."}')
        self.assertEqual(error.kind, "local_model")
        self.assertNotIn("401", error.user_message)
        for output, kind in (("ERROR: not logged in; secret-value", "local_auth"),
                             ("error: unexpected argument '--new-flag'", "local_version"),
                             ("ERROR: insufficient_quota secret-value", "local_quota")):
            with self.subTest(kind=kind):
                error = local_cli._process_error("", output)
                self.assertEqual(error.kind, kind)
                self.assertNotIn("secret-value", error.user_message)

    def test_claude_error_result_does_not_become_final_text(self):
        error = local_cli._process_error('{"is_error":true,"result":"not logged in secret-value"}', "unrelated warning")
        self.assertEqual(error.kind, "local_auth")
        self.assertNotIn("secret-value", error.user_message)

    def test_codex_answer_with_bom_and_invalid_bytes_is_decoded_leniently(self):
        result = local_cli._invoke("bad-encoding", self.config,
                                   local_cli._prepare_launch(self.config), 5)
        self.assertTrue(result.startswith('{"score": 90}'), result)

    def test_oversized_codex_answer_is_rejected_instead_of_loaded_wholesale(self):
        with self.assertRaises(AIRequestError):
            local_cli._invoke("huge-answer", self.config,
                              local_cli._prepare_launch(self.config), 5)

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                     "chmod 0 does not block reads here")
    def test_unreadable_codex_answer_becomes_typed_error(self):
        with self.assertRaises(AIRequestError):
            local_cli._invoke("unreadable-answer", self.config,
                              local_cli._prepare_launch(self.config), 5)

    def test_bom_prefixed_output_is_not_treated_as_empty(self):
        for service in local_cli.LOCAL_SERVICES:
            with self.subTest(service=service):
                self.config["ai"]["service"] = service
                self.assertEqual(
                    local_cli._invoke("bom-json", self.config,
                                      local_cli._prepare_launch(self.config), 5),
                    "ok",
                )

    def test_local_service_without_model_uses_cli_default(self):
        save_config({"ai": {"service": "codex_cli"}}, server.CONFIG_PATH)
        loaded = load_config(server.CONFIG_PATH)
        self.assertEqual(loaded["ai"]["provider"], "local_cli")
        self.assertEqual(loaded["ai"]["model"], "")


if __name__ == "__main__":
    unittest.main()
