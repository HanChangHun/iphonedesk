"""The AI page of Settings, with fake CLIs. No real account is read."""

import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QComboBox, QLabel, QPushButton

from iphonedesk.chat_options import Account, claude_account, codex_account
from iphonedesk.ui.preferences import Switch
from tests.fixtures import WindowTestCase
from tests.test_chat import FakeProcess, isolated


class AccountTests(unittest.TestCase):
    def test_plans_read_like_the_names_users_know(self):
        for plan, shown in (
            ("plus", "Plus"),
            ("prolite", "Pro Lite"),
            ("self_serve_business_prolite", "Business (Pro Lite)"),
            ("enterprise_cbp_usage_based", "Enterprise (Cbp usage based)"),
            ("unknown", ""),
        ):
            data = {"type": "chatgpt", "email": "me@example.com", "planType": plan}
            self.assertEqual(codex_account(data, "0.180.0"), Account("me@example.com", shown, "", "0.180.0"))
        self.assertEqual(codex_account({"type": "apiKey"}).plan, "API key")
        self.assertEqual(codex_account(None), Account())
        data = {"apiProvider": "firstParty", "email": "me@example.com", "subscriptionType": "Claude Team"}
        self.assertEqual(
            claude_account({**data, "organization": "Lab"}, "2.1"),
            Account("me@example.com", "Claude Team", "Lab", "2.1"),
        )
        self.assertEqual(claude_account({"apiProvider": "bedrock"}).plan, "Amazon Bedrock")
        self.assertEqual(claude_account({"apiKeySource": "env"}).plan, "API key")


class AccountPageTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("iphonedesk.chat.ChatProcess", FakeProcess))
        self.enterContext(
            patch(
                "iphonedesk.claude.ChatProcess",
                side_effect=lambda parent, command_factory: FakeProcess(parent),
            )
        )
        self.enterContext(patch("iphonedesk.ui.accounts.threading.Thread"))
        self.open_window((446, 700))
        self.settings.value.side_effect = lambda name, default=None, **_: default
        self.window.show_preferences()
        self.page = self.window.preferences
        self.addCleanup(self.page.close)

    def open_ai(self):
        tabs = self.page.tabs
        tabs.setCurrentIndex([tabs.tabText(i) for i in range(tabs.count())].index("AI"))

    def shown(self):
        return [label.text() for label in self.page.ai_page.findChildren(QLabel) if label.isVisible()]

    def answer_codex(self, account):
        server = self.page.accounts.probes["codex"].process
        server.respond({"userAgent": "iphone_desk/0.180.0 (Windows)"})
        server.respond({"requiresOpenaiAuth": True, "account": account})
        if account:
            server.respond({**isolated(), "model": "gpt"})
            server.respond({"data": [{"model": "gpt", "displayName": "GPT-6.3-Astra"}]})
        return server

    def test_the_page_asks_each_cli_once_and_only_when_opened(self):
        accounts = self.page.accounts
        self.assertFalse(accounts.busy or accounts.entries)
        self.open_ai()
        self.assertTrue(accounts.scanning)
        self.app.processEvents()
        self.assertIn("확인하는 중…", self.shown())
        accounts._found(("codex", "claude"))
        codex = self.answer_codex({"type": "chatgpt", "email": "me@example.com", "planType": "pro"})
        claude = accounts.probes["claude"].process
        info = {
            "models": [{"value": "default", "resolvedModel": "opus", "displayName": "Default"}],
            "current_permission_mode": "dontAsk",
            "claude_code_version": "2.1.358",
            "account": {"email": "lab@example.com", "subscriptionType": "Claude Team", "organization": "Lab"},
        }
        response = {"subtype": "success", "request_id": "init", "response": info}
        claude.message.emit({"type": "control_response", "response": response})
        self.app.processEvents()
        shown = self.shown()
        for text in (
            "me@example.com",
            "Pro",
            "GPT-6.3-Astra",
            "0.180.0",
            "lab@example.com",
            "Claude Team",
            "Lab",
        ):
            self.assertIn(text, shown)
        self.assertTrue(codex.closed and claude.closed)
        # Neither CLI may receive a message, which would use the user's quota.
        self.assertFalse([m for m in codex.sent if m.get("method") == "turn/start"])
        self.assertFalse([m for m in claude.sent if m["type"] == "user"])
        entries = dict(accounts.entries)
        self.page.populate()
        self.page.tabs.setCurrentIndex(0)
        self.open_ai()
        self.assertFalse(accounts.busy)
        self.assertEqual(accounts.entries, entries)
        again = next(b for b in self.page.ai_page.findChildren(QPushButton) if b.text() == "다시 확인")
        again.click()
        self.assertTrue(accounts.busy)

    def test_missing_signed_out_and_closed_states(self):
        self.open_ai()
        accounts = self.page.accounts
        accounts._found(("codex",))
        self.answer_codex(None)
        self.app.processEvents()
        shown = " ".join(self.shown())
        self.assertIn("codex login", shown)
        self.assertIn("설치되어 있지 않습니다", shown)
        accounts.load()
        accounts._found(("codex", "claude"))
        servers = [probe.process for probe in accounts.probes.values()]
        self.page.close()
        self.assertTrue(all(server.closed for server in servers))
        self.assertFalse(accounts.busy)
        accounts._found(("codex",))  # A PATH lookup that finished late.
        self.assertFalse(accounts.probes)

    def test_the_page_also_sets_how_messages_are_sent_during_a_task(self):
        self.open_ai()
        box = self.page.ai_page.findChild(QComboBox)
        self.assertEqual(box.currentText(), "바로 끼어들기")
        box.activated.emit(1)
        self.settings.setValue.assert_called_with("chatRunning", "queue")

    def test_web_search_is_off_until_the_user_turns_it_on(self):
        self.open_ai()
        [switch] = self.page.ai_page.findChildren(Switch)
        # Only here, next to the note about the quota and private details.
        every = [found.text() for found in self.page.findChildren(Switch) if found.window() is self.page]
        self.assertEqual(every.count("웹 검색"), 1)
        self.assertEqual((switch.text(), switch.isChecked()), ("웹 검색", False))
        self.assertTrue(any("AI 사용량이 더 들고" in text for text in self.shown()))
        switch.click()
        self.settings.setValue.assert_called_with("chatWeb", "on")
