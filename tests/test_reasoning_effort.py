import json
import unittest
from unittest.mock import patch

import httpx

from bosshunter.ai import credentials, greeter, reasoning, scorer
from bosshunter.ai.credentials import AIRequestError, call_anthropic_text


class ReasoningEffortTests(unittest.TestCase):
    def setUp(self):
        self.config = {"ai": {
            "service": "custom", "provider": "openai_compatible",
            "base_url": "https://gateway.example/v1", "model": "vendor/model",
            "api_key": "private-key", "thinking": "auto",
        }}
        self.ai = self.config["ai"]
        self.request = httpx.Request("POST", "https://gateway.example/v1/chat/completions")
        self.ok = httpx.Response(200, request=self.request, json={"choices": [{"message": {"content": "ok"}}]})
        self.rejected = httpx.Response(400, request=self.request, json={
            "error": {"message": "unsupported reasoning_effort (private-error)"},
        })
        for target, key, value in [
            (reasoning, "_latest", {}), (credentials, "_THINKING_REJECTED_CACHE", set()),
        ]:
            patcher = patch.object(target, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_real_task_entry_points_override_or_inherit_independently(self):
        self.ai.update(reasoning_effort="low", greeting_reasoning_effort="high",
                       greeting_review_reasoning_effort="medium", thinking_budget=32768)
        with patch.object(httpx, "post", return_value=self.ok) as post:
            self.assertEqual(greeter._call_claude("private-resume", self.config), "ok")
            greeter._call_claude("review", self.config, purpose="greeting_review")
            scorer._call_claude("score", self.config)
            self.ai["scoring_reasoning_effort"] = "default"
            scorer._call_claude("score", self.config)
        bodies = [call.kwargs["json"] for call in post.call_args_list]
        self.assertEqual([body.get("reasoning_effort") for body in bodies], ["high", "medium", "low", None])
        for body in bodies[:3]:
            self.assertNotIn("thinking", body)
            self.assertNotIn("temperature", body)
        self.assertEqual(bodies[0]["max_tokens"], 8192)
        self.assertEqual(bodies[-1]["thinking"], {"type": "disabled"})
        records = reasoning.reasoning_diagnostics()
        self.assertEqual(len(records), 3)
        self.assertNotIn("private", json.dumps(records))
        self.assertEqual(records[0]["status"], "unconfirmed")

    def test_levels_are_mapped_for_the_resolved_model(self):
        for model, requested, sent in [
            ("gpt-5.2", "max", "xhigh"), ("deepseek-v4-pro", "max", "max"),
            ("deepseek-v4-flash", "medium", "high"),
        ]:
            with self.subTest(model=model), patch.object(httpx, "post", return_value=self.ok) as post:
                self.ai.update(model=model, reasoning_effort=requested, thinking="enabled")
                call_anthropic_text("prompt", self.config, 1024)
                self.assertEqual(post.call_args.kwargs["json"]["reasoning_effort"], sent)
                row = reasoning.reasoning_diagnostics()[0]
                self.assertEqual((row["model"], row["requested"], row["value"]), (model, requested, sent))

    def test_anthropic_adaptive_thinking_uses_messages_format(self):
        import anthropic

        if issubclass(anthropic.DefaultHttpxClient, httpx.Client):
            transport = httpx
        else:
            import httpx2 as transport

        self.ai.update(service="anthropic", provider="anthropic", model="claude-sonnet-4-6",
                       base_url="", reasoning_effort="max", thinking="enabled")
        bodies = []

        def handle(request):
            bodies.append(json.loads(request.content))
            return transport.Response(200, json={
                "type": "message", "id": "msg_test", "role": "assistant", "model": self.ai["model"],
                "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            })

        with (
            transport.Client(transport=transport.MockTransport(handle)) as client,
            patch.dict("os.environ", {"HTTP_PROXY": "http://localhost:1234"}, clear=True),
            patch.object(anthropic, "DefaultHttpxClient", return_value=client),
        ):
            self.assertEqual(call_anthropic_text("prompt", self.config, 4096), "ok")
        self.assertNotIn("reasoning_effort", bodies[0])
        self.assertEqual(bodies[0]["thinking"], {"type": "adaptive"})
        self.assertEqual(bodies[0]["output_config"], {"effort": "max"})
        self.assertEqual(reasoning.reasoning_diagnostics()[0]["parameter"], "output_config.effort")

    def test_auth_errors_remain_auth_errors_and_do_not_expose_provider_text(self):
        self.ai["greeting_reasoning_effort"] = "medium"
        denied = httpx.Response(401, request=self.request, json={"error": {"message": "private reasoning_effort"}})
        with patch.object(httpx, "post", return_value=denied) as post:
            with self.assertRaises(AIRequestError) as caught:
                call_anthropic_text("private prompt", self.config, 100, purpose="greeting")
            self.assertEqual(caught.exception.kind, "auth")
            self.assertNotIn("private", str(caught.exception) + json.dumps(reasoning.reasoning_diagnostics()))
            post.assert_called_once()

    def test_local_tools_do_not_receive_remote_effort_parameters(self):
        self.ai.update(service="codex_cli", provider="local_cli", reasoning_effort="low")
        with patch("bosshunter.ai.local_cli.call_local_text") as local:
            with self.assertRaisesRegex(AIRequestError, "本机 AI"):
                call_anthropic_text("prompt", self.config, 1024)
            local.assert_not_called()

    def test_unsupported_level_and_conflicting_modes_do_not_send(self):
        with patch.object(httpx, "post") as post:
            for mode, level in [("auto", "max"), ("off", "low"), ("disabled", "high")]:
                self.ai.update(thinking=mode, reasoning_effort=level)
                with self.assertRaises(AIRequestError) as caught:
                    call_anthropic_text("prompt", self.config, 1024)
                self.assertEqual(caught.exception.kind, "unsupported_effort")
                self.assertIsNone(reasoning.reasoning_diagnostics()[0]["parameter"])
            post.assert_not_called()

    def test_explicit_rejection_does_not_downgrade_or_poison_auto(self):
        self.ai.update(reasoning_effort="high")
        with patch.object(httpx, "post", side_effect=[self.rejected, self.ok]) as post:
            with self.assertRaisesRegex(AIRequestError, "reasoning_effort=high") as caught:
                call_anthropic_text("private-resume", self.config, 1024)
            self.assertEqual(post.call_count, 1)
            row = reasoning.reasoning_diagnostics()[0]
            self.assertEqual(row["status"], "unsupported_effort")
            self.assertFalse(row["fallback"])
            self.assertNotIn("private", str(caught.exception) + json.dumps(row))
            self.assertFalse(credentials._THINKING_REJECTED_CACHE)

    def test_structured_param_identifies_rejected_effort_without_leaking_error_body(self):
        self.ai.update(model="gpt-5.2", reasoning_effort="max")
        for status in (400, 422):
            rejected = httpx.Response(status, request=self.request, json={"error": {
                "param": "reasoning_effort", "code": "unsupported_value",
                "message": "Unsupported value: 'xhigh' (private-error)",
            }})
            with self.subTest(status=status), patch.object(httpx, "post", return_value=rejected) as post:
                with self.assertRaisesRegex(AIRequestError, "reasoning_effort=xhigh") as caught:
                    call_anthropic_text("private prompt", self.config, 1024)
                post.assert_called_once()
                row = reasoning.reasoning_diagnostics()[0]
                self.assertEqual((row["status"], row["fallback"]), ("unsupported_effort", False))
                self.assertNotIn("private", str(caught.exception) + json.dumps(row))

    def test_failed_default_request_replaces_previous_explicit_diagnostics(self):
        denied = httpx.Response(401, request=self.request, json={"error": {"message": "private-error"}})
        invalid = httpx.Response(200, request=self.request, text="private-error")
        for failure, kind in [(denied, "auth"), (invalid, "invalid_response"),
                              (httpx.ReadTimeout("private-error"), "network")]:
            with self.subTest(kind=kind), patch.object(httpx, "post", side_effect=[self.ok, failure]):
                self.ai.update(reasoning_effort="high", thinking="enabled")
                call_anthropic_text("prompt", self.config, 1024, purpose="greeting")
                self.ai.update(reasoning_effort="default", thinking="auto")
                with self.assertRaises(AIRequestError) as caught:
                    call_anthropic_text("private prompt", self.config, 1024, purpose="greeting")
                row = reasoning.reasoning_diagnostics()[0]
                self.assertEqual(row["status"], kind)
                self.assertEqual(row["status"], caught.exception.kind)
                self.assertEqual((row["mode"], row["fallback"]), ("auto", False))
                for key in ("parameter", "value", "requested"):
                    self.assertIsNone(row[key])
                self.assertNotIn("private", json.dumps(row))

    def test_failed_fallback_records_final_error_and_does_not_cache_it(self):
        with (
            patch.object(httpx, "post", side_effect=[self.rejected, httpx.ReadTimeout("timeout")]),
            self.assertRaises(AIRequestError),
        ):
            call_anthropic_text("prompt", self.config, 1024)
        row = reasoning.reasoning_diagnostics()[0]
        self.assertEqual((row["status"], row["fallback"]), ("network", True))
        self.assertFalse(credentials._THINKING_REJECTED_CACHE)

    def test_anthropic_rejection_and_default_failure_update_the_same_task(self):
        self.ai.update(service="anthropic", provider="anthropic", model="claude-sonnet-4-6",
                       reasoning_effort="max", base_url="")
        rejected = httpx.Response(422, request=self.request, json={
            "error": {"param": "output_config.effort", "message": "Unsupported value"},
        })
        with (
            patch.dict("os.environ", {}, clear=True),
            patch("anthropic.Anthropic") as sdk,
        ):
            sdk.return_value.messages.create.side_effect = [
                httpx.HTTPStatusError("rejected", request=self.request, response=rejected),
                httpx.ReadTimeout("timeout"),
            ]
            with self.assertRaisesRegex(AIRequestError, "output_config.effort=max"):
                call_anthropic_text("prompt", self.config, 1024, purpose="greeting")
            self.ai["reasoning_effort"] = "default"
            with self.assertRaisesRegex(AIRequestError, "network"):
                call_anthropic_text("prompt", self.config, 1024, purpose="greeting")
        row, = reasoning.reasoning_diagnostics()
        self.assertEqual((row["status"], row["parameter"], row["requested"]), ("network", None, None))

    def test_auto_fallback_and_cached_fallback_visible_without_affecting_explicit_level(self):
        with patch.object(httpx, "post", side_effect=[self.rejected, self.ok, self.ok, self.ok]) as post:
            for _ in range(2):
                call_anthropic_text("prompt", self.config, 1024)
                self.assertTrue(reasoning.reasoning_diagnostics()[0]["fallback"])
            self.ai["reasoning_effort"] = "medium"
            call_anthropic_text("prompt", self.config, 1024)
            self.assertFalse(reasoning.reasoning_diagnostics()[0]["fallback"])
            self.assertEqual(post.call_args.kwargs["json"]["reasoning_effort"], "medium")
