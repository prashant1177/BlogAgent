import re
from typing import Annotated, Callable, TypeVar
from unicodedata import normalize

from pydantic import AfterValidator, BaseModel, ValidationError


def nonempty(value):
    if isinstance(value, str):
        value = value.strip()
    if not value:
        raise ValueError("Must not be empty")
    return value


Text = Annotated[str, AfterValidator(nonempty)]
Points = Annotated[list[Text], AfterValidator(nonempty)]
Model = TypeVar("Model", bound=BaseModel)
MAX_ATTEMPTS = 3


def generate_validated(stage: str, request: Callable[[str], object], prompt: str,
                       schema: type[Model], check: Callable[[Model], None]) -> Model:
    feedback = ""
    for attempt in range(MAX_ATTEMPTS):
        try:
            response = request(prompt + feedback)
            raw = response.text
        except Exception as error:
            # Transport retries belong to the SDK.
            raise RuntimeError(f"{stage} request failed") from error
        try:
            if not raw or not raw.strip():
                raise ValueError("Return a complete JSON object.")
            result = schema.model_validate_json(raw)
            check(result)
            return result
        except ValidationError as error:
            problems = error.errors(include_input=False, include_url=False)
            reason = "; ".join(
                f"{'.'.join(map(str, item['loc'])) or 'JSON'}: {item['msg']}"
                for item in problems[:5]
            )
        except ValueError as error:
            reason = str(error)
        feedback = f"\nRegenerate the entire response. Correct these problems: {reason}"
    raise RuntimeError(f"{stage} failed validation after {MAX_ATTEMPTS} attempts: {reason}")


def words(value: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[\w+#]+", normalize("NFKC", value).casefold()))


def reject_duplicates(candidates, history):
    for candidate in candidates:
        tokens = words(candidate)
        if not tokens:
            raise ValueError("Provide a meaningful topic and title.")
        terms = set(tokens)
        for record in history:
            old = words(record.get("title") or "")
            other = set(old)
            if tokens == old or (
                min(len(terms), len(other)) >= 3
                and len(terms & other) / len(terms | other) >= 0.85
            ):
                raise ValueError(f"Already covered: {candidate[:150]}. Choose a distinct topic.")
