"""POST /api/eval/token: the hackathon's automated tests call this to get a fresh test user and token."""

from fastapi import APIRouter

from app.dependencies import DatabaseSession
from app.errors import BusinessRuleBrokenError
from app.schemas import EvalTokenRequestBody, EvalTokenResponse
from app.security import create_login_token_for_user_and_save_only_its_hash
from app.services.user_accounts import create_throwaway_user_for_hackathon_tests
from app.settings import app_settings

router_for_hackathon_test_tokens = APIRouter(prefix="/api/eval", tags=["eval"])


@router_for_hackathon_test_tokens.post("/token", response_model=EvalTokenResponse)
def create_test_user_with_profile_and_return_token(
    eval_profile: EvalTokenRequestBody, database_session: DatabaseSession
) -> EvalTokenResponse:
    if not app_settings.allow_eval_token_endpoint_for_hackathon_tests:
        raise BusinessRuleBrokenError("not_found", "Not found.", 404)
    throwaway_user = create_throwaway_user_for_hackathon_tests(database_session, eval_profile)
    return EvalTokenResponse(
        token=create_login_token_for_user_and_save_only_its_hash(database_session, throwaway_user, token_kind="eval")
    )
