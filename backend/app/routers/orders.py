"""Preview, place, list, track and cancel orders."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.dependencies import DatabaseSession, LoggedInUser
from app.schemas import (
    CancelOrderRequestBody,
    OrderDetailsResponse,
    OrderHistoryResponse,
    OrderPreviewResponse,
    PlaceOrderRequestBody,
)
from app.services.orders import (
    cancel_order_if_cooking_has_not_started,
    list_users_recent_orders_newest_first,
    place_order_only_with_a_valid_confirmation_id,
    preview_order_and_issue_a_confirmation_id,
    track_order_with_its_latest_status,
)

router_for_orders = APIRouter(prefix="/api/orders", tags=["orders"])


@router_for_orders.post("/preview", response_model=OrderPreviewResponse)
def preview_my_cart_as_an_order_and_get_confirmation_id(
    logged_in_user: LoggedInUser, database_session: DatabaseSession
) -> OrderPreviewResponse:
    return preview_order_and_issue_a_confirmation_id(database_session, logged_in_user)


@router_for_orders.post("", response_model=OrderDetailsResponse, status_code=201)
def place_my_order_with_the_confirmation_id(
    place_request: PlaceOrderRequestBody, logged_in_user: LoggedInUser, database_session: DatabaseSession
) -> OrderDetailsResponse:
    return place_order_only_with_a_valid_confirmation_id(database_session, logged_in_user, place_request)


@router_for_orders.get("", response_model=OrderHistoryResponse)
def list_my_recent_orders(
    logged_in_user: LoggedInUser,
    database_session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> OrderHistoryResponse:
    return list_users_recent_orders_newest_first(database_session, logged_in_user, limit)


@router_for_orders.get("/{order_id}", response_model=OrderDetailsResponse)
def track_one_of_my_orders(
    order_id: int, logged_in_user: LoggedInUser, database_session: DatabaseSession
) -> OrderDetailsResponse:
    return track_order_with_its_latest_status(database_session, logged_in_user, order_id)


@router_for_orders.post("/{order_id}/cancel", response_model=OrderDetailsResponse)
def cancel_one_of_my_orders(
    order_id: int,
    logged_in_user: LoggedInUser,
    database_session: DatabaseSession,
    cancel_request: CancelOrderRequestBody | None = None,
) -> OrderDetailsResponse:
    return cancel_order_if_cooking_has_not_started(
        database_session, logged_in_user, order_id, cancel_request or CancelOrderRequestBody()
    )
