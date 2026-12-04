"""What the model calls cost."""

# USD per million (input, output) tokens.
PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

FIRST_PASS_MODEL = "claude-sonnet-5-5"
ESCALATION_MODEL = "claude-opus-5-5"

# Message Batches charge half; used for jobs of more than BATCH_AT pages.
BATCH_DISCOUNT = 0.5
BATCH_AT = 20

# Fitted to a real batch of 69 pages, which averaged $0.0084 a page and none of
# which needed a second pass.
_ESTIMATED_INPUT_TOKENS = 5000
_ESTIMATED_OUTPUT_TOKENS = 800
_ESTIMATED_ESCALATION_RATE = 0.05


def usage_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    input_price, output_price = PRICES[model]
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000


def escalation_cost() -> float:
    """The expected cost of a second pass over one page."""
    return usage_cost(ESCALATION_MODEL, _ESTIMATED_INPUT_TOKENS, _ESTIMATED_OUTPUT_TOKENS)


def estimate_cost(page_count: int) -> float:
    first = usage_cost(FIRST_PASS_MODEL, _ESTIMATED_INPUT_TOKENS, _ESTIMATED_OUTPUT_TOKENS)
    again = usage_cost(ESCALATION_MODEL, _ESTIMATED_INPUT_TOKENS, _ESTIMATED_OUTPUT_TOKENS)
    return page_count * (first + _ESTIMATED_ESCALATION_RATE * again)


def estimate(page_count: int) -> tuple[float, bool]:
    """The expected cost, and whether so many pages go as a batch."""
    batch = page_count > BATCH_AT
    return estimate_cost(page_count) * (BATCH_DISCOUNT if batch else 1.0), batch
