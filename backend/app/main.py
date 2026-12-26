"""The FastAPI app: wires settings, database, error handling and every router together.

Start it with:  uvicorn app.main:twiggy_commerce_api --reload
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, TimeoutError

from app.database import create_database_session
from app.dataset_loader import fill_database_with_restaurants_if_it_is_empty
from app.dependencies import DatabaseSession
from app.errors import BusinessRuleBrokenError
from app.mcp_server import add_mcp_endpoint_to_app, build_twiggy_mcp_server
from app.routers.auth import router_for_login_and_signup
from app.routers.cart import router_for_shopping_cart
from app.routers.eval_tokens import router_for_hackathon_test_tokens
from app.routers.genie import router_for_genie
from app.routers.orders import router_for_orders
from app.routers.profile import router_for_my_profile
from app.routers.restaurants import router_for_restaurants_and_menus
from app.server_shutdown import listen_for_stop_signals
from app.settings import BACKEND_FOLDER_SO_PATHS_WORK_FROM_ANY_FOLDER, app_settings

# Print our own INFO lines, such as one per MCP tool call. Python hides everything below WARNING by default.
twiggys_own_log = logging.getLogger("app")
twiggys_own_log.setLevel(logging.INFO)
twiggys_own_log.propagate = False  # the MCP SDK also prints everything that reaches the root log, so lines came twice
twiggys_own_log.addHandler(logging.StreamHandler())
twiggys_own_log.handlers[0].setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))

FOLDER_WITH_THE_BUILT_WEB_APP = BACKEND_FOLDER_SO_PATHS_WORK_FROM_ANY_FOLDER.parent / "frontend" / "dist"


@asynccontextmanager
async def run_setup_when_server_starts(fastapi_app: FastAPI):
    listen_for_stop_signals()
    # Tables are created by Alembic migrations (alembic upgrade head), never here.
    if app_settings.fill_empty_database_with_restaurants_on_startup:
        with create_database_session() as startup_database_session:
            fill_database_with_restaurants_if_it_is_empty(startup_database_session)
    mcp_server = build_twiggy_mcp_server()
    async with mcp_server.session_manager.run():
        fastapi_app.state.mcp_session_manager = mcp_server.session_manager
        yield


twiggy_commerce_api = FastAPI(title="Twiggy Commerce API", version="1.0.0", lifespan=run_setup_when_server_starts)

twiggy_commerce_api.add_middleware(
    CORSMiddleware,
    allow_origins=list(app_settings.websites_allowed_to_call_api_from_browser),
    allow_methods=["*"],
    allow_headers=["*"],
)


@twiggy_commerce_api.exception_handler(BusinessRuleBrokenError)
async def turn_business_rule_errors_into_clean_json_responses(
    _incoming_request: Request, business_rule_error: BusinessRuleBrokenError
) -> JSONResponse:
    extra_headers = {"WWW-Authenticate": "Bearer"} if business_rule_error.http_status_code == 401 else None
    return JSONResponse(
        status_code=business_rule_error.http_status_code,
        content={"error": business_rule_error.convert_to_json_friendly_dict()},
        headers=extra_headers,
    )


@twiggy_commerce_api.exception_handler(OperationalError)  # no connection, or it broke
@twiggy_commerce_api.exception_handler(TimeoutError)  # every connection stayed busy for 30 seconds
async def say_so_when_the_database_does_not_answer(_incoming_request: Request, database_error: Exception) -> JSONResponse:
    twiggys_own_log.error("The database does not answer: %s", str(database_error).splitlines()[0])
    problem = {"code": "database_unavailable", "message": "Twiggy can't reach its database right now. Try again in a moment."}
    return JSONResponse(status_code=503, content={"error": problem}, headers={"Retry-After": "5"})


@twiggy_commerce_api.get("/health", tags=["health"])
async def report_server_process_is_alive_for_liveness_checks() -> dict:
    # "async" matters: a normal function needs one of 40 worker threads. If a slow database keeps them all busy, this check
    # would fail too, and Kubernetes would restart healthy servers in the middle of a database problem.
    return {"status": "ok"}


@twiggy_commerce_api.get("/health/ready", tags=["health"])
def report_server_can_reach_database_for_readiness_checks(database_session: DatabaseSession) -> dict:
    database_session.execute(text("SELECT 1"))
    return {"status": "ready"}


for one_router in (
    router_for_login_and_signup,
    router_for_my_profile,
    router_for_restaurants_and_menus,
    router_for_shopping_cart,
    router_for_orders,
    router_for_genie,
    router_for_hackathon_test_tokens,
):
    twiggy_commerce_api.include_router(one_router)
add_mcp_endpoint_to_app(twiggy_commerce_api)

# Last, because "/" matches every path. Missing until the web app is built (npm run build), and then only /docs works.
if FOLDER_WITH_THE_BUILT_WEB_APP.is_dir():
    twiggy_commerce_api.mount("/", StaticFiles(directory=FOLDER_WITH_THE_BUILT_WEB_APP, html=True))
