import json
import os
from base64 import b64decode
from secrets import compare_digest
from typing import Any


SECRET_HEADER = "x-telegram-bot-api-secret-token"
GENERAL_TOPIC_ID = 1


def group_id(chat: object) -> int | None:
    match chat:
        case {"type": "group" | "supergroup", "id": int(chat_id)}:
            if type(chat_id) is int:
                return chat_id
    return None


def command_reply(message: dict[str, Any], username: str) -> dict[str, Any] | None:
    chat_id = group_id(message.get("chat"))
    message_id = message.get("message_id")
    text = message.get("text")
    if chat_id is None or type(message_id) is not int or not isinstance(text, str):
        return None

    parts = text.split(maxsplit=1)
    if not parts:
        return None

    command, _, recipient = parts[0].partition("@")
    if command != "/id" or recipient.lower() != username.lower():
        return None

    entities = message.get("entities")
    if not isinstance(entities, list) or not any(
        isinstance(entity, dict)
        and entity.get("type") == "bot_command"
        and entity.get("offset") == 0
        and entity.get("length") == len(parts[0])
        for entity in entities
    ):
        return None

    reply = {
        "method": "sendMessage",
        "chat_id": chat_id,
        "text": f"<code>{chat_id}</code>",
        "parse_mode": "HTML",
        "reply_parameters": {"message_id": message_id},
    }
    thread_id = message.get("message_thread_id")
    if (
        message.get("is_topic_message") is True
        and type(thread_id) is int
        and thread_id > GENERAL_TOPIC_ID
    ):
        reply["message_thread_id"] = thread_id
    return reply


def lambda_handler(event: dict[str, Any], _context: object) -> dict[str, Any]:
    if event.get("requestContext", {}).get("http", {}).get("method") != "POST":
        return {"statusCode": 405, "headers": {"allow": "POST"}}

    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET")
    username = os.getenv("TELEGRAM_BOT_USERNAME")
    if not secret or not username:
        return {"statusCode": 500}

    headers = {name.lower(): value for name, value in event.get("headers", {}).items()}
    supplied = headers.get(SECRET_HEADER, "")
    if not compare_digest(supplied.encode(), secret.encode()):
        return {"statusCode": 403}

    body = event.get("body", "")
    try:
        if event.get("isBase64Encoded"):
            body = b64decode(body, validate=True)
        update = json.loads(body)
    except (TypeError, ValueError):
        return {"statusCode": 400}

    match update:
        case {"message": dict(message)}:
            reply = command_reply(message, username)
        case _:
            reply = None

    if reply is None:
        return {"statusCode": 204}

    return {
        "statusCode": 200,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(reply),
    }
