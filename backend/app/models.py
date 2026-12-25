"""Database tables written as SQLAlchemy classes: one class = one table, one column attribute = one column.

Column names stay short (email, price, city...) because they are the data itself: they appear in Supabase's
table editor, in SQL, and in our JSON. Everything else (classes, relationships, helpers) is named in full.
"""

from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, TypeDecorator, UniqueConstraint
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
    updated_at: Mapped[datetime] = mapped_column(
        TimestampAlwaysStoredInUtc,
        default=current_time_in_utc_for_saving_timestamps,
        onupdate=current_time_in_utc_for_saving_timestamps,
    )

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
