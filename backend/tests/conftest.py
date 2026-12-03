"""Global offline guardrails for the backend test suite.

Every backend test inherits this fixture.  A test must inject an in-memory
provider, fake probe, or httpx MockTransport.  Any attempt to resolve a real
hostname or open a socket fails the test, even if application code catches the
original network exception.
"""

import socket

import pytest


@pytest.fixture(autouse=True)
def deny_external_network(monkeypatch):
    attempts = []

    def blocked(operation):
        def fail(*args, **kwargs):
            attempts.append((operation, args, kwargs))
            raise AssertionError(
                "Offline test attempted external network operation: %s" % operation
            )

        return fail

    monkeypatch.setattr(socket, "create_connection", blocked("create_connection"))
    monkeypatch.setattr(socket.socket, "connect", blocked("socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", blocked("socket.connect_ex"))
    monkeypatch.setattr(socket, "getaddrinfo", blocked("getaddrinfo"))

    yield

    assert attempts == [], "A network attempt was caught by the offline test guard"
