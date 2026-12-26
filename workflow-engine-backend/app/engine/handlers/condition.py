from app.engine.conditions import evaluate
from app.engine.graph import ConditionNode
from app.engine.steps import StepKind, StepResult
from app.engine.templates import Context, render


def run_condition(node: ConditionNode, context: Context) -> StepResult:
    expression = node.config.model_dump(mode="json")
    result = evaluate(expression, context)
    return StepResult(
        StepKind.ADVANCE,
        handle="true" if result else "false",
        output={"result": result},
        input=render(expression, context),
    )
