"""Isolated Gemini structured-extraction client."""

import json
from typing import Any

from google import genai
from google.genai import types
from pydantic import ValidationError

from app.config import settings
from app.schemas import InvoiceExtraction


class LLMExtractionError(RuntimeError):
    """Raised when Gemini cannot produce a valid invoice extraction."""


def _build_prompt(
    raw_text: str,
    tables: list[list[list[str | None]]] | None,
    validation_feedback: str | None = None,
) -> str:
    """Build the extraction prompt and optional validation feedback."""

    table_context = json.dumps(tables or [], ensure_ascii=False)
    feedback = ""
    if validation_feedback:
        feedback = (
            "\nA previous response failed local schema validation. Correct the response "
            "using this exact validation feedback:\n"
            f"{validation_feedback}\n"
        )

    return f"""Extract invoice or receipt data from the document content below.

Rules:
- Return only data supported by the document; use null when an optional field is absent.
- Do not invent an invoice number, date, currency, amount, or line item.
- Keep numeric amounts as numbers without currency symbols.
- Preserve the vendor name and line-item descriptions as printed.
- The final total must be the stated document total, not a recalculated guess.
{feedback}

Embedded document text:
{raw_text}

Detected table data as JSON:
{table_context}
"""


async def _generate_response(prompt: str) -> Any:
    """Call Gemini with the Pydantic response schema."""

    client = (
        genai.Client(api_key=settings.gemini_api_key)
        if settings.gemini_api_key
        else genai.Client()
    )
    return await client.aio.models.generate_content(
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=InvoiceExtraction,
            temperature=0,
        ),
    )


def _response_payload(response: Any) -> Any:
    """Read parsed SDK output or decode the raw JSON fallback."""

    parsed = getattr(response, "parsed", None)
    if parsed is not None:
        return parsed

    response_text = getattr(response, "text", None)
    if not response_text:
        raise ValueError("Gemini returned no structured response")
    return json.loads(response_text)


async def extract_invoice(
    raw_text: str,
    tables: list[list[list[str | None]]] | None = None,
) -> InvoiceExtraction:
    """Extract and validate an invoice, retrying one invalid response.

    Provider/API failures are raised immediately. Output-shape failures receive one
    targeted retry containing the exact Pydantic or JSON validation feedback.
    """

    if not raw_text.strip() and not tables:
        raise LLMExtractionError("cannot extract an invoice from empty document content")

    validation_feedback: str | None = None
    for attempt in range(2):
        prompt = _build_prompt(raw_text, tables, validation_feedback)
        response = await _generate_response(prompt)

        try:
            extraction = InvoiceExtraction.model_validate(_response_payload(response))
            return extraction
        except (ValidationError, ValueError, TypeError, json.JSONDecodeError) as exc:
            validation_feedback = str(exc)
            if attempt == 1:
                raise LLMExtractionError(
                    "Gemini returned invalid invoice data after two attempts: "
                    f"{validation_feedback}"
                ) from exc

    raise LLMExtractionError("Gemini extraction failed unexpectedly")
