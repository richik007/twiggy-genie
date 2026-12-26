"""Starts a real Twiggy server on a free port. The evals that will use it come later."""

import socket
import threading
import time
from contextlib import contextmanager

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
