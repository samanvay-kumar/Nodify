import pytest

from app.engine.templates import (
    initial_context,
    is_supported_path,
    render,
    resolve,
    template_paths,
    with_node_output,
)

CONTEXT = with_node_output(
    initial_context({"ticket_id": "T-1", "amount": 42, "tags": ["a", "b"], "meta": {"vip": True}}),
    "review",
    {"fields": {"reason": "duplicate charge"}, "completed_by": "u1"},
)


def test_exact_placeholder_keeps_the_raw_type() -> None:
    assert render("{{trigger.payload.amount}}", CONTEXT) == 42
    assert render("{{trigger.payload.tags}}", CONTEXT) == ["a", "b"]
    assert render("{{ trigger.payload.meta.vip }}", CONTEXT) is True


def test_interpolation_builds_text() -> None:
    assert render(
        "Ticket {{trigger.payload.ticket_id}} for {{trigger.payload.amount}}", CONTEXT
    ) == ("Ticket T-1 for 42")
    assert render("tags={{trigger.payload.tags}}", CONTEXT) == 'tags=["a","b"]'


def test_missing_value_is_none_alone_and_empty_inside_text() -> None:
    assert render("{{trigger.payload.nope}}", CONTEXT) is None
    assert render("x{{trigger.payload.nope}}y", CONTEXT) == "xy"
    assert resolve("nodes.unknown.output.x", CONTEXT) is None


def test_render_walks_dicts_and_lists() -> None:
    value = {
        "t": "{{trigger.payload.ticket_id}}",
        "r": ["{{nodes.review.output.fields.reason}}", 1],
    }
    assert render(value, CONTEXT) == {"t": "T-1", "r": ["duplicate charge", 1]}


def test_list_indexes_resolve() -> None:
    assert resolve("trigger.payload.tags.1", CONTEXT) == "b"
    assert resolve("trigger.payload.tags.9", CONTEXT) is None


@pytest.mark.parametrize(
    "path",
    ["trigger", "trigger.other", "nodes.review", "nodes.review.input.x", "context", "__class__"],
)
def test_only_supported_roots_resolve(path: str) -> None:
    assert not is_supported_path(path)
    assert resolve(path, CONTEXT) is None


def test_templates_are_looked_up_never_evaluated() -> None:
    assert render("{{__import__('os').system('true')}}", CONTEXT) is None
    assert (
        render("a {{trigger.payload.amount * 2}} b", CONTEXT)
        == "a {{trigger.payload.amount * 2}} b"
    )


def test_with_node_output_does_not_mutate() -> None:
    base = initial_context({})
    updated = with_node_output(base, "a", {"x": 1})
    assert base["nodes"] == {}
    assert updated["nodes"]["a"]["output"] == {"x": 1}


def test_template_paths_finds_every_placeholder() -> None:
    value = {"a": "{{trigger.payload.x}} and {{nodes.n.output.y}}", "b": ["{{trigger.payload.z}}"]}
    assert list(template_paths(value)) == [
        "trigger.payload.x",
        "nodes.n.output.y",
        "trigger.payload.z",
    ]
