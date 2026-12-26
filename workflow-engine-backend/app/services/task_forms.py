"""Validates a submitted task form against the task's form_schema snapshot (ARCHITECTURE §6).

A Pydantic model is built from the snapshot's fields, so the rules come from one definition.
References (``file``, ``user``) are checked through lookups the caller provides, which keeps
this module free of database access.
"""

import datetime
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, ValidationError, create_model

from app.core.errors import AppError
from app.schemas.common import ErrorDetail
from app.schemas.tasks import TaskField

_MAX_TEXT = 10_000


@dataclass(frozen=True)
class FormLookups:
    file_exists: Callable[[uuid.UUID], bool]
    user_is_active: Callable[[uuid.UUID], bool]


def validate_form(
    form_schema: list[dict[str, Any]],
    data: dict[str, Any],
    lookups: FormLookups,
    *,
    enforce_required: bool = True,
) -> dict[str, Any]:
    """The cleaned, JSON-ready form values, or AppError 422 with one detail per bad field.

    ``enforce_required=False`` is used for rejections: a reviewer may reject without
    filling in the form, but whatever they do send must still be valid.
    """
    fields = [TaskField.model_validate(item) for item in form_schema]
    definitions: dict[str, Any] = {}
    for field in fields:
        annotation = _annotation(field)
        if field.required and enforce_required:
            definitions[field.name] = (annotation, ...)
        else:
            definitions[field.name] = (annotation | None, field.default)
    model = create_model(  # type: ignore[call-overload]
        "TaskForm", __config__=ConfigDict(extra="forbid"), **definitions
    )
    try:
        values: dict[str, Any] = model.model_validate(data).model_dump(mode="json")
    except ValidationError as exc:
        raise _invalid(
            [
                ErrorDetail(
                    field=".".join(["fields", *(str(part) for part in error["loc"])]),
                    message=error["msg"],
                )
                for error in exc.errors()
            ]
        ) from None

    problems = []
    for field in fields:
        value = values.get(field.name)
        if value is None:
            continue
        if field.type == "file" and not lookups.file_exists(uuid.UUID(value)):
            problems.append(ErrorDetail(field=f"fields.{field.name}", message="unknown file"))
        if field.type == "user" and not lookups.user_is_active(uuid.UUID(value)):
            problems.append(ErrorDetail(field=f"fields.{field.name}", message="not an active user"))
    if problems:
        raise _invalid(problems)
    return values


def _annotation(field: TaskField) -> Any:
    match field.type:
        case "text":
            min_length = 1 if field.required else 0
            return Annotated[str, Field(min_length=min_length, max_length=_MAX_TEXT)]
        case "number":
            return float
        case "date":
            return datetime.date
        case "single_select":
            return Literal[tuple(field.options)]  # type: ignore[valid-type]
        case "multi_select":
            return list[Literal[tuple(field.options)]]  # type: ignore[valid-type]
        case "file" | "user":
            return uuid.UUID
    raise ValueError(f"unknown field type {field.type!r}")


def _invalid(details: list[ErrorDetail]) -> AppError:
    return AppError(422, "validation_error", "The form has invalid fields", details)
