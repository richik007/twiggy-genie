"""Typed shapes of the JSON going in and out of the API. The MCP tools reuse these classes.

Class names are long and descriptive. Field names stay short because they ARE the JSON keys that clients
(and the hackathon's automated tests) send and read, e.g. {"diet": "veg", "allergens": [...]}.
"""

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
