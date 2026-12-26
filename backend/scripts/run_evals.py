"""Starts a real Twiggy server on a free port. The evals that will use it come later."""

import json
import socket
import threading
import time
from contextlib import contextmanager

import httpx
import uvicorn


@contextmanager
def run_twiggy_on_a_free_port():
    """The tests use this too: the MCP client and Genie need a real server to connect to."""
    from app.main import twiggy_commerce_api

    listening_socket = socket.socket()
    listening_socket.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(twiggy_commerce_api, log_level="warning"))
    server_thread = threading.Thread(target=server.run, kwargs={"sockets": [listening_socket]}, daemon=True)
    server_thread.start()
    while not server.started:
        if not server_thread.is_alive():
            raise RuntimeError("The server stopped while starting.")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{listening_socket.getsockname()[1]}"
    finally:
        server.should_exit = True
        server_thread.join(timeout=10)


def send_chat_message(http_client: httpx.Client, chat_id: str, user_message: str) -> list[dict]:
    chat_body = {"chat_id": chat_id, "message": user_message}
    with http_client.stream("POST", "/api/genie/chat", json=chat_body) as response:
        response.raise_for_status()
        return [json.loads(line.removeprefix("data: ")) for line in response.iter_lines() if line.startswith("data: ")]
