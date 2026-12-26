"""Genie's chat endpoint, and live order updates. Both stream Server-Sent Events (SSE) to the browser."""

import asyncio
import json
from collections.abc import AsyncIterator

import anyio
from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.database import create_database_session
from app.dependencies import DatabaseSession, LoggedInUser, RawLoginTokenFromHeader
from app.genie_agent import replay_saved_chat, stream_genie_reply, write_system_prompt_for_this_user
from app.models import UserAccountTable
from app.order_lifecycle import STATUSES_THAT_ARE_FINISHED
from app.schemas import GenieChatRequestBody, OneChatInListResponse, OrderDetailsResponse
from app.server_shutdown import server_is_stopping
from app.services.genie_chats import delete_chat, list_users_chats, read_messages_of_chat
from app.services.orders import track_order_with_its_latest_status

SECONDS_BETWEEN_ORDER_CHECKS = 2
SECONDS_BETWEEN_SIGNS_OF_LIFE = 15

router_for_genie = APIRouter(prefix="/api/genie", tags=["genie"])


def send_as_server_sent_events(events: AsyncIterator[dict]) -> StreamingResponse:
    """Load balancers close a connection that stays silent, often after 60 seconds. An order that is being cooked is silent
    for longer, so a comment line (it starts with ":", and readers skip it) shows that we are still here."""

    async def write_each_event_as_one_sse_line():
        finished_events: asyncio.Queue[dict | None] = asyncio.Queue()
        # Not task.cancel(): that lets go of a database step halfway, and a chat that was just claimed stayed locked.
        # A cancel scope lets the running step finish first.
        until_the_browser_leaves = anyio.CancelScope()

        async def collect_events():
            try:
                with until_the_browser_leaves:
                    async for event in events:
                        finished_events.put_nowait(event)
            finally:
                finished_events.put_nowait(None)

        collecting = asyncio.create_task(collect_events())
        try:
            while True:
                try:
                    event = await asyncio.wait_for(finished_events.get(), SECONDS_BETWEEN_SIGNS_OF_LIFE)
                except TimeoutError:
                    yield ": still here\n\n"
                    continue
                if event is None:
                    break
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            await collecting  # raises what went wrong, if anything did
        finally:
            until_the_browser_leaves.cancel()  # does nothing if everything was sent

    no_buffering = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(write_each_event_as_one_sse_line(), media_type="text/event-stream", headers=no_buffering)


def give_the_database_connection_back_before_streaming(database_session: Session) -> None:
    """FastAPI closes a request's session only after the last byte is sent. For a stream that can be an hour, and there are
    only 15 connections: fifteen people watching their orders would freeze the whole site."""
    database_session.close()


@router_for_genie.post("/chat")
def chat_with_genie(
    chat_request: GenieChatRequestBody,
    request: Request,
    logged_in_user: LoggedInUser,
    raw_login_token: RawLoginTokenFromHeader,
    database_session: DatabaseSession,
) -> StreamingResponse:
    system_prompt = write_system_prompt_for_this_user(database_session, logged_in_user)
    give_the_database_connection_back_before_streaming(database_session)
    return send_as_server_sent_events(
        stream_genie_reply(
            system_prompt=system_prompt,
            raw_login_token=raw_login_token,
            our_own_app=request.app,
            user_id=logged_in_user.id,
            chat_id=chat_request.chat_id,
            user_message=chat_request.message,
            message_was_spoken=chat_request.spoken,
        )
    )


@router_for_genie.get("/chats", response_model=list[OneChatInListResponse])
def list_my_chats_newest_first(logged_in_user: LoggedInUser, database_session: DatabaseSession):
    return list_users_chats(database_session, logged_in_user)


@router_for_genie.get("/chats/{chat_id}")
def read_one_of_my_chats(chat_id: str, logged_in_user: LoggedInUser, database_session: DatabaseSession) -> list[dict]:
    return replay_saved_chat(read_messages_of_chat(database_session, logged_in_user, chat_id))


@router_for_genie.delete("/chats/{chat_id}", status_code=204)
def delete_one_of_my_chats(chat_id: str, logged_in_user: LoggedInUser, database_session: DatabaseSession) -> None:
    delete_chat(database_session, logged_in_user, chat_id)


@router_for_genie.get("/orders/{order_id}/live")
def push_order_status_changes_until_delivered(
    order_id: int, logged_in_user: LoggedInUser, database_session: DatabaseSession
) -> StreamingResponse:
    track_order_with_its_latest_status(database_session, logged_in_user, order_id)  # 404 now if it isn't theirs
    user_id = logged_in_user.id
    give_the_database_connection_back_before_streaming(database_session)

    def read_order_in_its_own_session() -> OrderDetailsResponse:
        with create_database_session() as short_session:
            return track_order_with_its_latest_status(short_session, short_session.get(UserAccountTable, user_id), order_id)

    async def yield_order_whenever_its_status_changes():
        last_status_sent = None
        while last_status_sent not in STATUSES_THAT_ARE_FINISHED and not server_is_stopping():
            order = await run_in_threadpool(read_order_in_its_own_session)
            if order.status != last_status_sent:
                last_status_sent = order.status
                yield order.model_dump(mode="json")
            await asyncio.sleep(SECONDS_BETWEEN_ORDER_CHECKS)

    return send_as_server_sent_events(yield_order_whenever_its_status_changes())
