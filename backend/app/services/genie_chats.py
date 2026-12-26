"""Saves Genie's chats in the database: they survive a restart, and any server copy can continue them.

Why not LangGraph's own checkpointer? It writes the whole state again after every step, into four tables of its own, through a
second set of database connections. We need one thing: the chat as it is now. That's one row, saved after each step.
"""

from datetime import timedelta

from langchain_core.messages import BaseMessage, messages_from_dict, messages_to_dict
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import clock
from app.errors import BusinessRuleBrokenError
from app.models import GenieChatTable, UserAccountTable

MAX_LETTERS_IN_A_CHAT_TITLE = 80
MINUTES_UNTIL_AN_UNFINISHED_REPLY_IS_GIVEN_UP = 3  # the server crashed in the middle of it
CHATS_SHOWN_IN_THE_LIST = 20


def start_reply_in_chat(database_session: Session, user_id: int, chat_id: str, first_message: str) -> GenieChatTable:
    """Finds or creates the chat and marks it as "being answered", so two replies can't write to it at the same time."""
    this_chat = (GenieChatTable.user_id == user_id, GenieChatTable.chat_id == chat_id)  # nobody opens another user's chat
    current_time = clock.get_current_time_in_utc()
    if database_session.scalar(select(GenieChatTable.id).where(*this_chat)) is None:
        title = " ".join(first_message.split())[:MAX_LETTERS_IN_A_CHAT_TITLE]
        database_session.add(GenieChatTable(user_id=user_id, chat_id=chat_id, title=title, messages=[], updated_at=current_time))
        try:
            database_session.commit()
        except IntegrityError:  # the same first message arrived twice
            database_session.rollback()
    given_up_before = current_time - timedelta(minutes=MINUTES_UNTIL_AN_UNFINISHED_REPLY_IS_GIVEN_UP)
    nobody_is_answering = or_(GenieChatTable.answering_since.is_(None), GenieChatTable.answering_since < given_up_before)
    rows_claimed = database_session.execute(
        update(GenieChatTable).where(*this_chat, nobody_is_answering).values(answering_since=current_time)
    ).rowcount
    database_session.commit()
    if rows_claimed != 1:
        raise BusinessRuleBrokenError(
            "still_answering", "Genie is still answering your last message in this chat. Wait a moment.", 409
        )
    return database_session.scalars(select(GenieChatTable).where(*this_chat)).one()


def save_chat(database_session: Session, chat_row_id: int, messages: list[BaseMessage], open_bill: dict | None) -> None:
    database_session.execute(
        update(GenieChatTable)
        .where(GenieChatTable.id == chat_row_id)
        .values(messages=messages_to_dict(messages), open_bill=open_bill, updated_at=clock.get_current_time_in_utc())
    )
    database_session.commit()


def finish_reply_in_chat(database_session: Session, chat_row_id: int) -> None:
    database_session.execute(update(GenieChatTable).where(GenieChatTable.id == chat_row_id).values(answering_since=None))
    database_session.commit()


def list_users_chats(database_session: Session, user: UserAccountTable) -> list[GenieChatTable]:
    return list(
        database_session.scalars(
            select(GenieChatTable)
            .where(GenieChatTable.user_id == user.id)
            .order_by(GenieChatTable.updated_at.desc(), GenieChatTable.id.desc())
            .limit(CHATS_SHOWN_IN_THE_LIST)
        )
    )


def read_messages_of_chat(database_session: Session, user: UserAccountTable, chat_id: str) -> list[BaseMessage]:
    saved_messages = database_session.scalar(
        select(GenieChatTable.messages).where(GenieChatTable.user_id == user.id, GenieChatTable.chat_id == chat_id)
    )
    return messages_from_dict(saved_messages or [])


def delete_chat(database_session: Session, user: UserAccountTable, chat_id: str) -> None:
    database_session.execute(delete(GenieChatTable).where(GenieChatTable.user_id == user.id, GenieChatTable.chat_id == chat_id))
    database_session.commit()
