"""Offline integration tests against the Hermes Python SDK."""

import importlib
import json
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from hermes_sdk import HttpResponse, SessionOrigin
from hermes_sdk.testing import FakeOAuth, FakeServices, FakeSession, TestHost

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root.parent))
workspace = importlib.import_module(root.name)


def fields_for(name):
    fields = {k: "abc123" for k in workspace.REGISTRY[name].required}
    examples = {
        "index": 1,
        "role": "reader",
        "to": "person@example.test",
        "email": "person@example.test",
        "after": "2026-01-01T18:00:00Z",
        "start": "2026-01-01T18:00:00Z",
        "end": "2026-01-01T19:00:00Z",
        "values": [["plain"]],
        "range": "A1",
    }
    fields.update({k: v for k, v in examples.items() if k in fields})
    if name == "gmail_modify_labels":
        fields["add"] = ["STARRED"]
    if name == "tasks_update":
        fields["title"] = "New title"
    return fields


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.user = "user1"
        self.prompts = []
        self.answer = "deny"
        self.oauth = FakeOAuth(responder=self.respond)
        self.session = FakeSession("chat1", platform="local", surface="cli")
        self.services = FakeServices(session=self.session, oauth=self.oauth)
        self.host = self.enterContext(
            TestHost(workspace.plugin, services=self.services)
        )
        self.command = SimpleNamespace(
            services=self.services.to_services(),
            session=self.session.to_session_service(),
            session_id="chat1",
            ask_choice=self.pick,
        )

    def pick(self, question, choices):
        self.prompts.append(question)
        self.assertEqual([c.value for c in choices], ["deny", "allow_once"])
        return self.answer

    def respond(self, **req):
        data = (
            {"id": self.user, "email": "sample@example.test", "verified_email": True}
            if req["url"] == workspace.IDENTITY
            else {"example": "data"}
        )
        return HttpResponse(200, {}, json.dumps(data).encode())

    def propose(self, operation="tasks_create_list", account="primary"):
        output = self.host.call_tool(
            "workspace_propose",
            {
                "operation": operation,
                "fields": fields_for(operation),
                "account": account,
            },
        )
        self.assertEqual(output.get("status"), "pending", output)
        return output["review_in_this_chat"].split()[1]

    def writes(self):
        return [r for r in self.oauth.requests if r["method"] != "GET"]

    def test_full_registry(self):
        for name, op in workspace.REGISTRY.items():
            with self.subTest(operation=name):
                self.oauth.requests.clear()
                self.prompts.clear()
                args = {
                    "operation": name,
                    "fields": fields_for(name),
                    "account": "secondary",
                }
                if op.method == "GET":
                    self.assertIn("data", self.host.call_tool("workspace_read", args))
                    self.assertEqual(len(self.oauth.requests), 1)
                    self.assertFalse(self.prompts)
                    self.assertIn(
                        "error", self.host.call_tool("workspace_propose", args)
                    )
                else:
                    self.assertIn("error", self.host.call_tool("workspace_read", args))
                    self.assertFalse(self.oauth.requests)
                    key = self.propose(name, "secondary")
                    self.assertFalse(self.writes())
                    self.answer = "deny"
                    self.assertIn("Cancelled", workspace.review(self.command, key))
                    self.assertFalse(self.writes())
                    self.answer = "allow_once"
                    self.assertIn("unavailable", workspace.review(self.command, key))
                    self.assertFalse(self.writes())
                    key = self.propose(name, "secondary")
                    self.assertIn("accepted", workspace.review(self.command, key))
                    self.assertIn("unavailable", workspace.review(self.command, key))
                    self.assertEqual(len(self.writes()), 1)
                    self.assertEqual(len(self.prompts), 2)
                    self.assertIn(name.replace("_", " ").capitalize(), self.prompts[1])
                    self.assertIn("sample@example.test", self.prompts[1])
                request = self.oauth.requests[-1]
                self.assertEqual(request["method"], op.method)
                self.assertEqual(
                    request["client"],
                    "secondary-chat" if name.startswith("chat_") else "secondary",
                )
                self.assertEqual(urlsplit(request["url"]).scheme, "https")
                self.assertTrue(
                    urlsplit(request["url"]).hostname.endswith(".googleapis.com")
                )

    def test_sdk_command_without_picker_cancels(self):
        key = self.propose()
        self.assertIn("Cancelled", self.host.run_command("/gcheck", key))
        self.assertFalse(self.writes())

    def test_binding_and_expiry(self):
        self.answer = "allow_once"
        key = self.propose()
        self.command.session_id = "different"
        self.assertIn("unavailable", workspace.review(self.command, key))
        self.command.session_id = "chat1"
        self.user = "different"
        self.assertIn("account changed", workspace.review(self.command, key))
        with patch.object(workspace.pending, "TTL", -1):
            key = self.propose()
        self.assertIn("unavailable", workspace.review(self.command, key))
        self.assertFalse(self.writes())

    def test_concurrent_replay(self):
        key = self.propose()
        self.answer = "allow_once"
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(
                pool.map(lambda _: workspace.review(self.command, key), range(4))
            )
        self.assertEqual(sum("accepted" in result for result in results), 1)
        self.assertEqual(len(self.writes()), 1)

    def test_tightened_policy_and_unsupported_answer(self):
        key = self.propose()
        self.services.settings.set("tasks", "read")
        self.answer = "allow_once"
        workspace.review(self.command, key)
        self.assertFalse(self.prompts)
        self.services.settings.set("tasks", "ask")
        self.answer = "always"
        self.assertIn("Cancelled", workspace.review(self.command, self.propose()))
        self.services.settings.set("tasks", "off")
        self.assertIn(
            "error",
            self.host.call_tool(
                "workspace_read", {"operation": "tasks_lists", "fields": {}}
            ),
        )
        self.assertFalse(self.writes())

    def test_direct_message_only(self):
        self.session.origin = SessionOrigin(
            "example", "room", chat_type="group", user_id="A"
        )
        self.assertIn(
            "error",
            self.host.call_tool(
                "workspace_propose",
                {"operation": "tasks_create_list", "fields": {"title": "x"}},
            ),
        )
        self.assertFalse(self.oauth.requests)
        self.session.origin = SessionOrigin(
            "example", "room", chat_type="dm", user_id="A"
        )
        key = self.propose()
        self.session.origin = SessionOrigin(
            "example", "room", chat_type="dm", user_id="B"
        )
        self.assertIn("unavailable", workspace.review(self.command, key))
        self.assertFalse(self.prompts)

    def test_unsafe_arguments(self):
        for op, fields in (
            (
                "gmail_send",
                {"to": "bad\r\nBcc: x@example.test", "body": "x", "subject": "y"},
            ),
            ("drive_trash", {"file_id": "../permissions"}),
            ("tasks_create_list", {"title": "Test", "approved": True}),
            ("tasks_create_list", {"title": "* " * 2000}),
            ("unknown", {}),
        ):
            self.assertIn(
                "error",
                self.host.call_tool(
                    "workspace_propose", {"operation": op, "fields": fields}
                ),
            )
        self.assertFalse(self.oauth.requests)

    def test_account_status_is_local(self):
        status = self.host.run_command("gcheck", "accounts")
        self.assertIn("secondary-chat", status)
        self.assertFalse(self.oauth.requests)

    def test_policy_and_account_are_rechecked_after_the_prompt(self):
        def relink(*args):
            self.user = "other"
            return "allow_once"

        self.command.ask_choice = relink
        self.assertIn("account changed", workspace.review(self.command, self.propose()))

        def turn_off(*args):
            self.services.settings.set("tasks", "off")
            return "allow_once"

        self.command.ask_choice = turn_off
        self.assertIn("unavailable", workspace.review(self.command, self.propose()))
        self.assertFalse(self.writes())

    def test_mail_view(self):
        view = workspace.message_view(
            {
                "payload": {
                    "headers": [{"name": "From", "value": "sender@example.test"}],
                    "parts": [
                        {"mimeType": "text/plain", "body": {"data": "SGVsbG8"}},
                        {
                            "filename": "demo",
                            "body": {"attachmentId": "a", "data": "binary"},
                        },
                    ],
                }
            }
        )
        self.assertEqual(view["parts"][0]["text"], "Hello")
        self.assertNotIn("binary", str(view))
