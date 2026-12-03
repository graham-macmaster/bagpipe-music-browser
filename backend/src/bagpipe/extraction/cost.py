"""What the model calls cost."""

# USD per million (input, output) tokens.
PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

FIRST_PASS_MODEL = "claude-sonnet-5-5"
ESCALATION_MODEL = "claude-opus-5-5"

_ESTIMATED_INPUT_TOKENS = 7000
_ESTIMATED_OUTPUT_TOKENS = 3000
_ESTIMATED_ESCALATION_RATE = 0.2


def usage_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    input_price, output_price = PRICES[model]
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000


def estimate_cost(page_count: int) -> float:
    first = usage_cost(FIRST_PASS_MODEL, _ESTIMATED_INPUT_TOKENS, _ESTIMATED_OUTPUT_TOKENS)
    again = usage_cost(ESCALATION_MODEL, _ESTIMATED_INPUT_TOKENS, _ESTIMATED_OUTPUT_TOKENS)
    return page_count * (first + _ESTIMATED_ESCALATION_RATE * again)
