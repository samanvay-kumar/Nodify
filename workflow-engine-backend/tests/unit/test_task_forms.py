import uuid

import pytest

from app.core.errors import AppError
from app.services.task_forms import FormLookups, validate_form

KNOWN_FILE = uuid.uuid4()
ACTIVE_USER = uuid.uuid4()
LOOKUPS = FormLookups(
    file_exists=lambda file_id: file_id == KNOWN_FILE,
    user_is_active=lambda user_id: user_id == ACTIVE_USER,
)
SCHEMA = [
    {"name": "reason", "type": "text", "required": True},
    {"name": "amount", "type": "number"},
    {"name": "due", "type": "date"},
    {"name": "level", "type": "single_select", "options": ["low", "high"], "default": "low"},
    {"name": "tags", "type": "multi_select", "options": ["a", "b"]},
    {"name": "evidence", "type": "file"},
    {"name": "owner", "type": "user"},
]


def details(exc: pytest.ExceptionInfo[AppError]) -> dict[str, str]:
    return {detail.field: detail.message for detail in exc.value.details}


def test_valid_form_is_cleaned_with_defaults() -> None:
    values = validate_form(
        SCHEMA,
        {
            "reason": "double charge",
            "amount": "12.5",
            "due": "2026-12-31",
            "tags": ["a"],
            "evidence": str(KNOWN_FILE),
            "owner": str(ACTIVE_USER),
        },
        LOOKUPS,
    )
    assert values["amount"] == 12.5
    assert values["due"] == "2026-12-31"
    assert values["level"] == "low"
    assert values["evidence"] == str(KNOWN_FILE)


def test_each_bad_field_gets_its_own_detail() -> None:
    with pytest.raises(AppError) as raised:
        validate_form(
            SCHEMA,
            {"amount": "lots", "level": "urgent", "tags": ["z"], "extra": 1},
            LOOKUPS,
        )
    assert raised.value.status_code == 422
    fields = details(raised)
    assert {"fields.reason", "fields.amount", "fields.level", "fields.extra"} <= set(fields)
    assert any(name.startswith("fields.tags") for name in fields)


def test_required_text_cannot_be_blank() -> None:
    with pytest.raises(AppError) as raised:
        validate_form(SCHEMA, {"reason": ""}, LOOKUPS)
    assert "fields.reason" in details(raised)


def test_references_must_exist_in_the_tenant() -> None:
    with pytest.raises(AppError) as raised:
        validate_form(
            SCHEMA,
            {"reason": "x", "evidence": str(uuid.uuid4()), "owner": str(uuid.uuid4())},
            LOOKUPS,
        )
    assert details(raised) == {
        "fields.evidence": "unknown file",
        "fields.owner": "not an active user",
    }


def test_rejection_does_not_require_fields_but_still_checks_types() -> None:
    assert validate_form(SCHEMA, {}, LOOKUPS, enforce_required=False)["reason"] is None
    with pytest.raises(AppError):
        validate_form(SCHEMA, {"amount": "x"}, LOOKUPS, enforce_required=False)
