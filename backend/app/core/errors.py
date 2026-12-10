"""One error envelope for every failure the API can produce."""

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    """A business-rule failure with a stable machine-readable code."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 409,
        details: dict | None = None,
        headers: dict[str, str] | None = None,
    ):
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        self.headers = headers or {}
        super().__init__(message)

    def to_dict(self) -> dict:
        body: dict = {"code": self.code, "message": self.message}
        if self.details:
            body["details"] = self.details
        return {"error": body}


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict(), headers=exc.headers)


# Pydantic's own words, translated. A customer is told what to change, not what
# the validator thought: "value is not a valid email address: An email address
# must have an @-sign" is a sentence written for whoever wrote the schema.
_FIELD_MESSAGES = {
    "missing": "This is required.",
    "string_too_short": "Too short.",
    "string_too_long": "Too long.",
    "string_type": "Enter text.",
    "int_parsing": "Enter a whole number.",
    "int_type": "Enter a whole number.",
    "float_parsing": "Enter a number.",
    "decimal_parsing": "Enter a number.",
    "bool_parsing": "Enter true or false.",
    "greater_than": "That number is too small.",
    "greater_than_equal": "That number is too small.",
    "less_than": "That number is too large.",
    "less_than_equal": "That number is too large.",
    "datetime_parsing": "Enter a date and time.",
    "uuid_parsing": "That identifier is not valid.",
    "enum": "Choose one of the offered values.",
    "value_error": "That value is not valid.",
}


def _field_message(error: dict) -> str:
    """One plain sentence for one field."""
    kind = error.get("type", "")
    ctx = error.get("ctx") or {}
    if kind == "missing":
        return _FIELD_MESSAGES["missing"]
    if kind == "string_too_short":
        minimum = ctx.get("min_length")
        if minimum == 1:
            return "This is required."
        return f"Use at least {minimum} characters." if minimum else _FIELD_MESSAGES[kind]
    if kind == "string_too_long":
        maximum = ctx.get("max_length")
        return f"Use at most {maximum} characters." if maximum else _FIELD_MESSAGES[kind]
    if kind == "greater_than" or kind == "greater_than_equal":
        limit = ctx.get("gt", ctx.get("ge"))
        return f"That number must be at least {limit}." if limit is not None else _FIELD_MESSAGES[kind]
    if kind == "less_than" or kind == "less_than_equal":
        limit = ctx.get("lt", ctx.get("le"))
        return f"That number must be at most {limit}." if limit is not None else _FIELD_MESSAGES[kind]
    if kind == "value_error":
        # An annotated type or a field validator: its reason is the useful part,
        # and the validator's preamble is not. Pydantic puts a raised exception
        # under "error" and an annotated type's explanation under "reason".
        reason = str(ctx.get("reason") or ctx.get("error") or "").strip()
        reason = reason.removeprefix("Value error, ")
        return reason.rstrip(".") + "." if reason else _FIELD_MESSAGES[kind]
    return _FIELD_MESSAGES.get(kind, "That value is not valid.")


async def validation_error_handler(_: Request, exc: Exception) -> JSONResponse:
    """Answer a bad payload in the same envelope as every other failure.

    FastAPI's default is a bare `{"detail": [...]}` in a shape nothing else in
    this API uses, so a client reading `error.message` showed a customer nothing
    at all when they mistyped their email. Each bad field is named, with one plain
    sentence about it.
    """
    errors = getattr(exc, "errors", lambda: [])()
    fields: dict[str, str] = {}
    for error in errors:
        location = [str(part) for part in error.get("loc", ()) if part not in ("body", "query", "path")]
        if not location:
            continue
        # One sentence per field: the first problem is the one to fix.
        fields.setdefault(location[-1], _field_message(error))
    message = (
        "Check the highlighted field and try again."
        if len(fields) == 1
        else "Check the highlighted fields and try again."
    )
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": message,
                "details": {"fields": fields},
            }
        },
    )
