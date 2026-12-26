"""Errors raised by the service layer."""


class BadRequest(Exception):
    """The client sent a request the service cannot accept."""
