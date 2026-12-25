"""The logged-in user's own profile."""

from fastapi import APIRouter

from app.dependencies import DatabaseSession, LoggedInUser
from app.schemas import ProfileUpdateRequestBody, UserProfileResponse
from app.services.user_accounts import update_only_the_profile_fields_the_user_sent

router_for_my_profile = APIRouter(prefix="/api/me", tags=["profile"])


@router_for_my_profile.get("", response_model=UserProfileResponse)
def show_my_profile(logged_in_user: LoggedInUser) -> UserProfileResponse:
    return UserProfileResponse.model_validate(logged_in_user)


@router_for_my_profile.put("/profile", response_model=UserProfileResponse)
def update_my_profile(
    profile_changes: ProfileUpdateRequestBody, logged_in_user: LoggedInUser, database_session: DatabaseSession
) -> UserProfileResponse:
    updated_user = update_only_the_profile_fields_the_user_sent(database_session, logged_in_user, profile_changes)
    return UserProfileResponse.model_validate(updated_user)
