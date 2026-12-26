"""Every message to Genie costs quota or money, and anyone can sign up. So each day has two limits: one per user, and one for
everybody together. The cart, the orders and the MCP server keep working when they are reached."""

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import opening_hours
from app.errors import BusinessRuleBrokenError
from app.models import MessagesSentTodayTable
from app.settings import app_settings


def count_one_message(database_session: Session, who: str, limit: int) -> bool:
    """False if the limit is reached. Checking and counting are one UPDATE, so two messages can't both take the last place."""
    today = opening_hours.get_current_time_in_india().date()
    add_one_if_there_is_room = (
        update(MessagesSentTodayTable)
        .where(MessagesSentTodayTable.day == today, MessagesSentTodayTable.who == who, MessagesSentTodayTable.messages < limit)
        .values(messages=MessagesSentTodayTable.messages + 1)
    )
    if database_session.execute(add_one_if_there_is_room).rowcount == 1:
        database_session.commit()
        return True
    try:
        database_session.add(MessagesSentTodayTable(day=today, who=who, messages=1))  # the first message of the day
        database_session.commit()
        return True
    except IntegrityError:  # the row exists: the limit is reached, or another first message was a moment faster
        database_session.rollback()
    there_was_room = database_session.execute(add_one_if_there_is_room).rowcount == 1
    database_session.commit()
    return there_was_room


def refuse_if_todays_messages_are_used_up(database_session: Session, user_id: int) -> None:
    limit = app_settings.genie_messages_per_user_and_day
    if not count_one_message(database_session, f"user {user_id}", limit):
        raise BusinessRuleBrokenError(
            "daily_limit", f"You have sent Genie {limit} messages today, which is the limit. It starts again at midnight.", 429
        )
    # Counted second, so messages refused above don't use up what is left for everybody else.
    if not count_one_message(database_session, "everybody", app_settings.genie_messages_per_day):
        raise BusinessRuleBrokenError(
            "daily_limit", "Genie has answered enough for today and is back at midnight. Your cart and orders are safe.", 429
        )
