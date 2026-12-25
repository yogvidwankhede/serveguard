"""Validate a completion request and bound how much work it can ask for.

Capping `max_tokens` alone is not enough: `max_completion_tokens` overrides it on chat
requests, and `n`, `best_of` and list-valued `prompt` each multiply the work.
"""


class BadRequest(ValueError):
    pass


def _positive_int(body, name, default=None):
    value = body.get(name)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise BadRequest(f"{name} must be a positive integer")
    return value


def enforce(body, chat, max_tokens_cap, max_choices):
    """Cap output tokens in place. Returns the worst-case output tokens the request can use."""
    if not isinstance(body, dict):
        raise BadRequest("body must be a JSON object")
    requested = _positive_int(body, "max_tokens")
    completion = _positive_int(body, "max_completion_tokens") if chat else None
    limit = min(completion or requested or max_tokens_cap, max_tokens_cap)
    if completion is not None:
        body["max_completion_tokens"] = limit
        body.pop("max_tokens", None)
    else:
        body["max_tokens"] = limit
        body.pop("max_completion_tokens", None)

    prompts = 1
    prompt = body.get("prompt")
    # A list of strings or of token lists is a batch; a list of ints is one tokenised prompt.
    if not chat and isinstance(prompt, list) and prompt and not isinstance(prompt[0], int):
        prompts = len(prompt)
    choices = max(_positive_int(body, "n", 1), _positive_int(body, "best_of", 1)) * prompts
    if choices > max_choices:
        raise BadRequest(f"n, best_of and batched prompts may ask for at most {max_choices} choices")
    return limit * choices
