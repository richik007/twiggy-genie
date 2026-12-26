"""Tells long streams that the server was asked to stop.

A server that is being replaced finishes the answers it has started. A live order stream can last an hour, so it would keep the
old server alive until Kubernetes kills it, together with every chat reply it was still writing. Streams that check
server_is_stopping() end within two seconds, and the web app connects again, to the new server.
"""

import signal
import threading

_a_stop_signal_arrived = threading.Event()


def server_is_stopping() -> bool:
    return _a_stop_signal_arrived.is_set()


def listen_for_stop_signals() -> None:
    """Call this while the server starts. uvicorn already listens for the same signals, so ours passes them on."""
    if threading.current_thread() is not threading.main_thread():
        return  # the tests run servers in other threads, where Python allows no signal handlers
    for stop_signal in (signal.SIGTERM, signal.SIGINT):
        uvicorns_handler = signal.getsignal(stop_signal)

        def remember_and_pass_on(signal_number, stack_frame, uvicorns_handler=uvicorns_handler):
            _a_stop_signal_arrived.set()
            if callable(uvicorns_handler):
                uvicorns_handler(signal_number, stack_frame)

        signal.signal(stop_signal, remember_and_pass_on)
