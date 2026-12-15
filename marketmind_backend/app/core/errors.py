from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Business error mapped to a JSON error response."""

    def __init__(self, status_code: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def not_found(what: str) -> AppError:
    return AppError(404, "not_found", f"{what} not found")


def conflict(message: str, details: Any = None) -> AppError:
    return AppError(409, "conflict", message, details)


def unprocessable(message: str, details: Any = None) -> AppError:
    return AppError(422, "validation_error", message, details)
