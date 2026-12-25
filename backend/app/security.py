"""Password hashing and login (bearer) tokens.

Passwords: PBKDF2-SHA256 with a random salt, from Python's standard library (no extra package).
Tokens: long random strings; only their SHA-256 hash is stored, so a leaked database can't be used to log in.
The same token works for the REST API and the MCP server.
"""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LoginTokenTable, UserAccountTable
from app.settings import app_settings

PASSWORD_HASH_SCHEME_NAME_STORED_WITH_EACH_HASH = "pbkdf2_sha256"
PREFIX_THAT_MAKES_TWIGGY_TOKENS_EASY_TO_RECOGNISE = "twg_"


def hash_password_so_database_never_stores_the_real_password(plain_text_password: str) -> str:
    random_salt = secrets.token_hex(16)
    hashing_rounds = app_settings.password_hashing_rounds
    password_hash = hashlib.pbkdf2_hmac("sha256", plain_text_password.encode(), random_salt.encode(), hashing_rounds).hex()
    return f"{PASSWORD_HASH_SCHEME_NAME_STORED_WITH_EACH_HASH}${hashing_rounds}${random_salt}${password_hash}"


def check_typed_password_against_stored_hash(typed_password: str, stored_password_hash: str | None) -> bool:
    if not stored_password_hash:
        return False
    try:
        scheme_name, hashing_rounds, random_salt, expected_hash = stored_password_hash.split("$")
    except ValueError:
        return False
    if scheme_name != PASSWORD_HASH_SCHEME_NAME_STORED_WITH_EACH_HASH:
        return False
    hash_of_typed_password = hashlib.pbkdf2_hmac(
        "sha256", typed_password.encode(), random_salt.encode(), int(hashing_rounds)
    ).hex()
    return hmac.compare_digest(hash_of_typed_password, expected_hash)


def hash_login_token_so_a_leaked_database_cannot_be_used_to_log_in(raw_login_token: str) -> str:
    return hashlib.sha256(raw_login_token.encode()).hexdigest()


def create_login_token_for_user_and_save_only_its_hash(
    database_session: Session, user: UserAccountTable, token_kind: str = "session"
) -> str:
    raw_login_token = PREFIX_THAT_MAKES_TWIGGY_TOKENS_EASY_TO_RECOGNISE + secrets.token_urlsafe(32)
    token_expiry_time = datetime.now(UTC) + timedelta(hours=app_settings.hours_before_login_token_expires)
    database_session.add(
        LoginTokenTable(
            user_id=user.id,
            token_hash=hash_login_token_so_a_leaked_database_cannot_be_used_to_log_in(raw_login_token),
            kind=token_kind,
            expires_at=token_expiry_time,
        )
    )
    database_session.commit()
    return raw_login_token


def find_saved_token_row_by_raw_token(database_session: Session, raw_login_token: str) -> LoginTokenTable | None:
    hashed_token = hash_login_token_so_a_leaked_database_cannot_be_used_to_log_in(raw_login_token)
    return database_session.scalar(select(LoginTokenTable).where(LoginTokenTable.token_hash == hashed_token))


def find_user_who_owns_this_login_token(database_session: Session, raw_login_token: str | None) -> UserAccountTable | None:
    if not raw_login_token:
        return None
    saved_token_row = find_saved_token_row_by_raw_token(database_session, raw_login_token)
    token_is_unusable = saved_token_row is None or saved_token_row.revoked or saved_token_row.expires_at <= datetime.now(UTC)
    if token_is_unusable:
        return None
    return saved_token_row.user_who_owns_token


def revoke_login_token_so_it_stops_working(database_session: Session, raw_login_token: str | None) -> None:
    if not raw_login_token:
        return
    saved_token_row = find_saved_token_row_by_raw_token(database_session, raw_login_token)
    if saved_token_row is not None:
        saved_token_row.revoked = True
        database_session.commit()
