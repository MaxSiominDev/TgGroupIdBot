import json
import os
import unittest
from base64 import b64encode
from typing import Any
from unittest.mock import patch

from lambda_function import lambda_handler


GROUP_ID = -1001234567890
SECRET = "secret-for-tests"
SECRET_HEADER = "x-telegram-bot-api-secret-token"
USERNAME = "group_id_bot"


def webhook_event(update: object) -> dict[str, Any]:
    return {
        "version": "2.0",
        "requestContext": {"http": {"method": "POST"}},
        "headers": {SECRET_HEADER: SECRET, "content-type": "application/json"},
        "body": json.dumps(update),
        "isBase64Encoded": False,
    }


def command_update(text: str = f"/id@{USERNAME}", chat_type: str = "supergroup") -> dict[str, Any]:
    return {
        "message": {
            "chat": {"id": GROUP_ID, "type": chat_type},
            "message_id": 42,
            "text": text,
            "entities": [
                {"type": "bot_command", "offset": 0, "length": len(text.split()[0])}
            ],
        }
    }


@patch.dict(os.environ, {"TELEGRAM_WEBHOOK_SECRET": SECRET, "TELEGRAM_BOT_USERNAME": USERNAME})
class WebhookTest(unittest.TestCase):
    def assert_chat_id_reply(
        self, event: dict[str, Any], **expected_parameters: Any
    ) -> None:
        response = lambda_handler(event, None)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(response["headers"]["content-type"], "application/json")
        self.assertEqual(
            json.loads(response["body"]),
            {
                "method": "sendMessage",
                "chat_id": GROUP_ID,
                "text": f"<code>{GROUP_ID}</code>",
                "parse_mode": "HTML",
                **expected_parameters,
            },
        )

    def test_ignores_bot_added_to_group(self) -> None:
        event = webhook_event({
            "my_chat_member": {
                "chat": {"id": GROUP_ID, "type": "supergroup"},
                "old_chat_member": {"status": "left"},
                "new_chat_member": {"status": "member"},
            },
        })
        self.assertEqual(lambda_handler(event, None), {"statusCode": 204})

    def test_ignores_channels_and_private_chats(self) -> None:
        for chat_type in ("channel", "private"):
            with self.subTest(chat_type=chat_type):
                event = webhook_event(command_update(chat_type=chat_type))
                response = lambda_handler(event, None)
                self.assertEqual(response["statusCode"], 204)

    def test_replies_to_addressed_command_in_groups(self) -> None:
        for chat_type in ("group", "supergroup"):
            with self.subTest(chat_type=chat_type):
                self.assert_chat_id_reply(
                    webhook_event(command_update(f"/id@{USERNAME.upper()}", chat_type)),
                    reply_parameters={"message_id": 42},
                )

    def test_ignores_other_commands_and_other_bots(self) -> None:
        for command in ("/id", f"/help@{USERNAME}", "/id@some_other_bot", "/id@"):
            with self.subTest(command=command):
                response = lambda_handler(webhook_event(command_update(command)), None)
                self.assertEqual(response["statusCode"], 204)

    def test_ignores_command_formatted_as_code(self) -> None:
        update = command_update()
        update["message"]["entities"][0]["type"] = "code"
        response = lambda_handler(webhook_event(update), None)
        self.assertEqual(response["statusCode"], 204)

    def test_ignores_command_after_other_text(self) -> None:
        command = f"/id@{USERNAME}"
        update = command_update(command)
        update["message"]["text"] = f"hi {command}"
        update["message"]["entities"][0]["offset"] = 3
        response = lambda_handler(webhook_event(update), None)
        self.assertEqual(response["statusCode"], 204)

    def test_replies_inside_the_forum_topic(self) -> None:
        update = command_update()
        update["message"].update(is_topic_message=True, message_thread_id=17)
        self.assert_chat_id_reply(
            webhook_event(update),
            reply_parameters={"message_id": 42},
            message_thread_id=17,
        )

    def test_omits_thread_id_in_general_and_regular_replies(self) -> None:
        for is_topic, thread_id in ((True, 1), (False, 17)):
            with self.subTest(is_topic=is_topic, thread_id=thread_id):
                update = command_update()
                update["message"].update(is_topic_message=is_topic, message_thread_id=thread_id)
                self.assert_chat_id_reply(
                    webhook_event(update), reply_parameters={"message_id": 42}
                )

    def test_accepts_base64_body_and_mixed_case_header_name(self) -> None:
        event = webhook_event(command_update())
        event["headers"] = {"X-Telegram-Bot-Api-Secret-Token": SECRET}
        event["body"] = b64encode(event["body"].encode()).decode()
        event["isBase64Encoded"] = True
        self.assert_chat_id_reply(event, reply_parameters={"message_id": 42})

    def test_rejects_wrong_or_missing_secret(self) -> None:
        for headers in ({}, {SECRET_HEADER: "wrong"}):
            with self.subTest(headers=headers):
                event = webhook_event(command_update())
                event["headers"] = headers
                self.assertEqual(lambda_handler(event, None)["statusCode"], 403)

    def test_rejects_non_post_requests(self) -> None:
        event = webhook_event(command_update())
        event["requestContext"]["http"]["method"] = "GET"
        response = lambda_handler(event, None)
        self.assertEqual(response, {"statusCode": 405, "headers": {"allow": "POST"}})

    def test_rejects_malformed_body(self) -> None:
        for body, encoded in (("{", False), ("?", True)):
            with self.subTest(body=body, encoded=encoded):
                event = webhook_event(None)
                event["body"] = body
                event["isBase64Encoded"] = encoded
                self.assertEqual(lambda_handler(event, None)["statusCode"], 400)

    def test_ignores_an_unrelated_update(self) -> None:
        event = webhook_event({"update_id": 128})
        self.assertEqual(lambda_handler(event, None), {"statusCode": 204})

    def test_fails_closed_if_configuration_is_missing(self) -> None:
        for variable in ("TELEGRAM_WEBHOOK_SECRET", "TELEGRAM_BOT_USERNAME"):
            with self.subTest(variable=variable), patch.dict(os.environ, {variable: ""}):
                event = webhook_event(command_update())
                self.assertEqual(lambda_handler(event, None)["statusCode"], 500)
