"""The logged-in user's own profile."""

from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.dependencies import DatabaseSession, LoggedInUser
from app.models import FoodSafetyDecisionTable
from app.schemas import OneFoodSafetyDecisionResponse, ProfileUpdateRequestBody, UserProfileResponse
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


@router_for_my_profile.get("/safety-decisions", response_model=list[OneFoodSafetyDecisionResponse])
def show_why_dishes_were_allowed_or_blocked(
    logged_in_user: LoggedInUser, database_session: DatabaseSession, limit: Annotated[int, Query(ge=1, le=100)] = 20
):
    return database_session.scalars(
        select(FoodSafetyDecisionTable)
        .where(FoodSafetyDecisionTable.user_id == logged_in_user.id)
        .order_by(FoodSafetyDecisionTable.id.desc())
        .limit(limit)
    ).all()
