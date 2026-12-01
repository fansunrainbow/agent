from __future__ import annotations

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from typing import Any

from fastapi.encoders import jsonable_encoder


class ChatHistory:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path)) as database, database:
            database.execute("""
                CREATE TABLE IF NOT EXISTS chat_turns (
                    id INTEGER PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL
                )
            """)
            database.execute("CREATE INDEX IF NOT EXISTS chat_turns_conversation ON chat_turns (conversation_id, id)")
            yield database

    def read(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._connect() as database:
            turns = database.execute(
                "SELECT question, answer FROM chat_turns WHERE conversation_id = ? ORDER BY id",
                (conversation_id,),
            ).fetchall()
        return [
            message for question, answer in turns
            for message in ({"role": "user", "message": question}, {"role": "assistant", **json.loads(answer)})
        ]

    def append(self, conversation_id: str, question: str, answer: dict[str, Any]) -> None:
        payload = json.dumps(jsonable_encoder(answer), ensure_ascii=False)
        with self._connect() as database:
            database.execute(
                "INSERT INTO chat_turns (conversation_id, question, answer) VALUES (?, ?, ?)",
                (conversation_id, question, payload),
            )
