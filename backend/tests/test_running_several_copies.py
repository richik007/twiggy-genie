"""What must hold when several copies of the server run, start together, and are replaced one by one."""

import json
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app import genie_agent, server_shutdown
from app.database import DATABASE_IS_SQLITE, BaseClassForEveryDatabaseTable, create_database_session, database_engine
from app.database import give_each_request_its_own_database_session_and_close_it_after as database_session_dependency
from app.dataset_loader import fill_database_with_restaurants_if_it_is_empty
from app.main import twiggy_commerce_api
from app.models import GenieChatTable, RestaurantTable
from app.routers import genie as genie_routes
from scripts.run_evals import run_twiggy_on_a_free_port
from tests.conftest import create_test_user_and_return_auth_headers
from tests.test_genie_agent import ScriptedModel

BACKEND_FOLDER = Path(__file__).resolve().parent.parent
needs_postgres = pytest.mark.skipif(DATABASE_IS_SQLITE, reason="SQLite is only used by one copy")


@pytest.fixture
def order_being_cooked(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests)
    api_client_for_tests.post("/api/cart/items", headers=user, json={"dish_id": "d1"})
    confirmation_id = api_client_for_tests.post("/api/orders/preview", headers=user).json()["confirmation_id"]
    order = api_client_for_tests.post("/api/orders", headers=user, json={"confirmation_id": confirmation_id}).json()
    return f"/api/genie/orders/{order['order_id']}/live", user


@needs_postgres
def test_three_copies_can_create_the_tables_at_the_same_moment():
    with database_engine.begin() as connection:
        BaseClassForEveryDatabaseTable.metadata.drop_all(connection)
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
    migrate = [sys.executable, "-m", "alembic", "upgrade", "head"]
    copies = [subprocess.Popen(migrate, cwd=BACKEND_FOLDER, stderr=subprocess.PIPE, text=True) for _ in range(3)]
    for copy in copies:
        _output, error_text = copy.communicate(timeout=60)
        assert copy.returncode == 0, error_text


@needs_postgres
def test_three_copies_fill_an_empty_database_only_once():
    with create_database_session() as database_session:
        for table in reversed(BaseClassForEveryDatabaseTable.metadata.sorted_tables):
            database_session.execute(table.delete())
        database_session.commit()
    problems = []

    def start_like_a_server():
        try:
            with create_database_session() as database_session:
                fill_database_with_restaurants_if_it_is_empty(database_session)
        except Exception as problem:
            problems.append(problem)

    copies = [threading.Thread(target=start_like_a_server) for _ in range(3)]
    for copy in copies:
        copy.start()
    for copy in copies:
        copy.join()
    with create_database_session() as database_session:
        assert database_session.scalar(select(func.count()).select_from(RestaurantTable)) == 120
    assert problems == []


def test_a_stopping_server_ends_live_streams(api_client_for_tests, order_being_cooked, monkeypatch):
    live_url, user = order_being_cooked
    answers = iter([False, True])  # the stop signal arrives while the order is still being cooked
    monkeypatch.setattr(genie_routes, "server_is_stopping", lambda: next(answers))
    monkeypatch.setattr(genie_routes, "SECONDS_BETWEEN_ORDER_CHECKS", 0)
    assert '"PLACED"' in api_client_for_tests.get(live_url, headers=user).text


def test_a_silent_stream_gives_signs_of_life(api_client_for_tests, order_being_cooked, monkeypatch, fake_clock_for_tests):
    live_url, user = order_being_cooked
    monkeypatch.setattr(genie_routes, "SECONDS_BETWEEN_SIGNS_OF_LIFE", 0.05)
    monkeypatch.setattr(genie_routes, "SECONDS_BETWEEN_ORDER_CHECKS", 0.3)
    threading.Timer(0.2, fake_clock_for_tests.move_forward_by_minutes, [120]).start()
    lines = [line for line in api_client_for_tests.get(live_url, headers=user).text.split("\n\n") if line]
    assert ": still here" in lines
    assert [json.loads(line[6:])["status"] for line in lines if line.startswith("data: ")] == ["PLACED", "DELIVERED"]


def test_the_stop_signal_is_noticed_and_passed_on_to_uvicorn(monkeypatch):
    monkeypatch.setattr(server_shutdown, "_a_stop_signal_arrived", threading.Event())
    signals_uvicorn_got = []
    handlers_before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
    try:
        signal.signal(signal.SIGTERM, lambda number, _frame: signals_uvicorn_got.append(number))
        server_shutdown.listen_for_stop_signals()
        assert not server_shutdown.server_is_stopping()
        signal.raise_signal(signal.SIGTERM)
        assert server_shutdown.server_is_stopping() and signals_uvicorn_got == [signal.SIGTERM]
    finally:
        for number, handler in handlers_before.items():
            signal.signal(number, handler)


def test_a_database_that_is_down_gives_a_clear_answer_but_the_server_stays_alive(api_client_for_tests):
    def fail_to_connect():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    twiggy_commerce_api.dependency_overrides[database_session_dependency] = fail_to_connect
    try:
        not_ready = api_client_for_tests.get("/health/ready")
        assert not_ready.status_code == 503 and not_ready.json()["error"]["code"] == "database_unavailable"
        assert api_client_for_tests.get("/health").status_code == 200
    finally:
        twiggy_commerce_api.dependency_overrides.clear()


def test_a_chat_is_free_again_after_the_browser_left(monkeypatch):
    class SlowModel(ScriptedModel):
        def _generate(self, *arguments, **options):
            time.sleep(0.5)
            return super()._generate(*arguments, **options)

    monkeypatch.setattr(genie_agent, "create_chat_model_from_settings", lambda: SlowModel(script=["Hi!"] * 6))
    with run_twiggy_on_a_free_port() as server_url:
        token = httpx.post(f"{server_url}/api/eval/token", json={"diet": "veg", "city": "Pune"}).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        for seconds_until_the_user_leaves in (0, 0, 0, 0.02, 0.1, 0.3):  # 0 hits the moment the chat is being claimed
            body = {"chat_id": f"left after {seconds_until_the_user_leaves}", "message": "hi"}
            with httpx.stream("POST", f"{server_url}/api/genie/chat", headers=headers, json=body):
                time.sleep(seconds_until_the_user_leaves)
            time.sleep(0.8)
        with create_database_session() as database_session:
            chats = database_session.scalars(select(GenieChatTable)).all()
    assert chats and all(chat.answering_since is None for chat in chats)
