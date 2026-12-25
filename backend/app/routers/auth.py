"""Sign up, log in, log out."""

from functools import cache

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.dependencies import DatabaseSession, LoggedInUser, RawLoginTokenFromHeader
from app.errors import BusinessRuleBrokenError
from app.models import UserAccountTable
from app.rate_limits import LimitOnRecentEvents
from app.schemas import LoginRequestBody, LoginSuccessResponse, SignupRequestBody, UserProfileResponse
from app.security import (
    check_typed_password_against_stored_hash,
    create_login_token_for_user_and_save_only_its_hash,
    hash_password_so_database_never_stores_the_real_password,
    revoke_login_token_so_it_stops_working,
)
from app.services.user_accounts import create_user_account_from_signup_form

router_for_login_and_signup = APIRouter(prefix="/api/auth", tags=["auth"])
wrong_passwords_typed_recently = LimitOnRecentEvents(max_events=10, minutes_to_remember=15)


@cache
def make_dummy_password_hash_so_unknown_emails_take_as_long_as_real_ones() -> str:
    # If unknown emails were rejected instantly but real ones took 0.3 s to hash, an attacker could time
    # the login to discover which emails have accounts. Checking against this dummy keeps both equally slow.
    return hash_password_so_database_never_stores_the_real_password("not-a-real-password")


@router_for_login_and_signup.post("/signup", response_model=LoginSuccessResponse, status_code=201)
def sign_up_new_user_and_return_login_token(
    signup_form: SignupRequestBody, database_session: DatabaseSession
) -> LoginSuccessResponse:
    new_user = create_user_account_from_signup_form(database_session, signup_form)
    return LoginSuccessResponse(
        token=create_login_token_for_user_and_save_only_its_hash(database_session, new_user),
        user=UserProfileResponse.model_validate(new_user),
    )


@router_for_login_and_signup.post("/login", response_model=LoginSuccessResponse)
def log_in_with_email_and_password_and_return_new_token(
    login_form: LoginRequestBody, request: Request, database_session: DatabaseSession
) -> LoginSuccessResponse:
    # Counted per email AND address, so a stranger guessing passwords can't lock the real owner out.
    who_is_trying = f"{login_form.email.strip().lower()} from {request.client.host if request.client else 'unknown'}"
    if wrong_passwords_typed_recently.is_reached(who_is_trying):
        raise BusinessRuleBrokenError("too_many_attempts", "Too many wrong passwords. Try again in 15 minutes.", 429)
    user_with_this_email = database_session.scalar(
        select(UserAccountTable).where(UserAccountTable.email == login_form.email.strip().lower())
    )
    hash_to_check_against = (
        user_with_this_email.password_hash
        if user_with_this_email
        else make_dummy_password_hash_so_unknown_emails_take_as_long_as_real_ones()
    )
    password_is_correct = check_typed_password_against_stored_hash(login_form.password, hash_to_check_against)
    if user_with_this_email is None or not password_is_correct:
        wrong_passwords_typed_recently.record_one(who_is_trying)
        raise BusinessRuleBrokenError("invalid_credentials", "Email or password is wrong.", 401)
    return LoginSuccessResponse(
        token=create_login_token_for_user_and_save_only_its_hash(database_session, user_with_this_email),
        user=UserProfileResponse.model_validate(user_with_this_email),
    )


@router_for_login_and_signup.post("/logout", status_code=204)
def log_out_by_revoking_the_current_token(
    database_session: DatabaseSession, raw_login_token: RawLoginTokenFromHeader, _logged_in_user: LoggedInUser
) -> None:
    revoke_login_token_so_it_stops_working(database_session, raw_login_token)
