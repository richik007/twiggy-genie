"""FastAPI dependencies: small functions FastAPI runs BEFORE a route, to hand it a database session and the user."""

from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.database import give_each_request_its_own_database_session_and_close_it_after
from app.errors import BusinessRuleBrokenError
from app.models import UserAccountTable
from app.security import find_user_who_owns_this_login_token


def read_bearer_token_from_authorization_header(
    authorization_header_value: Annotated[str | None, Header(alias="Authorization")] = None,
) -> str | None:
    if not authorization_header_value:
        return None
    auth_scheme, _space, token_text = authorization_header_value.partition(" ")
    if auth_scheme.lower() != "bearer" or not token_text.strip():
        return None
    return token_text.strip()


def get_logged_in_user_or_reject_request_with_401(
    raw_login_token: Annotated[str | None, Depends(read_bearer_token_from_authorization_header)],
    database_session: Annotated[Session, Depends(give_each_request_its_own_database_session_and_close_it_after)],
) -> UserAccountTable:
    logged_in_user = find_user_who_owns_this_login_token(database_session, raw_login_token)
    if logged_in_user is None:
        raise BusinessRuleBrokenError("unauthorized", "Missing, invalid or expired bearer token.", 401)
    return logged_in_user


# Short aliases so route signatures read like a sentence: def view_cart(user: LoggedInUser, database_session: DatabaseSession)
DatabaseSession = Annotated[Session, Depends(give_each_request_its_own_database_session_and_close_it_after)]
LoggedInUser = Annotated[UserAccountTable, Depends(get_logged_in_user_or_reject_request_with_401)]
RawLoginTokenFromHeader = Annotated[str | None, Depends(read_bearer_token_from_authorization_header)]
