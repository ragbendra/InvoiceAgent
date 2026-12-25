"""Measure field-level extraction accuracy against labelled PDFs (calls Gemini).

Usage: python -m eval.evaluate [--labels eval/labels.json] [--pdf-dir fixtures]
"""

import argparse
import asyncio
import json
from pathlib import Path
from time import perf_counter

from app.confidence import CONFIDENCE_THRESHOLD, score_confidence
from app.config import settings
from app.llm_client import extract_invoice
from app.pdf_extractor import extract_pdf

FIELDS = ("vendor_name", "invoice_number", "invoice_date", "currency", "total_amount")


def _norm(value):
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    return value


async def evaluate(labels_path: Path, pdf_dir: Path) -> None:
    labels = json.loads(labels_path.read_text(encoding="utf-8"))
    correct = dict.fromkeys((*FIELDS, "line_items"), 0)
    done = auto_approved = wrong_auto_approved = 0
    seconds = []

    for name, expected in labels.items():
        started = perf_counter()
        try:
            pdf = extract_pdf((pdf_dir / name).read_bytes())
            result = await extract_invoice(pdf.raw_text, pdf.tables)
        except Exception as exc:  # a failed document counts as all fields wrong
            print(f"{name}: FAILED ({exc})")
            continue
        seconds.append(perf_counter() - started)
        done += 1

        hits = {f: _norm(getattr(result, f)) == _norm(expected.get(f)) for f in FIELDS}
        got = [[_norm(i.description), _norm(i.quantity), _norm(i.line_total)]
               for i in result.line_items]
        hits["line_items"] = got == [[_norm(v) for v in row] for row in expected["line_items"]]

        for field, hit in hits.items():
            correct[field] += hit
        if score_confidence(result) >= CONFIDENCE_THRESHOLD:
            auto_approved += 1
            wrong_auto_approved += not all(hits.values())
        print(f"{name}: wrong = {[f for f, hit in hits.items() if not hit] or 'none'}")

    total = len(labels)
    print(f"\nModel: {settings.gemini_model}   Documents: {total}   Extracted: {done}")
    for field, count in correct.items():
        print(f"{field:16} {count}/{total}")
    print(f"field accuracy   {sum(correct.values()) / (total * len(correct)):.1%}")
    print(f"auto-approved    {auto_approved}/{total}, of which wrong: {wrong_auto_approved}")
    if seconds:
        print(f"mean latency     {sum(seconds) / len(seconds):.2f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels", type=Path, default=Path("eval/labels.json"))
    parser.add_argument("--pdf-dir", type=Path, default=Path("fixtures"))
    args = parser.parse_args()
    asyncio.run(evaluate(args.labels, args.pdf_dir))
