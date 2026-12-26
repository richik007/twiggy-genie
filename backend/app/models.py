"""Database tables written as SQLAlchemy classes: one class = one table, one column attribute = one column.

Column names stay short (email, price, city...) because they are the data itself: they appear in Supabase's
table editor, in SQL, and in our JSON. Everything else (classes, relationships, helpers) is named in full.
"""

from datetime import UTC, date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, TypeDecorator, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import BaseClassForEveryDatabaseTable


def current_time_in_utc_for_saving_timestamps() -> datetime:
    return datetime.now(UTC)


class TimestampAlwaysStoredInUtc(TypeDecorator):
    """SQLite forgets time zones; this type saves UTC and always hands back timezone-aware datetimes."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, timestamp_being_saved, _database_dialect):
        if timestamp_being_saved is not None:
            if timestamp_being_saved.tzinfo is None:
                timestamp_being_saved = timestamp_being_saved.replace(tzinfo=UTC)
            timestamp_being_saved = timestamp_being_saved.astimezone(UTC)
        return timestamp_being_saved

    def process_result_value(self, timestamp_read_from_database, _database_dialect):
        if timestamp_read_from_database is not None and timestamp_read_from_database.tzinfo is None:
            timestamp_read_from_database = timestamp_read_from_database.replace(tzinfo=UTC)
        return timestamp_read_from_database


class UserAccountTable(BaseClassForEveryDatabaseTable):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(120), default="")
    is_eval_user: Mapped[bool] = mapped_column(Boolean, default=False)
    address: Mapped[str] = mapped_column(String(500), default="")
    city: Mapped[str] = mapped_column(String(80), default="")
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    diet: Mapped[str] = mapped_column(String(20), default="veg")
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    default_budget: Mapped[int] = mapped_column(Integer, default=500)
    created_at: Mapped[datetime] = mapped_column(TimestampAlwaysStoredInUtc, default=current_time_in_utc_for_saving_timestamps)

    login_tokens_owned_by_user: Mapped[list["LoginTokenTable"]] = relationship(
        back_populates="user_who_owns_token", cascade="all, delete-orphan"
    )
    shopping_cart_of_user: Mapped["CartTable | None"] = relationship(
        back_populates="user_who_owns_cart", cascade="all, delete-orphan"
    )


class LoginTokenTable(BaseClassForEveryDatabaseTable):
    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), default="session")
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TimestampAlwaysStoredInUtc, default=current_time_in_utc_for_saving_timestamps)
    expires_at: Mapped[datetime] = mapped_column(TimestampAlwaysStoredInUtc)

    user_who_owns_token: Mapped[UserAccountTable] = relationship(back_populates="login_tokens_owned_by_user")


class RestaurantTable(BaseClassForEveryDatabaseTable):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    city: Mapped[str] = mapped_column(String(80), index=True)
    area: Mapped[str] = mapped_column(String(120), default="")
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    cuisines: Mapped[list[str]] = mapped_column(JSON, default=list)
    rating: Mapped[float] = mapped_column(Float, default=0.0)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    opens_at: Mapped[str | None] = mapped_column(String(5))
    closes_at: Mapped[str | None] = mapped_column(String(5))
    avg_prep_min: Mapped[int] = mapped_column(Integer, default=20)

    dishes_on_menu: Mapped[list["DishTable"]] = relationship(
        back_populates="restaurant_serving_this_dish", order_by="DishTable.id"
    )


class DishTable(BaseClassForEveryDatabaseTable):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    cuisine: Mapped[str] = mapped_column(String(80), default="")
    diet_type: Mapped[str] = mapped_column(String(10), default="nonveg")
    is_jain: Mapped[bool] = mapped_column(Boolean, default=False)
    spice_level: Mapped[int] = mapped_column(Integer, default=0)
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    price: Mapped[int] = mapped_column(Integer)
    prep_time_min: Mapped[int] = mapped_column(Integer, default=20)
    rating: Mapped[float] = mapped_column(Float, default=0.0)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)

    restaurant_serving_this_dish: Mapped[RestaurantTable] = relationship(back_populates="dishes_on_menu")


class CartTable(BaseClassForEveryDatabaseTable):
    __tablename__ = "carts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"))
    allergens_from_chat: Mapped[list[str]] = mapped_column(JSON, default=list)  # "no peanuts today", for this cart only
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        TimestampAlwaysStoredInUtc,
        default=current_time_in_utc_for_saving_timestamps,
        onupdate=current_time_in_utc_for_saving_timestamps,
    )
    # Every save adds 1 to the version and only works if nobody else saved first ("WHERE version = 7"). So two requests
    # that read the same cart can never both change it, or both order it: the slower one gets a StaleDataError.
    __mapper_args__ = {"version_id_col": version}
    user_who_owns_cart: Mapped[UserAccountTable] = relationship(back_populates="shopping_cart_of_user")
    restaurant_this_cart_orders_from: Mapped[RestaurantTable | None] = relationship()
    dishes_in_cart: Mapped[list["CartItemTable"]] = relationship(
        back_populates="cart_this_line_belongs_to", cascade="all, delete-orphan", order_by="CartItemTable.id"
    )


class CartItemTable(BaseClassForEveryDatabaseTable):
    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("cart_id", "dish_id", name="one_line_per_dish_in_a_cart"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    cart_id: Mapped[int] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int] = mapped_column(Integer, default=1)

    cart_this_line_belongs_to: Mapped[CartTable] = relationship(back_populates="dishes_in_cart")
    dish_in_this_line: Mapped[DishTable] = relationship()


class OrderConfirmationTable(BaseClassForEveryDatabaseTable):
    """Issued by preview_order. place_order only works with one of these: valid, unexpired, unused, same cart."""

    __tablename__ = "order_confirmations"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cart_fingerprint: Mapped[str] = mapped_column(String(64))
    total: Mapped[int] = mapped_column(Integer)
    needs_second_yes: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TimestampAlwaysStoredInUtc)
    expires_at: Mapped[datetime] = mapped_column(TimestampAlwaysStoredInUtc)
    used_at: Mapped[datetime | None] = mapped_column(TimestampAlwaysStoredInUtc)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"))


class OrderTable(BaseClassForEveryDatabaseTable):
    """A placed order. Restaurant and dish details are COPIED in (no foreign keys to them), so the order
    history stays correct even if the menu changes or the dataset is reloaded."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Unique, so even a bug in our code could not turn one confirmation into two orders. Empty only in orders placed
    # before this column existed.
    confirmation_id: Mapped[str | None] = mapped_column(String(40), unique=True, index=True)
    restaurant_id: Mapped[str] = mapped_column(String(64))
    restaurant_name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), index=True)
    subtotal: Mapped[int] = mapped_column(Integer)
    delivery_fee: Mapped[int] = mapped_column(Integer)
    gst: Mapped[int] = mapped_column(Integer)
    total: Mapped[int] = mapped_column(Integer)
    distance_km: Mapped[float] = mapped_column(Float)
    prep_minutes: Mapped[int] = mapped_column(Integer)
    travel_minutes: Mapped[int] = mapped_column(Integer)
    eta_min: Mapped[int] = mapped_column(Integer)
    delivery_address: Mapped[str] = mapped_column(String(500), default="")
    placed_at: Mapped[datetime] = mapped_column(TimestampAlwaysStoredInUtc)
    cancelled_at: Mapped[datetime | None] = mapped_column(TimestampAlwaysStoredInUtc)
    cancel_reason: Mapped[str] = mapped_column(String(300), default="")

    dishes_ordered: Mapped[list["OrderItemTable"]] = relationship(
        back_populates="order_this_line_belongs_to", cascade="all, delete-orphan", order_by="OrderItemTable.id"
    )
    status_history: Mapped[list["OrderStatusEventTable"]] = relationship(
        back_populates="order_this_event_belongs_to",
        cascade="all, delete-orphan",
        order_by="OrderStatusEventTable.happened_at",
    )


class OrderItemTable(BaseClassForEveryDatabaseTable):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    dish_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    unit_price: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)

    order_this_line_belongs_to: Mapped[OrderTable] = relationship(back_populates="dishes_ordered")


class OrderStatusEventTable(BaseClassForEveryDatabaseTable):
    __tablename__ = "order_status_events"
    __table_args__ = (UniqueConstraint("order_id", "status", name="each_status_happens_once_per_order"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20))
    happened_at: Mapped[datetime] = mapped_column(TimestampAlwaysStoredInUtc)

    order_this_event_belongs_to: Mapped[OrderTable] = relationship(back_populates="status_history")


class FoodSafetyDecisionTable(BaseClassForEveryDatabaseTable):
    """One row each time a dish was checked before entering a cart: allowed or blocked, and the proof."""

    __tablename__ = "food_safety_decisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    dish_id: Mapped[str] = mapped_column(String(64))
    dish_name: Mapped[str] = mapped_column(String(200))
    was_allowed: Mapped[bool] = mapped_column(Boolean)
    reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    evidence: Mapped[list[dict]] = mapped_column(JSON, default=list)
    decided_at: Mapped[datetime] = mapped_column(TimestampAlwaysStoredInUtc)


class GenieChatTable(BaseClassForEveryDatabaseTable):
    """One conversation with Genie. The user's browser makes up chat_id; it only has to be unique for that user."""

    __tablename__ = "genie_chats"
    __table_args__ = (UniqueConstraint("user_id", "chat_id", name="one_row_per_chat_of_a_user"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    chat_id: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(80))
    messages: Mapped[list[dict]] = mapped_column(JSON, default=list)
    open_bill: Mapped[dict | None] = mapped_column(JSON)
    answering_since: Mapped[datetime | None] = mapped_column(TimestampAlwaysStoredInUtc)
    updated_at: Mapped[datetime] = mapped_column(TimestampAlwaysStoredInUtc)


class MessagesSentTodayTable(BaseClassForEveryDatabaseTable):
    """How many messages one user, or everybody together, sent to Genie on one day (Indian time)."""

    __tablename__ = "messages_sent_today"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    who: Mapped[str] = mapped_column(String(40), primary_key=True)  # "user 5" or "everybody"
    messages: Mapped[int]
