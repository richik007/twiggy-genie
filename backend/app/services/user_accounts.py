"""Creating user accounts and editing profiles."""

import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import BusinessRuleBrokenError
from app.models import UserAccountTable
from app.schemas import EvalTokenRequestBody, ProfileUpdateRequestBody, SignupRequestBody
from app.security import hash_password_so_database_never_stores_the_real_password

PROFILE_FIELDS_THAT_MAY_BE_CLEARED_TO_EMPTY = {"lat", "lng"}


def create_user_account_from_signup_form(database_session: Session, signup_form: SignupRequestBody) -> UserAccountTable:
    email_already_used = (
        database_session.scalar(select(UserAccountTable.id).where(UserAccountTable.email == signup_form.email)) is not None
    )
    if email_already_used:
        raise BusinessRuleBrokenError("email_taken", "An account with this email already exists.", 409)
    new_user = UserAccountTable(
        email=signup_form.email,
        password_hash=hash_password_so_database_never_stores_the_real_password(signup_form.password),
        name=signup_form.name.strip(),
        address=signup_form.address.strip(),
        city=signup_form.city,
        lat=signup_form.lat,
        lng=signup_form.lng,
        diet=signup_form.diet,
        allergens=signup_form.allergens,
        default_budget=signup_form.default_budget,
    )
    database_session.add(new_user)
    database_session.commit()
    return new_user


def create_throwaway_user_for_hackathon_tests(database_session: Session, eval_profile: EvalTokenRequestBody) -> UserAccountTable:
    throwaway_user = UserAccountTable(
        email=f"eval-{secrets.token_hex(8)}@eval.twiggy.local",
        password_hash=None,  # eval users can only use their token, never a password
        name="Eval user",
        is_eval_user=True,
        city=eval_profile.city,
        diet=eval_profile.diet,
        allergens=eval_profile.allergens,
        default_budget=eval_profile.budget,
    )
    database_session.add(throwaway_user)
    database_session.commit()
    return throwaway_user


def update_only_the_profile_fields_the_user_sent(
    database_session: Session, user: UserAccountTable, profile_changes: ProfileUpdateRequestBody
) -> UserAccountTable:
    fields_the_user_sent = profile_changes.model_dump(exclude_unset=True)
    city_changed_without_new_pin = (
        "city" in fields_the_user_sent and fields_the_user_sent["city"] != user.city and "lat" not in fields_the_user_sent
    )
    if city_changed_without_new_pin:
        # an old map pin from another city would make every restaurant look hundreds of km away
        fields_the_user_sent["lat"] = fields_the_user_sent["lng"] = None
    for field_name, new_value in fields_the_user_sent.items():
        if new_value is None and field_name not in PROFILE_FIELDS_THAT_MAY_BE_CLEARED_TO_EMPTY:
            continue
        setattr(user, field_name, new_value.strip() if isinstance(new_value, str) else new_value)
    database_session.commit()
    return user
