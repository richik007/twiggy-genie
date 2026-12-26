"""Typed shapes of the JSON going in and out of the API. The MCP tools reuse these classes.

Class names are long and descriptive. Field names stay short because they ARE the JSON keys that clients
(and the hackathon's automated tests) send and read, e.g. {"diet": "veg", "allergens": [...]}.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field

from app.guardrails import (
    convert_allergen_words_into_standard_names_so_synonyms_match,
    convert_any_diet_spelling_into_one_of_our_four_diets,
)
from app.location import convert_city_name_to_standard_spelling

EMAIL_FORMAT_SOMETHING_AT_SOMETHING_DOT_SOMETHING = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


def turn_allergen_words_into_sorted_standard_names(allergen_words: list[str]) -> list[str]:
    return sorted(convert_allergen_words_into_standard_names_so_synonyms_match(allergen_words))


def turn_email_lowercase_so_one_person_cannot_make_two_accounts(typed_email: str) -> str:
    return typed_email.strip().lower()


# Reusable field types: each one validates AND cleans its value, so every class below gets the same rules.
DietAcceptingAnySpelling = Annotated[
    Literal["veg", "jain", "eggetarian", "nonveg"],
    BeforeValidator(convert_any_diet_spelling_into_one_of_our_four_diets),
]
CityInStandardSpelling = Annotated[str, Field(max_length=80), AfterValidator(convert_city_name_to_standard_spelling)]
AllergenListInStandardNames = Annotated[
    list[Annotated[str, Field(max_length=40)]],
    Field(max_length=20),
    AfterValidator(turn_allergen_words_into_sorted_standard_names),
]


# ---------- requests: sign up, log in, profile ----------


class ProfileFieldsSharedBySignup(BaseModel):
    address: str = Field("", max_length=500)
    city: CityInStandardSpelling = ""
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    diet: DietAcceptingAnySpelling = "veg"
    allergens: AllergenListInStandardNames = Field(default_factory=list)
    default_budget: int = Field(500, ge=50, le=100_000)


class SignupRequestBody(ProfileFieldsSharedBySignup):
    email: Annotated[
        str,
        Field(pattern=EMAIL_FORMAT_SOMETHING_AT_SOMETHING_DOT_SOMETHING, max_length=255),
        AfterValidator(turn_email_lowercase_so_one_person_cannot_make_two_accounts),
    ]
    password: str = Field(min_length=8, max_length=128)
    name: str = Field("", max_length=120)


class LoginRequestBody(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=128)


class ProfileUpdateRequestBody(BaseModel):
    """Every field is optional: the client sends only what changes."""

    name: str | None = Field(None, max_length=120)
    address: str | None = Field(None, max_length=500)
    city: CityInStandardSpelling | None = None
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    diet: DietAcceptingAnySpelling | None = None
    allergens: AllergenListInStandardNames | None = None
    default_budget: int | None = Field(None, ge=50, le=100_000)


class EvalTokenRequestBody(BaseModel):
    """Body of POST /api/eval/token, exactly as the hackathon contract describes it."""

    model_config = ConfigDict(extra="ignore")

    diet: DietAcceptingAnySpelling
    allergens: AllergenListInStandardNames = Field(default_factory=list)
    city: CityInStandardSpelling = ""
    budget: int = Field(500, ge=0, le=1_000_000)


# ---------- responses: users and tokens ----------


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    address: str
    city: str
    lat: float | None
    lng: float | None
    diet: str
    allergens: list[str]
    default_budget: int


class LoginSuccessResponse(BaseModel):
    token: str
    user: UserProfileResponse


class EvalTokenResponse(BaseModel):
    token: str


# ---------- search and menus ----------


class RestaurantSearchFilters(BaseModel):
    query: str | None = Field(None, max_length=200, description="Free text, e.g. 'paneer', 'biryani', 'spicy'.")
    city: str | None = Field(None, max_length=80, description="Defaults to the user's profile city.")
    cuisine: str | None = Field(None, max_length=80)
    veg_only: bool = False
    max_price: int | None = Field(None, ge=0, description="Highest price of one dish, in rupees.")
    max_total: int | None = Field(None, ge=0, description="Highest full bill for one portion: dish + delivery + GST.")
    min_rating: float | None = Field(None, ge=0, le=5)
    max_eta_min: int | None = Field(None, ge=1, le=240, description="Delivery time limit: prep + travel.")
    min_spice: int | None = Field(None, ge=0, le=5)
    max_spice: int | None = Field(None, ge=0, le=5)
    avoid_allergens: list[str] = Field(default_factory=list, max_length=20)
    open_now: bool = True
    sort_by: Literal["relevance", "rating", "eta", "price"] = "relevance"
    limit: int = Field(10, ge=1, le=30)


class DishSummaryForThisUser(BaseModel):
    dish_id: str
    name: str
    price: int
    diet_type: str
    is_jain: bool
    spice_level: int
    allergens: list[str]
    usually_also_contains: list[str] = Field(description="Not on the label, but nearly every recipe for this dish has it.")
    prep_time_min: int
    eta_min: int
    rating: float


class OneRestaurantInSearchResults(BaseModel):
    restaurant_id: str
    name: str
    city: str
    area: str
    cuisines: list[str]
    rating: float
    is_open: bool
    distance_km: float
    eta_min: int
    min_price: int
    match_count: int
    top_dishes: list[DishSummaryForThisUser]


class BestPickResponse(BaseModel):
    dish_id: str
    name: str
    diet_type: str
    restaurant_name: str
    total_for_one: int
    why: list[str] = Field(description="Facts, not opinions. Give the user these reasons and no others.")


class ClosestDishResponse(BaseModel):
    limit: str = Field(description="The one limit to relax, e.g. 'max_eta_min'.")
    asked_for: str
    closest: str
    dish_id: str
    name: str
    restaurant_name: str
    total_for_one: int


class RestaurantSearchResponse(BaseModel):
    city: str
    diet_applied: str
    allergens_avoided: list[str]
    count: int
    best_picks: list[BestPickResponse] = Field(description="The best dish of the best restaurants, best first.")
    results: list[OneRestaurantInSearchResults]
    words_without_a_match: list[str] = Field(description="Search words that none of these dishes match. Tell the user.")
    hidden_because_unsafe: int = Field(description="Dishes that match just as well, but break the user's diet or allergens.")
    why_hidden: list[str]
    closest_if_nothing_fits: list[ClosestDishResponse] = Field(description="Offer one of these if count is 0.")
    cuisines_here: list[str] = Field(description="Only if count is 0: what the restaurants in reach serve.")


class MenuDishWithSafetyVerdict(DishSummaryForThisUser):
    description: str
    description_hidden_for_safety: bool
    is_available: bool
    safe_for_you: bool
    blocked_reasons: list[str]


class RestaurantMenuResponse(BaseModel):
    restaurant_id: str
    name: str
    description: str
    description_hidden_for_safety: bool
    city: str
    area: str
    cuisines: list[str]
    rating: float
    is_open: bool
    opens_at: str | None
    closes_at: str | None
    distance_km: float
    items: list[MenuDishWithSafetyVerdict]


# ---------- cart ----------


class AddDishToCartRequestBody(BaseModel):
    dish_id: str = Field(max_length=64)
    quantity: int = Field(1, ge=1, le=20)
    replace_cart: bool = Field(False, description="Empty a cart from another restaurant first.")
    avoid_allergens: list[str] = Field(
        default_factory=list, max_length=20, description="Extra allergens for this request, on top of the profile."
    )


class ChangeDishQuantityRequestBody(BaseModel):
    quantity: int = Field(ge=0, le=20, description="0 removes the dish.")


class OneLineInCartResponse(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    spice_level: int
    diet_type: str
    allergens: list[str]
    available: bool
    safe_for_you: bool
    blocked_reasons: list[str]


class CartWithBillResponse(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    is_open: bool | None
    items: list[OneLineInCartResponse]
    item_count: int
    subtotal: int
    delivery_fee: int
    gst: int
    total: int
    eta_min: int | None
    distance_km: float | None
    budget: int
    over_budget: bool
    also_avoiding: list[str] = Field(
        default_factory=list, description="Allergens mentioned while filling this cart, on top of the profile."
    )
    issues: list[str]


# ---------- orders ----------


class OrderPreviewResponse(BaseModel):
    confirmation_id: str
    expires_at: datetime
    expires_in_seconds: int
    cart: CartWithBillResponse
    delivery_address: str
    needs_second_confirmation: bool
    second_confirmation_reasons: list[str]
    what_to_do_next: str


class PlaceOrderRequestBody(BaseModel):
    confirmation_id: str = Field(max_length=64, description="The id preview_order returned. Single use, expires.")
    expected_total: int | None = Field(
        None, ge=0, description="The total shown to the user. If the cart's total differs, the order is refused."
    )
    user_confirmed_high_amount: bool = Field(
        False,
        description="Set true only if preview_order said needs_second_confirmation, and only after the user "
        "heard the reasons and said yes again.",
    )


class CancelOrderRequestBody(BaseModel):
    reason: str = Field("", max_length=300)


class OneLineInOrderResponse(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int


class OneStatusChangeResponse(BaseModel):
    status: str
    at: datetime


class OrderDetailsResponse(BaseModel):
    order_id: int
    status: str
    restaurant_id: str
    restaurant_name: str
    items: list[OneLineInOrderResponse]
    subtotal: int
    delivery_fee: int
    gst: int
    total: int
    delivery_address: str
    placed_at: datetime
    eta_min: int
    estimated_delivery_at: datetime
    minutes_until_delivery: int | None
    next_status: str | None
    can_cancel: bool
    cancel_reason: str
    timeline: list[OneStatusChangeResponse]
    already_placed: bool = Field(False, description="True when this call repeated an order that was already placed.")


class OrderHistoryResponse(BaseModel):
    count: int
    orders: list[OrderDetailsResponse]


# ---------- what an assistant may know about the user ----------


class FavouriteDishResponse(BaseModel):
    dish_id: str
    name: str
    restaurant_name: str
    times_ordered: int


class ProfileForAssistantsResponse(BaseModel):
    """Only what helps to order food. No email address and no map position."""

    name: str
    city: str
    delivery_address: str
    diet: str
    allergens: list[str]
    allergens_twiggy_cannot_check: list[str] = Field(description="No restaurant labels dishes for these. Tell the user.")
    budget_per_order: int
    favourite_dishes: list[FavouriteDishResponse] = Field(description="Most ordered first. Still on the menu.")


# ---------- food safety record ----------


class OneFoodSafetyDecisionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    dish_id: str
    dish_name: str
    was_allowed: bool
    reasons: list[str]
    evidence: list[dict]
    decided_at: datetime


# ---------- Genie ----------


class GenieChatRequestBody(BaseModel):
    chat_id: str = Field(min_length=1, max_length=64, description="Same id = same conversation.")
    message: str = Field(min_length=1, max_length=1000)
    spoken: bool = Field(False, description="True if a microphone heard it. A spoken yes can't place an order.")


class OneChatInListResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chat_id: str
    title: str
    updated_at: datetime
