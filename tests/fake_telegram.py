"""Telegram falso: a pilha inteira do python-telegram-bot roda, só o HTTP é simulado."""

from __future__ import annotations

import itertools
import json
import time
from dataclasses import dataclass
from typing import Any

from telegram import Update
from telegram.request import BaseRequest, RequestData

BOT = {"id": 999, "is_bot": True, "first_name": "BiblioBot", "username": "BiblioTesteBot",
       "can_join_groups": True, "can_read_all_group_messages": False, "supports_inline_queries": True}
USER = {"id": 42, "is_bot": False, "first_name": "Vini", "last_name": "Teste", "language_code": "pt-br"}


@dataclass
class Upload:
    filename: str
    input_file_content: bytes


class FakeRequest(BaseRequest):
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.ids = itertools.count(1000)
        self.member_status = "administrator"
        self.files: dict[str, bytes] = {}

    @property
    def read_timeout(self) -> float | None:
        return 1.0

    async def initialize(self) -> None:
        pass

    async def shutdown(self) -> None:
        pass

    # -------------------------------------------------------------- respostas
    def _chat(self, chat_id: Any) -> dict:
        chat_id = int(chat_id)
        if chat_id < 0:
            return {"id": chat_id, "type": "supergroup", "title": "Grupo de teste"}
        return {"id": chat_id, "type": "private", "first_name": "Vini"}

    def _message(self, params: dict, **extra: Any) -> dict:
        msg = {"message_id": next(self.ids), "date": int(time.time()), "chat": self._chat(params.get("chat_id", 42)),
               "from": BOT}
        if "text" in params:
            msg["text"] = params["text"]
        if "caption" in params:
            msg["caption"] = params["caption"]
        msg.update(extra)
        return msg

    def result(self, method: str, params: dict) -> Any:
        if method == "getMe":
            return BOT
        if method in ("sendMessage", "editMessageText", "editMessageReplyMarkup"):
            if method != "sendMessage" and "inline_message_id" in params:
                return True
            msg = self._message(params)
            if "message_id" in params:
                msg["message_id"] = int(params["message_id"])
            return msg
        if method == "sendDocument":
            return self._message(params, document={"file_id": f"DOC{next(self.ids)}", "file_unique_id": "u1",
                                                   "file_name": "livro.epub"})
        if method == "sendPhoto":
            return self._message(params, photo=[{"file_id": "PH1", "file_unique_id": "p1", "width": 10, "height": 10}])
        if method == "sendAudio":
            return self._message(params, audio={"file_id": "AU1", "file_unique_id": "a1", "duration": 3})
        if method == "sendPoll":
            options = params["options"]
            if isinstance(options, str):
                options = json.loads(options)
            opts = [{"text": o if isinstance(o, str) else o.get("text"), "voter_count": 0} for o in options]
            poll = {"id": f"POLL{next(self.ids)}", "question": params["question"], "options": opts,
                    "total_voter_count": 0, "is_closed": False, "is_anonymous": params.get("is_anonymous", True),
                    "type": params.get("type", "regular"), "allows_multiple_answers": False}
            if "correct_option_id" in params:
                poll["correct_option_id"] = int(params["correct_option_id"])
            return self._message(params, poll=poll)
        if method == "getChatMember":
            return {"status": self.member_status, "user": USER, "can_be_edited": False, "is_anonymous": False,
                    "can_manage_chat": True, "can_delete_messages": True, "can_manage_video_chats": True,
                    "can_restrict_members": True, "can_promote_members": False, "can_change_info": True,
                    "can_invite_users": True, "can_post_stories": False, "can_edit_stories": False,
                    "can_delete_stories": False} if self.member_status == "administrator" else (
                {"status": self.member_status, "user": USER} if self.member_status != "creator" else
                {"status": "creator", "user": USER, "is_anonymous": False})
        if method == "getFile":
            return {"file_id": params["file_id"], "file_unique_id": "f1", "file_size": 10,
                    "file_path": f"photos/{params['file_id']}.jpg"}
        return True

    async def do_request(self, url: str, method: str, request_data: RequestData | None = None,
                         read_timeout=None, write_timeout=None, connect_timeout=None, pool_timeout=None):
        if "/file/bot" in url:
            name = url.rsplit("/", 1)[-1].removesuffix(".jpg")
            return 200, self.files.get(name, b"")
        api = url.rsplit("/", 1)[-1]
        params = dict(request_data.parameters) if request_data else {}
        if request_data and request_data.contains_files:
            for field, value in request_data.multipart_data.items():
                filename, content = value[0], value[1]
                params[field] = Upload(filename, content if isinstance(content, bytes) else content.read())
        self.calls.append((api, params))
        return 200, json.dumps({"ok": True, "result": self.result(api, params)}).encode()

    # -------------------------------------------------------------- consultas
    def sent(self, method: str | None = None) -> list[dict]:
        return [p for m, p in self.calls if method is None or m == method]

    def texts(self) -> list[str]:
        return [p.get("text") or p.get("caption") or "" for m, p in self.calls
                if m in ("sendMessage", "editMessageText", "sendPhoto", "sendDocument")]

    def last(self, method: str) -> dict:
        found = self.sent(method)
        assert found, f"nenhuma chamada {method}; chamadas: {[m for m, _ in self.calls]}"
        return found[-1]

    def clear(self) -> None:
        self.calls.clear()


# ------------------------------------------------------------------ fábricas de updates
_update_ids = itertools.count(1)


def _user(user: dict | None) -> dict:
    return user or USER


def message_update(bot, text: str, *, chat_id: int = 42, user: dict | None = None, reply_to: int | None = None,
                   photo: bool = False) -> Update:
    chat = {"id": chat_id, "type": "private", "first_name": "Vini"} if chat_id > 0 else \
        {"id": chat_id, "type": "supergroup", "title": "Grupo de teste"}
    msg: dict[str, Any] = {"message_id": next(_update_ids) + 50000, "date": int(time.time()), "chat": chat,
                           "from": _user(user)}
    if photo:
        msg["photo"] = [{"file_id": "FOTO1", "file_unique_id": "x", "width": 100, "height": 100}]
    else:
        msg["text"] = text
        if text.startswith("/"):
            command = text.split()[0]
            msg["entities"] = [{"type": "bot_command", "offset": 0, "length": len(command)}]
    if reply_to:
        msg["reply_to_message"] = {"message_id": reply_to, "date": int(time.time()), "chat": chat, "from": BOT,
                                   "text": "página"}
    return Update.de_json({"update_id": next(_update_ids), "message": msg}, bot)


def callback_update(bot, data: str, *, chat_id: int = 42, message_id: int = 777, user: dict | None = None) -> Update:
    chat = {"id": chat_id, "type": "private", "first_name": "Vini"} if chat_id > 0 else \
        {"id": chat_id, "type": "supergroup", "title": "Grupo de teste"}
    return Update.de_json({
        "update_id": next(_update_ids),
        "callback_query": {
            "id": str(next(_update_ids)), "from": _user(user), "chat_instance": "ci", "data": data,
            "message": {"message_id": message_id, "date": int(time.time()), "chat": chat, "from": BOT, "text": "x"},
        },
    }, bot)


def poll_answer_update(bot, poll_id: str, option: int, user: dict | None = None) -> Update:
    return Update.de_json({"update_id": next(_update_ids),
                           "poll_answer": {"poll_id": poll_id, "user": _user(user), "option_ids": [option]}}, bot)


def inline_update(bot, query: str) -> Update:
    return Update.de_json({"update_id": next(_update_ids),
                           "inline_query": {"id": "iq1", "from": USER, "query": query, "offset": ""}}, bot)
