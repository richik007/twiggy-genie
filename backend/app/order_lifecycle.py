"""The order status rules and the simulator: PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED.

STATUSES_AN_ORDER_CAN_MOVE_TO is the whole rule book, and move_order_to_status() is the only code that changes a status.

There is no background worker. Each status has a scheduled time worked out from when the order was placed,
its prep time and its travel time. Whenever anyone looks at an order, bring_order_status_up_to_date() writes
every status whose time has passed. So the timeline is the same no matter how often (or how late) someone checks,
and it works with any number of server copies, because the database refuses a status recorded twice.
"""

from datetime import datetime, timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import OrderStatusEventTable, OrderTable
from app.settings import app_settings

STATUS_PLACED = "PLACED"
STATUS_ACCEPTED = "ACCEPTED"
STATUS_PREPARING = "PREPARING"
STATUS_OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
STATUS_DELIVERED = "DELIVERED"
STATUS_CANCELLED = "CANCELLED"
STATUSES_AN_ORDER_CAN_MOVE_TO = {
    STATUS_PLACED: (STATUS_ACCEPTED, STATUS_CANCELLED),
    STATUS_ACCEPTED: (STATUS_PREPARING, STATUS_CANCELLED),
    STATUS_PREPARING: (STATUS_OUT_FOR_DELIVERY,),  # cooking has started, so it's too late to cancel
    STATUS_OUT_FOR_DELIVERY: (STATUS_DELIVERED,),
    STATUS_DELIVERED: (),
    STATUS_CANCELLED: (),
}
STATUSES_THAT_ARE_FINISHED = {status for status, next_ones in STATUSES_AN_ORDER_CAN_MOVE_TO.items() if not next_ones}

SIMULATED_MINUTES_UNTIL_RESTAURANT_ACCEPTS = 1
SIMULATED_MINUTES_UNTIL_COOKING_STARTS = 2


def work_out_simulated_minute_each_status_happens(order: OrderTable) -> dict[str, int]:
    """Minutes after placing (in simulated time). Delivery lands exactly on the ETA we promised."""
    leaves_the_restaurant_at = max(order.prep_minutes, SIMULATED_MINUTES_UNTIL_COOKING_STARTS + 1)
    arrives_at = max(leaves_the_restaurant_at + 1, order.prep_minutes + order.travel_minutes)
    return {
        STATUS_ACCEPTED: SIMULATED_MINUTES_UNTIL_RESTAURANT_ACCEPTS,
        STATUS_PREPARING: SIMULATED_MINUTES_UNTIL_COOKING_STARTS,
        STATUS_OUT_FOR_DELIVERY: leaves_the_restaurant_at,
        STATUS_DELIVERED: arrives_at,
    }


def convert_simulated_minutes_into_real_time_after_placing(order: OrderTable, simulated_minutes: float) -> datetime:
    # ORDER_SIMULATOR_SPEED=30 makes a 30-minute delivery take 1 real minute, which is handy for demos.
    real_minutes = simulated_minutes / app_settings.simulated_minutes_per_real_minute
    return order.placed_at + timedelta(minutes=real_minutes)


def find_when_order_should_be_delivered(order: OrderTable) -> datetime:
    simulated_delivery_minute = work_out_simulated_minute_each_status_happens(order)[STATUS_DELIVERED]
    return convert_simulated_minutes_into_real_time_after_placing(order, simulated_delivery_minute)


def move_order_to_status(
    database_session: Session, order: OrderTable, new_status: str, happened_at: datetime, **other_columns_to_change
) -> bool:
    """Moves the order one step, or returns False if another request moved it first. The caller commits.

    "UPDATE ... WHERE status = <the status we saw>" does the check and the change in one database step. Without it, a slow
    status check could overwrite a cancellation that happened in between and bring the order back to life.
    """
    status_we_saw = order.status
    if new_status not in STATUSES_AN_ORDER_CAN_MOVE_TO[status_we_saw]:
        raise ValueError(f"An order can't go from {status_we_saw} to {new_status}")
    rows_changed = database_session.execute(
        update(OrderTable)
        .where(OrderTable.id == order.id, OrderTable.status == status_we_saw)
        .values(status=new_status, **other_columns_to_change)
    ).rowcount
    if rows_changed != 1:
        database_session.rollback()  # also makes the session forget the old status, so the next look is fresh
        return False
    order.status_history.append(OrderStatusEventTable(status=new_status, happened_at=happened_at))
    return True


def bring_order_status_up_to_date(database_session: Session, order: OrderTable, current_time: datetime) -> None:
    something_changed = False
    for status_name, simulated_minute in work_out_simulated_minute_each_status_happens(order).items():
        scheduled_time = convert_simulated_minutes_into_real_time_after_placing(order, simulated_minute)
        if status_name != find_next_status_after(order.status):
            continue  # already behind us, or the order was cancelled
        if scheduled_time > current_time:
            break
        if not move_order_to_status(database_session, order, status_name, scheduled_time):
            return  # another request is updating this order right now and records exactly the same times
        something_changed = True
    if something_changed:
        database_session.commit()


def find_next_status_after(current_status: str) -> str | None:
    return next((status for status in STATUSES_AN_ORDER_CAN_MOVE_TO[current_status] if status != STATUS_CANCELLED), None)


def check_if_order_can_still_be_cancelled(current_status: str) -> bool:
    return STATUS_CANCELLED in STATUSES_AN_ORDER_CAN_MOVE_TO[current_status]
