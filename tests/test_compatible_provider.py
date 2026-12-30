import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from controllers.ai import AIService
from includes.config.config_parser import parse_config_xml
from includes.network import make_request


class ProviderTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "config.xml"
        self.path.write_text("""
        <config>
          <Gateway protocol="openai-compatible">
            <URL>https://example.test/v1/chat/completions</URL>
            <KEY_ENV>GATEWAY_KEY</KEY_ENV>
            <MODELS>
              <MODEL name="team/custom" timeout="17"/>
              <MODEL name="team/gemini-example"/>
              <MODEL name="team/claude-example"/>
            </MODELS>
          </Gateway>
        </config>
        """)

    @patch("includes.network.request_handler.requests.post")
    def test_dropdown_through_chat_response(self, post):
        with patch("includes.config.config_parser.get_resource_root", return_value=self.root):
            service = AIService()
        self.addCleanup(service.executor.shutdown)
        post.return_value.json.return_value = {"choices": [{"message": {"content": "OK"}}]}
        post.return_value.status_code = 200
        manager = service.model_manager
        self.assertEqual(manager.available_models[1:], ["team/custom", "team/gemini-example", "team/claude-example"])
        with patch.dict(os.environ, {"GATEWAY_KEY": "demo"}):
            for index, name in enumerate(manager.available_models[1:], 1):
                service.clear_conversation_history()
                self.assertTrue(manager.set_model_by_index(index))
                self.assertEqual(service.send_question("你好"), ("OK", "你好", None, name))
                args, kwargs = post.call_args
                self.assertEqual(args, ("https://example.test/v1/chat/completions",))
                self.assertEqual(kwargs["headers"]["Authorization"], "Bearer demo")
                self.assertEqual(kwargs["json"]["model"], name)
                self.assertEqual(kwargs["json"]["messages"][0]["content"], "你好")
                if index == 1:
                    self.assertEqual(kwargs["timeout"], 17)

    @patch("includes.network.request_handler.requests.post")
    def test_missing_variable_stops_before_request(self, post):
        provider = parse_config_xml(self.path)[0]["Gateway"]
        with patch.dict(os.environ, {"GATEWAY_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "GATEWAY_KEY"):
                make_request(provider, provider.models["team/custom"], "team/custom", {})
        post.assert_not_called()

    @patch("includes.network.request_handler.requests.post")
    def test_existing_protocols(self, post):
        for name in ["gpt-demo", "deepseek-chat", "claude-demo", "gemini-test"]:
            self.path.write_text(f"""<config><Existing>
              <URL>https://example.test/</URL><KEY>demo</KEY>
              <MODELS><MODEL name="{name}" max_tokens="32"/></MODELS>
            </Existing></config>""")
            provider = parse_config_xml(self.path)[0]["Existing"]
            make_request(provider, provider.models[name], name, {"messages": []})
            args, kwargs = post.call_args
            if name.startswith("gemini"):
                self.assertIn("generateContent", args[0])
                self.assertIn("contents", kwargs["json"])
            elif name.startswith("claude"):
                self.assertEqual(kwargs["headers"]["x-api-key"], "demo")
                self.assertEqual(kwargs["json"]["max_tokens"], 32)
            else:
                self.assertEqual(kwargs["headers"]["Authorization"], "Bearer demo")
