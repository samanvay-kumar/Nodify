from app.engine.conditions import evaluate, explain
from app.engine.templates import render


def recorded(expr, context):
    return render(expr, context)


def test_rules_carry_recorded_values_and_outcomes():
    expr = {
        "logic": "AND",
        "rules": [{"left": "{{trigger.payload.amount}}", "op": ">", "right": "5000"}],
    }
    ctx = {"trigger": {"payload": {"amount": 7500}}}
    tree = explain(recorded(expr, ctx), evaluate(expr, ctx))
    assert tree == {
        "logic": "AND",
        "result": True,
        "rules": [{"left": 7500, "op": ">", "right": "5000", "result": True}],
    }


def test_short_circuit_marks_unreached_rules_including_nested_groups():
    expr = {
        "logic": "OR",
        "rules": [
            {"left": "{{trigger.payload.vip}}", "op": "==", "right": "true"},
            {
                "logic": "AND",
                "rules": [{"left": "{{trigger.payload.amount}}", "op": ">", "right": "1"}],
            },
        ],
    }
    ctx = {"trigger": {"payload": {"vip": True, "amount": 5}}}
    tree = explain(recorded(expr, ctx), evaluate(expr, ctx))
    assert tree["result"] is True
    assert tree["rules"][0]["result"] is True
    assert tree["rules"][1] == {
        "logic": "AND",
        "result": None,
        "rules": [{"left": 5, "op": ">", "right": "1", "result": None}],
    }


def test_and_stops_at_first_false_and_missing_value_is_null():
    expr = {
        "logic": "AND",
        "rules": [
            {"left": "{{trigger.payload.missing}}", "op": ">", "right": "1"},
            {"left": "{{trigger.payload.amount}}", "op": ">", "right": "1"},
        ],
    }
    ctx = {"trigger": {"payload": {"amount": 5}}}
    tree = explain(recorded(expr, ctx), evaluate(expr, ctx))
    assert tree["result"] is False
    assert tree["rules"][0] == {"left": None, "op": ">", "right": "1", "result": False}
    assert tree["rules"][1]["result"] is None


def test_recorded_text_is_not_rendered_again():
    # A payload value that looks like a template must be compared as the literal text it was.
    tree = explain(
        {"logic": "AND", "rules": [{"left": "{{secret}}", "op": "==", "right": "{{secret}}"}]}, True
    )
    assert tree is not None
    assert tree["rules"][0]["left"] == "{{secret}}"


def test_mismatch_with_recorded_result_or_unreadable_input_gives_nothing():
    rec = {"logic": "AND", "rules": [{"left": 1, "op": "==", "right": "1"}]}
    assert explain(rec, False) is None
    assert explain({"rules": []}, True) is None
