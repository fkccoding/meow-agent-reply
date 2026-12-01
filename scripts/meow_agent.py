#!/usr/bin/env python3
"""Send and retrieve MeoW Agent replies with one HTTPS request per command."""

import argparse
import json
import os
import re
import sys
import uuid
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener


PUSH = "https://api.chuckfang.com"
MANAGE = "https://api.chuckfang.com:12500"
KEY = re.compile(r"mw_[A-Za-z0-9_-]{22}")
TASK = re.compile(r"[A-Za-z0-9_-]{1,128}")
OPTION_ID = re.compile(r"[A-Za-z0-9_-]{1,16}")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
PULL_INTERVAL_SECONDS = 50


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


HTTP = build_opener(NoRedirect())


def post(url, key, body):
    request = Request(
        url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        response = HTTP.open(request, timeout=15)
    except HTTPError as error:
        response = error
    with response:
        raw = response.read(65537)
        data = None
        if len(raw) <= 65536 and raw:
            try:
                data = json.loads(raw)
            except (ValueError, UnicodeError):
                pass
        return response.code, response.headers, data if isinstance(data, dict) else {}


def parse_choice_reply(raw):
    if not raw.startswith("{"):
        return None
    try:
        answer = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(answer, dict) or answer.get("kind") != "agent_choice":
        return None
    question_id = answer.get("questionId")
    selected = answer.get("selectedOptionIds")
    note = answer.get("text")
    notify = answer.get("notifyOnCompletion")
    if (not isinstance(question_id, str) or not TASK.fullmatch(question_id)
            or not isinstance(selected, list) or len(selected) > 8
            or any(not isinstance(item, str) or not OPTION_ID.fullmatch(item) for item in selected)
            or len(set(selected)) != len(selected) or not isinstance(note, str)
            or not (selected or note.strip()) or not isinstance(notify, bool)):
        return None
    return {"questionId": question_id, "selectedOptionIds": selected, "text": note, "notifyOnCompletion": notify}


def result_for(action, status, headers, data):
    if status == 401:
        return {"result": "unauthorized", "status": status}, 1
    if status == 403 or (action == "notify" and data.get("status") == 403):
        return {"result": "forbidden", "status": 403}, 1
    if action == "notify" and (status == 413 or data.get("status") == 413):
        return {
            "result": "payload_too_large", "status": 413,
            "message": "通知内容过长，请缩短标题、正文或选项文案后重试",
        }, 1
    if status == 429 or data.get("status") == 429:
        fallback = PULL_INTERVAL_SECONDS if action == "pull" else 60
        try:
            seconds = max(1, int(headers.get("Retry-After", fallback)))
        except ValueError:
            seconds = fallback
        return {"result": "rate_limited", "status": 429, "retryAfter": seconds}, 0

    if action == "notify" and status == 200 and data.get("data") is True:
        enabled = headers.get("X-MeoW-Reply-Enabled", "").lower() == "true"
        result = {"result": "reply_enabled" if enabled else "ordinary", "status": status}
        question_id = headers.get("X-MeoW-Reply-Question-Id", "")
        if enabled and TASK.fullmatch(question_id):
            result["questionId"] = question_id
        return result, 0

    if action in ("pull", "close") and status == 410:
        return {"result": "closed", "status": status}, 0
    if status == 204 and action in ("pull", "close"):
        return {"result": "empty" if action == "pull" else "closed", "status": status}, 0
    if action == "pull" and status == 200:
        message_id, text, expires = data.get("messageId"), data.get("text"), data.get("expiresAt")
        if isinstance(message_id, str) and message_id and isinstance(text, str) and text and type(expires) is int:
            result = {"result": "message", "messageId": message_id, "text": text, "expiresAt": expires}
            choice = parse_choice_reply(text)
            if choice is not None:
                result.update(choice)
            return result, 0
        return {"result": "unconfirmed", "status": status}, 1

    result = {"result": "error", "status": status}
    if type(data.get("status")) is int:
        result["businessStatus"] = data["status"]
    return result, 1


def reply_options(parser, pairs, question_id):
    if not pairs:
        if question_id is not None:
            parser.error("--question-id requires --option")
        return None
    if len(pairs) > 8:
        parser.error("at most eight --option arguments are supported")
    if question_id is None:
        question_id = str(uuid.uuid4())
    if not TASK.fullmatch(question_id):
        parser.error("question ID must be 1–128 ASCII letters, digits, underscores or hyphens")
    choices = []
    used = set()
    for option_id, label in pairs:
        label = label.strip()
        if not OPTION_ID.fullmatch(option_id) or option_id in used:
            parser.error("option IDs must be unique and use 1–16 ASCII letters, digits, underscores or hyphens")
        if not label or len(label.encode("utf-16-le", "surrogatepass")) > 160 or CONTROL.search(label):
            parser.error("option labels must contain up to 80 UTF-16 units and no control characters")
        used.add(option_id)
        choices.append({"id": option_id, "label": label})
    result = {"questionId": question_id, "options": choices}
    try:
        payload = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except UnicodeError:
        parser.error("option labels must be valid Unicode text")
    if len(payload) > 1024:
        parser.error("reply options exceed the 1024-byte size limit")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action")
    commands.add_parser("new-task", help="generate a task ID without contacting MeoW")
    for action in ("notify", "pull", "close"):
        command = commands.add_parser(action)
        command.add_argument("--task-id", required=True)
        if action == "notify":
            command.add_argument("--title", required=True)
            command.add_argument("--message", required=True)
            command.add_argument("--category", default="Agent通知", help="MeoW category (default: %(default)s)")
            command.add_argument("--option", nargs=2, metavar=("ID", "LABEL"), action="append",
                                 help="add a selectable reply option (repeat for more options)")
            command.add_argument("--question-id", help="override the generated question ID when sending options")
    options = parser.parse_args()
    if not options.action:
        parser.error("select new-task, notify, pull, or close")
    if options.action == "new-task":
        print(str(uuid.uuid4()))
        return 0

    key = os.environ.get("MEOW_AGENT_API_KEY", "")
    nickname = os.environ.get("MEOW_AGENT_NICKNAME", "")
    if not KEY.fullmatch(key):
        parser.error("set MEOW_AGENT_API_KEY to the API key from MeoW")
    if not nickname.strip() or len(nickname) > 128 or any(ord(c) < 32 or 127 <= ord(c) < 160 for c in nickname):
        parser.error("set MEOW_AGENT_NICKNAME to the exact MeoW nickname")
    if not TASK.fullmatch(options.task_id):
        parser.error("task ID must be 1–128 ASCII letters, digits, underscores or hyphens")

    body = {"taskId": options.task_id}
    if options.action == "notify":
        if not options.title.strip() or not options.message.strip():
            parser.error("notification title and message must have content")
        url = PUSH + "/" + quote(nickname, safe="")
        body.update(title=options.title, msg=options.message, category=options.category)
        choices = reply_options(parser, options.option, options.question_id)
        if choices is not None:
            body["replyOptions"] = choices
    else:
        path = "/agent/replies/pull" if options.action == "pull" else "/agent/tasks/close"
        url = MANAGE + path
        body["nickname"] = nickname
    try:
        result, exit_code = result_for(options.action, *post(url, key, body))
    except (OSError, HTTPException):
        result, exit_code = {"result": "unconfirmed"}, 1
    print(json.dumps(result, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
