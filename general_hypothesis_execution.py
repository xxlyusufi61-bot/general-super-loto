"""Safe, declarative hypothesis execution for GENERAL.

Only a small JSON expression language is interpreted. Model-supplied Python,
imports, dynamic evaluation, file access, network access, and arbitrary code are
never accepted or executed.
"""
from __future__ import annotations

import hashlib
import json
import math
import statistics
from datetime import date, timedelta
from decimal import Decimal, localcontext
from typing import Any

VERSION = "0.2.1"
ALLOWED_POOL_SIZES = {60}
MAX_AST_NODES = 32
MAX_AST_DEPTH = 8
MAX_ABS_LITERAL = 100_000
MAX_ABS_SCORE = 1_000_000_000
MAX_HISTORY_DRAWS = 64
DEFAULT_MIN_TRAIN_DRAWS = 40
RESEARCH_SCOPE_START = date(2020, 8, 2)

NUMERIC_BINARY_OPS = {"add", "sub", "mul", "div", "mod", "min", "max"}
COMPARISON_OPS = {"eq", "ne", "lt", "lte", "gt", "gte"}
BOOLEAN_BINARY_OPS = {"and", "or"}
VARIABLES = {"candidate", "value", "draw_age", "a_contains_candidate", "b_contains_candidate", "c_contains_candidate"}
TRIPLE_BOOLEAN_VARIABLES = {"a_contains_candidate", "b_contains_candidate", "c_contains_candidate"}


def _fail(message: str) -> None:
    raise ValueError("Safe hypothesis execution rejected: " + message)


def _canonical_date(value: Any, field: str) -> date:
    if not isinstance(value, str):
        _fail(field + " must be an ISO date string.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        _fail(field + " is not a valid ISO date.")
    if parsed.isoformat() != value:
        _fail(field + " must use YYYY-MM-DD.")
    return parsed


def _validate_node(
    node: Any,
    *,
    depth: int,
    state: dict[str, int],
    inside_aggregate: bool = False,
    inside_triple_aggregate: bool = False,
    allow_arbitrary_precision: bool = False,
) -> str:
    if depth > MAX_AST_DEPTH:
        _fail("expression depth exceeds the configured limit.")
    if not isinstance(node, dict) or not isinstance(node.get("op"), str):
        _fail("every expression node must be an object with an operator.")
    state["nodes"] += 1
    if state["nodes"] > MAX_AST_NODES:
        _fail("expression contains too many nodes.")
    op = node["op"]
    if op == "const":
        if set(node) != {"op", "value"}:
            _fail("const node keys are invalid.")
        value = node["value"]
        if isinstance(value, str):
            if not allow_arbitrary_precision:
                _fail("string-encoded arbitrary-precision constants are disabled for this execution path.")
            if (
                not value
                or not value.isascii()
                or not value.isdigit()
                or (len(value) > 1 and value.startswith("0"))
            ):
                _fail("arbitrary-precision integer constants must use canonical non-negative decimal text.")
            return "number"
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            _fail("numeric constants must be finite and within the safe bound.")
        if isinstance(value, int):
            if abs(value) > MAX_ABS_LITERAL:
                _fail("numeric constants must be finite and within the safe bound.")
        elif not math.isfinite(value) or abs(value) > MAX_ABS_LITERAL:
            _fail("numeric constants must be finite and within the safe bound.")
        return "number"
    if op == "var":
        if set(node) != {"op", "name"} or node.get("name") not in VARIABLES:
            _fail("variable node is invalid.")
        name = node["name"]
        if name in {"value", "draw_age"} and (not inside_aggregate or inside_triple_aggregate):
            _fail("number-history variables may only appear inside the number aggregate.")
        if name in TRIPLE_BOOLEAN_VARIABLES and not inside_triple_aggregate:
            _fail("A/B/C presence variables may only appear inside the consecutive-triple aggregate.")
        return "boolean" if name in TRIPLE_BOOLEAN_VARIABLES else "number"
    if op in {"aggregate_history_numbers", "aggregate_history_triples"}:
        if inside_aggregate:
            _fail("nested history aggregates are not supported.")
        if set(node) != {"op", "aggregate", "expression"}:
            _fail("history aggregate node keys are invalid.")
        aggregate = node.get("aggregate")
        if aggregate not in {"count", "sum"}:
            _fail("history aggregate must be count or sum.")
        state["aggregates"] += 1
        if state["aggregates"] > 1:
            _fail("exactly one history aggregate is allowed.")
        triple = op == "aggregate_history_triples"
        child_type = _validate_node(
            node.get("expression"), depth=depth + 1, state=state,
            inside_aggregate=True, inside_triple_aggregate=triple,
            allow_arbitrary_precision=allow_arbitrary_precision,
        )
        if aggregate == "count" and child_type != "boolean":
            _fail("count aggregate requires a boolean expression.")
        if aggregate == "sum" and child_type != "number":
            _fail("sum aggregate requires a numeric expression.")
        return "number"
    if op in {"abs", "not"}:
        if set(node) != {"op", "arg"}:
            _fail("unary node keys are invalid.")
        child_type = _validate_node(
            node.get("arg"), depth=depth + 1, state=state,
            inside_aggregate=inside_aggregate,
            inside_triple_aggregate=inside_triple_aggregate,
            allow_arbitrary_precision=allow_arbitrary_precision,
        )
        expected = "number" if op == "abs" else "boolean"
        if child_type != expected:
            _fail(op + " received an expression of the wrong type.")
        return expected
    if op in NUMERIC_BINARY_OPS | COMPARISON_OPS | BOOLEAN_BINARY_OPS:
        if set(node) != {"op", "left", "right"}:
            _fail("binary node keys are invalid.")
        left_type = _validate_node(
            node.get("left"), depth=depth + 1, state=state,
            inside_aggregate=inside_aggregate,
            inside_triple_aggregate=inside_triple_aggregate,
            allow_arbitrary_precision=allow_arbitrary_precision,
        )
        right_type = _validate_node(
            node.get("right"), depth=depth + 1, state=state,
            inside_aggregate=inside_aggregate,
            inside_triple_aggregate=inside_triple_aggregate,
            allow_arbitrary_precision=allow_arbitrary_precision,
        )
        if op in NUMERIC_BINARY_OPS | COMPARISON_OPS:
            if left_type != "number" or right_type != "number":
                _fail(op + " requires numeric operands.")
            return "number" if op in NUMERIC_BINARY_OPS else "boolean"
        if left_type != "boolean" or right_type != "boolean":
            _fail(op + " requires boolean operands.")
        return "boolean"
    _fail("operator is not in the allowlist: " + op)
    return "invalid"


def validate_execution_spec(
    value: Any,
    *,
    allow_arbitrary_precision: bool = False,
) -> dict[str, Any]:
    """Validate one declarative score program; large integer text is opt-in only."""
    if not isinstance(value, dict) or set(value) != {"schema_version", "score_expression"}:
        _fail("execution specification keys are invalid.")
    if type(value.get("schema_version")) is not int or value["schema_version"] != 1:
        _fail("unsupported execution specification version.")
    state = {"nodes": 0, "aggregates": 0}
    result_type = _validate_node(
        value.get("score_expression"),
        depth=1,
        state=state,
        allow_arbitrary_precision=allow_arbitrary_precision,
    )
    if result_type != "number":
        _fail("the final score expression must be numeric.")
    if state["aggregates"] != 1:
        _fail("the score expression must contain exactly one history aggregate.")
    # JSON round-tripping creates a detached plain-data representation.
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _validate_rows(
    rows: Any,
    *,
    pool_size: int,
    field: str,
    maximum: int,
) -> list[dict[str, Any]]:
    if not isinstance(rows, list) or not rows or len(rows) > maximum:
        _fail(field + " must be a non-empty list within the configured size limit.")
    checked: list[dict[str, Any]] = []
    previous: date | None = None
    previous_sequence_index: int | None = None
    sequence_mode: bool | None = None
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or set(row) not in (
            {"date", "numbers"}, {"date", "numbers", "sequence_index"}
        ):
            _fail(field + " row " + str(index) + " has an invalid shape.")
        has_sequence = "sequence_index" in row
        if sequence_mode is None:
            sequence_mode = has_sequence
        elif sequence_mode != has_sequence:
            _fail(field + " must either provide sequence_index for every row or for none.")
        current = _canonical_date(row.get("date"), field + " date")
        if previous is not None and current <= previous:
            _fail(field + " must be strictly chronological with unique dates.")
        if pool_size != 60 or current < RESEARCH_SCOPE_START:
            _fail(field + " contains a record outside the active 6-of-60 research scope.")
        numbers = row.get("numbers")
        if (
            not isinstance(numbers, list)
            or len(numbers) != 6
            or any(type(number) is not int for number in numbers)
            or len(set(numbers)) != 6
            or any(number < 1 or number > pool_size for number in numbers)
        ):
            _fail(field + " contains an invalid six-number draw for its regime.")
        item = {"date": current.isoformat(), "numbers": list(numbers)}
        if has_sequence:
            sequence_index = row["sequence_index"]
            if type(sequence_index) is not int or sequence_index < 0:
                _fail(field + " sequence_index must be a non-negative integer.")
            if previous_sequence_index is not None and sequence_index <= previous_sequence_index:
                _fail(field + " sequence_index values must be strictly increasing.")
            item["sequence_index"] = sequence_index
            previous_sequence_index = sequence_index
        checked.append(item)
        previous = current
    return checked


def _checked_number(
    value: Any,
    *,
    allow_large_decimal_intermediate: bool = False,
) -> float | int | Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        _fail("an expression produced a non-numeric result.")
    finite = value.is_finite() if isinstance(value, Decimal) else math.isfinite(value)
    out_of_range = abs(value) > MAX_ABS_SCORE
    if (
        not finite
        or (
            out_of_range
            and not (
                allow_large_decimal_intermediate
                and isinstance(value, Decimal)
            )
        )
    ):
        _fail("an expression produced a non-finite or out-of-range score.")
    return value


def _evaluate_node(
    node: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
    *,
    direction: str = "forward",
    decimal_mode: bool = False,
) -> bool | float | int | Decimal:
    if direction not in {"forward", "reverse"}:
        _fail("ranking direction must be forward or reverse.")
    op = node["op"]
    if op == "const":
        value = node["value"]
        return Decimal(str(value)) if decimal_mode else Decimal(value) if isinstance(value, str) else value
    if op == "var":
        return context[node["name"]]
    if op == "aggregate_history_numbers":
        aggregate = node["aggregate"]
        expression = node["expression"]
        ordered = list(reversed(history)) if direction == "forward" else list(history)
        explicit_sequence = bool(ordered) and all("sequence_index" in row for row in ordered)
        anchor = ordered[0].get("sequence_index", 0) if explicit_sequence else 0
        contributions = []
        total = 0
        for position, row in enumerate(ordered):
            age = (
                anchor - row["sequence_index"]
                if direction == "forward" and explicit_sequence
                else row["sequence_index"] - anchor
                if explicit_sequence
                else position
            )
            for number in row["numbers"]:
                local = {
                    "candidate": context["candidate"],
                    "value": number,
                    "draw_age": age,
                }
                result = _evaluate_node(expression, local, [], direction=direction, decimal_mode=decimal_mode)
                if aggregate == "count":
                    if not isinstance(result, bool):
                        _fail("count aggregate expression did not return a boolean.")
                    total += int(result)
                else:
                    contributions.append(
                        _checked_number(
                            result,
                            allow_large_decimal_intermediate=decimal_mode,
                        )
                    )
        if aggregate == "count":
            return total
        total_value = sum(contributions, Decimal(0)) if decimal_mode else math.fsum(contributions)
        return _checked_number(
            total_value,
            allow_large_decimal_intermediate=decimal_mode,
        )

    if op == "aggregate_history_triples":
        aggregate = node["aggregate"]
        expression = node["expression"]
        ordered = list(history) if direction == "forward" else list(reversed(history))
        explicit_sequence = bool(ordered) and all("sequence_index" in row for row in ordered)
        total = 0
        contributions = []
        for index in range(max(0, len(ordered) - 2)):
            a, b, c = ordered[index:index + 3]
            if explicit_sequence:
                a_index = a["sequence_index"]
                b_index = b["sequence_index"]
                c_index = c["sequence_index"]
                if direction == "forward":
                    adjacent = b_index == a_index + 1 and c_index == b_index + 1
                else:
                    adjacent = b_index == a_index - 1 and c_index == b_index - 1
                if not adjacent:
                    continue
            local = {
                "candidate": context["candidate"],
                "a_contains_candidate": context["candidate"] in a["numbers"],
                "b_contains_candidate": context["candidate"] in b["numbers"],
                "c_contains_candidate": context["candidate"] in c["numbers"],
            }
            result = _evaluate_node(expression, local, [], direction=direction, decimal_mode=decimal_mode)
            if aggregate == "count":
                if not isinstance(result, bool):
                    _fail("consecutive-triple count expression did not return a boolean.")
                total += int(result)
            else:
                contributions.append(_checked_number(
                    result,
                    allow_large_decimal_intermediate=decimal_mode,
                ))
        if aggregate == "count":
            return total
        total_value = sum(contributions, Decimal(0)) if decimal_mode else math.fsum(contributions)
        return _checked_number(
            total_value,
            allow_large_decimal_intermediate=decimal_mode,
        )

    if op == "abs":
        return _checked_number(
            abs(_evaluate_node(
                node["arg"],
                context,
                history,
                direction=direction,
                decimal_mode=decimal_mode,
            )),
            allow_large_decimal_intermediate=decimal_mode,
        )
    if op == "not":
        value = _evaluate_node(node["arg"], context, history, direction=direction, decimal_mode=decimal_mode)
        if not isinstance(value, bool):
            _fail("not received a non-boolean value.")
        return not value

    left = _evaluate_node(node["left"], context, history, direction=direction, decimal_mode=decimal_mode)
    if op == "and":
        if not isinstance(left, bool):
            _fail("and received a non-boolean left operand.")
        if not left:
            return False
        right = _evaluate_node(node["right"], context, history, direction=direction, decimal_mode=decimal_mode)
        if not isinstance(right, bool):
            _fail("and received a non-boolean right operand.")
        return right
    if op == "or":
        if not isinstance(left, bool):
            _fail("or received a non-boolean left operand.")
        if left:
            return True
        right = _evaluate_node(node["right"], context, history, direction=direction, decimal_mode=decimal_mode)
        if not isinstance(right, bool):
            _fail("or received a non-boolean right operand.")
        return right

    right = _evaluate_node(node["right"], context, history, direction=direction, decimal_mode=decimal_mode)
    if op == "add":
        result = left + right
    elif op == "sub":
        result = left - right
    elif op == "mul":
        result = left * right
    elif op == "div":
        if right == 0:
            _fail("division by zero.")
        result = left / right
    elif op == "mod":
        if (
            right <= 0
            or (
                isinstance(right, Decimal)
                and right != right.to_integral_value()
            )
            or (
                isinstance(right, float)
                and not right.is_integer()
            )
        ):
            _fail("modulo divisor must be a positive integer.")
        result = left % right
    elif op == "min":
        result = min(left, right)
    elif op == "max":
        result = max(left, right)
    elif op == "eq":
        return left == right
    elif op == "ne":
        return left != right
    elif op == "lt":
        return left < right
    elif op == "lte":
        return left <= right
    elif op == "gt":
        return left > right
    elif op == "gte":
        return left >= right
    else:
        _fail("operator reached an impossible execution path.")
    return _checked_number(
        result,
        allow_large_decimal_intermediate=decimal_mode,
    )


def _decimal_literal_precision(node: Any) -> int:
    if isinstance(node, dict):
        if node.get("op") == "const" and isinstance(node.get("value"), str):
            return len(node["value"])
        return max((_decimal_literal_precision(value) for value in node.values()), default=0)
    if isinstance(node, list):
        return max((_decimal_literal_precision(value) for value in node), default=0)
    return 0


def _rank_checked_history(
    checked_history: list[dict[str, Any]],
    *,
    number_pool_size: int,
    spec: dict[str, Any],
    direction: str = "forward",
) -> list[dict[str, Any]]:
    precision = _decimal_literal_precision(spec["score_expression"])
    decimal_mode = precision > 0

    def calculate() -> list[dict[str, Any]]:
        ranking = []
        for candidate in range(1, number_pool_size + 1):
            score = _evaluate_node(
                spec["score_expression"],
                {"candidate": candidate},
                checked_history,
                direction=direction,
                decimal_mode=decimal_mode,
            )
            # Large Decimal intermediates are permitted only in the explicitly
            # opted-in symbolic lane. Final scores retain the original bound.
            final_score = _checked_number(score)
            ranking.append({"number": candidate, "score": final_score})
        ranking.sort(key=lambda item: (-item["score"], item["number"]))
        return ranking

    if not decimal_mode:
        return calculate()
    with localcontext() as context:
        context.prec = max(50, precision + 50)
        return calculate()


def rank_candidates(
    history: list[dict[str, Any]],
    *,
    cutoff_date: str,
    number_pool_size: int,
    execution_spec: dict[str, Any],
    allow_arbitrary_precision: bool = False,
    history_context_limit: int | None = MAX_HISTORY_DRAWS,
) -> list[dict[str, Any]]:
    """Rank a regime's candidate numbers using a frozen or complete prior prefix."""
    if type(number_pool_size) is not int or number_pool_size not in ALLOWED_POOL_SIZES:
        _fail("only the 6-of-60 number pool is supported.")
    cutoff = _canonical_date(cutoff_date, "cutoff_date")
    if cutoff < RESEARCH_SCOPE_START:
        _fail("scoring cutoff is before the active research scope.")
    if history_context_limit is not None and (
        type(history_context_limit) is not int
        or history_context_limit < 2
    ):
        _fail("history context limit is outside the supported range.")
    checked_history = _validate_rows(
        history,
        pool_size=number_pool_size,
        field="history",
        maximum=history_context_limit if history_context_limit is not None else (
            max(1, len(history)) if isinstance(history, list) else 1
        ),
    )
    if date.fromisoformat(checked_history[-1]["date"]) >= cutoff:
        _fail("history contains a draw on or after the scoring cutoff.")
    spec = validate_execution_spec(
        execution_spec,
        allow_arbitrary_precision=allow_arbitrary_precision,
    )
    return _rank_checked_history(
        checked_history,
        number_pool_size=number_pool_size,
        spec=spec,
    )


def rank_candidates_retrospective(
    later_history: list[dict[str, Any]],
    *,
    target_date: str,
    number_pool_size: int,
    execution_spec: dict[str, Any],
    min_train_draws: int = DEFAULT_MIN_TRAIN_DRAWS,
    allow_arbitrary_precision: bool = False,
) -> list[dict[str, Any]]:
    """Rank candidates for an older target using only strictly later historical rows.

    This helper is only for retrospective reverse-time diagnostics. Its output is
    not predictive evidence. The target row itself must not be included.
    """
    if type(number_pool_size) is not int or number_pool_size not in ALLOWED_POOL_SIZES:
        _fail("only the 6-of-60 number pool is supported.")
    if type(min_train_draws) is not int or not 2 <= min_train_draws <= MAX_HISTORY_DRAWS:
        _fail("minimum later-history draws are outside the supported range.")
    cutoff = _canonical_date(target_date, "target_date")
    if cutoff < RESEARCH_SCOPE_START:
        _fail("retrospective cutoff is before the active research scope.")
    checked_history = _validate_rows(
        later_history,
        pool_size=number_pool_size,
        field="later_history",
        maximum=MAX_HISTORY_DRAWS,
    )
    if len(checked_history) < min_train_draws:
        _fail("later historical reference is too short for reverse-time scoring.")
    if any(date.fromisoformat(row["date"]) <= cutoff for row in checked_history):
        _fail("later_history contains the target or an earlier draw.")
    spec = validate_execution_spec(
        execution_spec,
        allow_arbitrary_precision=allow_arbitrary_precision,
    )
    return _rank_checked_history(
        checked_history,
        number_pool_size=number_pool_size,
        spec=spec,
        direction="reverse",
    )


def evaluate_holdout(
    discovery_history: list[dict[str, Any]],
    validation_draws: list[dict[str, Any]],
    *,
    cutoff_date: str,
    number_pool_size: int,
    execution_spec: dict[str, Any],
    min_train_draws: int = DEFAULT_MIN_TRAIN_DRAWS,
    allow_arbitrary_precision: bool = False,
    history_context_limit: int | None = MAX_HISTORY_DRAWS,
) -> dict[str, Any]:
    """Evaluate a fixed specification on a separate chronological holdout.

    Validation rows are never passed to the model or score expression as a
    current target. Previously scored validation rows may enter later history,
    because they are then chronologically observed.
    """
    if type(number_pool_size) is not int or number_pool_size not in ALLOWED_POOL_SIZES:
        _fail("only the 6-of-60 number pool is supported.")
    if type(min_train_draws) is not int or not 2 <= min_train_draws <= MAX_HISTORY_DRAWS:
        _fail("minimum training draws are outside the supported range.")
    cutoff = _canonical_date(cutoff_date, "cutoff_date")
    if cutoff < RESEARCH_SCOPE_START:
        _fail("validation cutoff is before the active research scope.")
    discovery = _validate_rows(
        discovery_history,
        pool_size=number_pool_size,
        field="discovery_history",
        maximum=max(1, len(discovery_history)) if isinstance(discovery_history, list) else 1,
    )
    validation = _validate_rows(
        validation_draws,
        pool_size=number_pool_size,
        field="validation_draws",
        maximum=max(1, len(validation_draws)) if isinstance(validation_draws, list) else 1,
    )
    if date.fromisoformat(discovery[-1]["date"]) >= date.fromisoformat(validation[0]["date"]):
        _fail("discovery history must end before the validation window begins.")
    if date.fromisoformat(validation[-1]["date"]) >= cutoff:
        _fail("validation window contains the isolated target or a later date.")
    if len(discovery) < min_train_draws:
        _fail("discovery history is too short for the required initial training window.")

    spec = validate_execution_spec(
        execution_spec,
        allow_arbitrary_precision=allow_arbitrary_precision,
    )
    if history_context_limit is not None and (
        type(history_context_limit) is not int
        or history_context_limit < min_train_draws
    ):
        _fail("history context limit is outside the supported range.")
    scores: list[int] = []
    for index, target in enumerate(validation):
        full_training = discovery + validation[:index]
        training = (
            full_training
            if history_context_limit is None
            else full_training[-history_context_limit:]
        )
        if len(training) < min_train_draws:
            _fail("a validation fold does not have enough earlier training draws.")
        ranked = rank_candidates(
            training,
            cutoff_date=target["date"],
            number_pool_size=number_pool_size,
            execution_spec=spec,
            allow_arbitrary_precision=allow_arbitrary_precision,
            history_context_limit=history_context_limit,
        )
        selected = {item["number"] for item in ranked[:6]}
        scores.append(len(selected.intersection(target["numbers"])))

    mean_hits = statistics.fmean(scores)
    standard_error = (
        statistics.stdev(scores) / math.sqrt(len(scores))
        if len(scores) > 1 else None
    )
    return {
        "engine_version": VERSION,
        "status": "EVALUATED",
        "protocol": "forward chronological holdout walk-forward; fixed specification; no shuffling",
        "spec_sha256": hashlib.sha256(
            json.dumps(spec, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest(),
        "number_pool_size": number_pool_size,
        "validation_draw_count": len(validation),
        "validation_start_date": validation[0]["date"],
        "validation_end_date": validation[-1]["date"],
        "minimum_training_draws": min_train_draws,
        "maximum_history_window_draws": history_context_limit,
        "mean_hits_out_of_6": round(mean_hits, 6),
        "standard_error_of_mean_hits": (
            round(standard_error, 6) if standard_error is not None else None
        ),
        "hit_distribution": {
            "0_hits": sum(score == 0 for score in scores),
            "1_hit": sum(score == 1 for score in scores),
            "2_hits": sum(score == 2 for score in scores),
            "3_or_more_hits": sum(score >= 3 for score in scores),
        },
        "uniform_random_expected_hits_out_of_6": round(36 / number_pool_size, 6),
        "current_isolated_target_included": False,
        "current_target_numbers_exposed": False,
        "per_draw_target_numbers_reported": False,
        "candidate_rankings_reported": False,
        "automatic_candidate_selection": False,
        "method_registry_modified": False,
        "interpretation": (
            "This is one fixed-specification holdout evaluation. It is not proof of a predictive mechanism. "
            "Do not tune or select candidates on this same validation window; require a fresh, non-overlapping "
            "holdout for any later confirmatory evaluation."
        ),
    }


def evaluate_time_ordered_cv(
    discovery_history: list[dict[str, Any]],
    validation_draws: list[dict[str, Any]],
    *,
    cutoff_date: str,
    number_pool_size: int,
    execution_spec: dict[str, Any],
    folds: int = 5,
    min_train_draws: int = DEFAULT_MIN_TRAIN_DRAWS,
    allow_arbitrary_precision: bool = False,
    history_context_limit: int | None = MAX_HISTORY_DRAWS,
) -> dict[str, Any]:
    """Evaluate one fixed specification over contiguous chronological folds."""
    if type(folds) is not int or folds < 2:
        _fail("cross-validation requires at least two folds.")
    validation = _validate_rows(
        validation_draws,
        pool_size=number_pool_size,
        field="validation_draws",
        maximum=max(1, len(validation_draws)) if isinstance(validation_draws, list) else 1,
    )
    if folds > len(validation):
        _fail("cross-validation fold count exceeds the validation draw count.")

    base_size, extra = divmod(len(validation), folds)
    fold_reports = []
    start = 0
    for fold_index in range(folds):
        block_size = base_size + (1 if fold_index < extra else 0)
        end = start + block_size
        # Earlier validation rows are chronologically observable by later folds.
        fold_discovery = discovery_history + validation[:start]
        fold_validation = validation[start:end]
        report = evaluate_holdout(
            fold_discovery,
            fold_validation,
            cutoff_date=cutoff_date,
            number_pool_size=number_pool_size,
            execution_spec=execution_spec,
            min_train_draws=min_train_draws,
            allow_arbitrary_precision=allow_arbitrary_precision,
            history_context_limit=history_context_limit,
        )
        fold_reports.append({
            "fold": fold_index + 1,
            "validation_start_date": fold_validation[0]["date"],
            "validation_end_date": fold_validation[-1]["date"],
            "validation_draw_count": report["validation_draw_count"],
            "mean_hits_out_of_6": report["mean_hits_out_of_6"],
            "standard_error_of_mean_hits": report["standard_error_of_mean_hits"],
        })
        start = end

    total_draws = sum(item["validation_draw_count"] for item in fold_reports)
    weighted_hits = sum(
        item["mean_hits_out_of_6"] * item["validation_draw_count"]
        for item in fold_reports
    )
    return {
        "engine_version": VERSION,
        "status": "EVALUATED",
        "protocol": "blocked chronological cross-validation; no shuffling; fixed specification",
        "folds": folds,
        "validation_draw_count": total_draws,
        "number_pool_size": number_pool_size,
        "mean_hits_out_of_6": round(weighted_hits / total_draws, 6),
        "uniform_random_expected_hits_out_of_6": round(36 / number_pool_size, 6),
        "fold_reports": fold_reports,
        "current_isolated_target_included": False,
        "current_target_numbers_exposed": False,
        "automatic_candidate_selection": False,
        "method_registry_modified": False,
        "interpretation": (
            "Chronological fold results describe one fixed specification only. "
            "They do not prove a predictive mechanism or authorize tuning on this same interval."
        ),
    }


def evaluate_reverse_retrospective_stress(
    pre_target_history: list[dict[str, Any]],
    *,
    cutoff_date: str,
    number_pool_size: int,
    execution_spec: dict[str, Any],
    test_draw_count: int | None = None,
    min_train_draws: int = DEFAULT_MIN_TRAIN_DRAWS,
    skip_recent_test_draws: int = 0,
) -> dict[str, Any]:
    """Run one reverse-time batch; skip_recent_test_draws enables contiguous batching."""
    if type(number_pool_size) is not int or number_pool_size not in ALLOWED_POOL_SIZES:
        _fail("only the 6-of-60 number pool is supported.")
    if test_draw_count is not None and (type(test_draw_count) is not int or test_draw_count < 1):
        _fail("reverse stress test draw count must be positive when supplied.")
    if type(skip_recent_test_draws) is not int or skip_recent_test_draws < 0:
        _fail("reverse stress test offset is outside the configured range.")
    if type(min_train_draws) is not int or not 2 <= min_train_draws <= MAX_HISTORY_DRAWS:
        _fail("minimum training draws are outside the supported range.")
    cutoff = _canonical_date(cutoff_date, "cutoff_date")
    if cutoff < RESEARCH_SCOPE_START:
        _fail("reverse-stress cutoff is before the active research scope.")
    checked = _validate_rows(
        pre_target_history,
        pool_size=number_pool_size,
        field="pre_target_history",
        maximum=max(1, len(pre_target_history)) if isinstance(pre_target_history, list) else 1,
    )
    if date.fromisoformat(checked[-1]["date"]) >= cutoff:
        _fail("pre-target history contains the isolated target or a later date.")
    if test_draw_count is None:
        test_draw_count = len(checked) - min_train_draws - skip_recent_test_draws
    if test_draw_count < 1:
        _fail("reverse stress test has no eligible historical targets.")
    if len(checked) < min_train_draws + test_draw_count + skip_recent_test_draws:
        _fail("not enough later historical rows for the requested reverse stress test batch.")
    spec = validate_execution_spec(execution_spec)

    scores: list[int] = []
    per_draw: list[dict[str, Any]] = []
    reverse_start = len(checked) - min_train_draws - 1 - skip_recent_test_draws
    reverse_stop = reverse_start - test_draw_count
    reverse_indices = range(reverse_start, reverse_stop, -1)
    for index in reverse_indices:
        target = checked[index]
        later_history = checked[index + 1:index + 1 + MAX_HISTORY_DRAWS]
        if len(later_history) < min_train_draws:
            _fail("reverse stress test has too few later historical training draws.")
        ranked = _rank_checked_history(
            later_history,
            number_pool_size=number_pool_size,
            spec=spec,
            direction="reverse",
        )
        selected = {item["number"] for item in ranked[:6]}
        matched_positions = [
            position
            for position, item in enumerate(ranked[:6], start=1)
            if item["number"] in set(target["numbers"])
        ]
        hit_count = len(matched_positions)
        scores.append(hit_count)
        per_draw.append({
            "test_date": target["date"],
            "direction": "reverse_retrospective",
            "later_training_draw_count": len(later_history),
            "hit_column_positions_1_to_6": matched_positions,
            "hit_count": hit_count,
            "target_numbers_reported": False,
            "predicted_number_values_reported": False,
        })

    mean_hits = statistics.fmean(scores)
    standard_error = (
        statistics.stdev(scores) / math.sqrt(len(scores))
        if len(scores) > 1 else None
    )
    return {
        "engine_version": VERSION,
        "status": "EVALUATED_RETROSPECTIVE_ONLY",
        "protocol": "reverse-time retrospective stress test; later draws are used",
        "predictive_evidence": False,
        "number_pool_size": number_pool_size,
        "evaluated_draw_count": len(scores),
        "evaluation_order": "newest_to_oldest",
        "first_test_date": checked[reverse_start]["date"],
        "last_test_date": checked[reverse_stop + 1]["date"],
        "skip_recent_test_draws": skip_recent_test_draws,
        "hit_distribution": {
            str(hits): sum(score == hits for score in scores)
            for hits in range(7)
        },
        "per_draw": per_draw,
        "per_draw_detail_present": True,
        "target_number_sets_reported": False,
        "predicted_number_values_reported": False,
        "minimum_later_training_draws": min_train_draws,
        "maximum_later_history_window_draws": MAX_HISTORY_DRAWS,
        "mean_hits_out_of_6": round(mean_hits, 6),
        "standard_error_of_mean_hits": (
            round(standard_error, 6) if standard_error is not None else None
        ),
        "uniform_random_expected_hits_out_of_6": round(36 / number_pool_size, 6),
        "current_isolated_target_included": False,
        "current_target_numbers_exposed": False,
        "per_draw_target_numbers_reported": False,
        "candidate_rankings_reported": False,
        "automatic_candidate_selection": False,
        "method_registry_modified": False,
        "interpretation": (
            "Later historical draws are intentionally used. This is retrospective stress testing only, "
            "not forward predictive evidence and not a basis for claiming a future advantage."
        ),
    }


def run_synthetic_contract_tests(
    execution_spec: dict[str, Any],
    *,
    allow_arbitrary_precision: bool = False,
) -> dict[str, Any]:
    """Execute a spec twice on deterministic synthetic 6-of-60 fixtures."""
    spec = validate_execution_spec(
        execution_spec,
        allow_arbitrary_precision=allow_arbitrary_precision,
    )
    cases = ((60, RESEARCH_SCOPE_START),)
    checked_cases = 0
    total_ranked_values = 0
    for pool_size, start_day in cases:
        rows = []
        for index in range(4):
            draw_day = (start_day + timedelta(days=index)).isoformat()
            base = (index * 7) % pool_size + 1
            numbers = sorted({
                ((base + offset * 11 - 1) % pool_size) + 1
                for offset in range(6)
            })
            if len(numbers) != 6:
                _fail("synthetic fixture construction failed.")
            rows.append({"date": draw_day, "numbers": numbers})
        before = json.dumps(rows, sort_keys=True)
        cutoff = (start_day + timedelta(days=4)).isoformat()
        first = rank_candidates(
            rows,
            cutoff_date=cutoff,
            number_pool_size=pool_size,
            execution_spec=spec,
            allow_arbitrary_precision=allow_arbitrary_precision,
        )
        second = rank_candidates(
            rows,
            cutoff_date=cutoff,
            number_pool_size=pool_size,
            execution_spec=spec,
            allow_arbitrary_precision=allow_arbitrary_precision,
        )
        if first != second:
            _fail("synthetic execution was not deterministic.")
        if len(first) != pool_size:
            _fail("synthetic execution returned an incomplete number pool.")
        if len({item["number"] for item in first}) != pool_size:
            _fail("synthetic execution returned duplicate candidate numbers.")
        if any(
            item["number"] < 1
            or item["number"] > pool_size
            or not math.isfinite(item["score"])
            for item in first
        ):
            _fail("synthetic execution returned an invalid candidate or score.")
        if json.dumps(rows, sort_keys=True) != before:
            _fail("synthetic execution mutated its input history.")
        checked_cases += 1
        total_ranked_values += len(first)

    return {
        "status": "PASS",
        "synthetic_cases": checked_cases,
        "ranked_values_checked": total_ranked_values,
        "number_pools_checked": [60],
        "research_scope_start_date": RESEARCH_SCOPE_START.isoformat(),
        "deterministic": True,
        "input_mutated": False,
        "real_archive_used": False,
        "target_values_used": False,
    }
