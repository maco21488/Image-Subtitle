"""Prompt construction and response parsing for AI proofreading."""

import json


def _decode_ai_json(text, start, label):
    """Decode the JSON the model returned; models often leave raw newlines inside strings."""
    try:
        return json.JSONDecoder(strict=False).raw_decode(text[start:])[0]
    except json.JSONDecodeError as exc:
        at = start + exc.pos
        snippet = text[max(0, at - 40):at + 40].replace("\n", "\\n")
        raise ValueError(f"AI {label} trả về JSON không hợp lệ ({exc.msg}) gần: ...{snippet}...") from exc


def build_proofreading_prompt(records, source_language, target_language):
    """Build a bounded structured prompt for cross-checking manga text slots."""
    payload = [
        {
            "id": record["id"],
            "original_ocr": record.get("original", ""),
            "translation_1": record.get("translation_1", ""),
            "translation_2": record.get("translation_2", ""),
        }
        for record in records
    ]
    return (
        "You are a careful manga OCR proofreader and translator. Cross-check each item using all available fields. "
        "The original_ocr is the source OCR text in " + source_language + ". "
        "translation_1 and translation_2 are optional candidate translations in " + target_language + ". "
        "An empty translation field means that candidate does not exist: ignore it. "
        "If exactly one translation is available, compare it directly with original_ocr and proofread that translation. "
        "If both are available, compare both candidates. Produce the best natural translation using only the available evidence. "
        "Correct obvious OCR mistakes in corrected_original, but do not invent words: if uncertain, preserve original_ocr. "
        "Use translations to infer ambiguous source characters and context. Preserve names, tone, punctuation, and meaning. "
        "Return exactly one result for each input id. Respond only with JSON in this schema: "
        '{"items":[{"id":0,"corrected_original":"...","best_translation":"...","note":"short reason or uncertainty"}]}\n'
        "Input:\n" + json.dumps(payload, ensure_ascii=False)
    )


def parse_proofreading_response(response_text, expected_ids):
    """Parse JSON output, accepting plain JSON or one fenced JSON block."""
    text = str(response_text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    start = text.find("{")
    if start < 0:
        start = text.find("[")
    if start < 0:
        raise ValueError("AI proofreading response did not contain JSON")
    parsed = _decode_ai_json(text, start, "proofreading")
    items = parsed.get("items", []) if isinstance(parsed, dict) else parsed
    if not isinstance(items, list):
        raise ValueError("AI proofreading JSON must contain an items array")

    expected = {str(identifier) for identifier in expected_ids}
    results = {}
    for item in items:
        if not isinstance(item, dict) or "id" not in item:
            continue
        identifier = str(item["id"])
        if identifier not in expected:
            continue
        results[identifier] = {
            "corrected_original": str(item.get("corrected_original", "")),
            "best_translation": str(item.get("best_translation", "")),
            "note": str(item.get("note", "")),
        }
    missing = expected - results.keys()
    if missing:
        raise ValueError(f"AI omitted proofreading results for IDs: {sorted(missing)}")
    return {int(identifier) if identifier.isdigit() else identifier: value for identifier, value in results.items()}


def build_translation_spellcheck_prompt(records, target_language):
    """Build a structured prompt that corrects writing without retranslating it."""
    payload = [
        {"id": record["id"], "translation": record.get("before", "")}
        for record in records
    ]
    return (
        "You are a strict copy editor for manga translations written in " + target_language + ". "
        "Correct only spelling, typographical, punctuation, and obvious grammar errors. "
        "Do not translate again, paraphrase, change meaning, alter character voice, replace names, or censor wording. "
        "If the text has no clear error, return it unchanged. "
        "For each item provide confidence as a number from 0 to 1 indicating confidence that the correction is necessary and correct. "
        "Return exactly one result for every input id and only JSON in this schema: "
        '{"items":[{"id":0,"corrected":"...","confidence":0.95,"note":"short reason"}]}\n'
        "Input:\n" + json.dumps(payload, ensure_ascii=False)
    )


def parse_translation_spellcheck_response(response_text, expected_ids):
    """Parse ID-aligned spell-check results and normalize confidence to 0..1."""
    text = str(response_text or "").strip()
    starts = [index for index in (text.find("{"), text.find("[")) if index >= 0]
    if not starts:
        raise ValueError("AI spell-check response did not contain JSON")
    parsed = _decode_ai_json(text, min(starts), "spell-check")
    items = parsed.get("items", []) if isinstance(parsed, dict) else parsed
    if not isinstance(items, list):
        raise ValueError("AI spell-check JSON must contain an items array")

    expected = {str(identifier) for identifier in expected_ids}
    results = {}
    for item in items:
        if not isinstance(item, dict) or "id" not in item:
            continue
        identifier = str(item["id"])
        if identifier not in expected:
            continue
        try:
            confidence = float(item.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        if 1.0 < confidence <= 100.0:
            confidence /= 100.0
        confidence = max(0.0, min(1.0, confidence))
        results[identifier] = {
            "corrected": str(item.get("corrected", "")),
            "confidence": confidence,
            "note": str(item.get("note", "")),
        }

    missing = expected - results.keys()
    if missing:
        raise ValueError(f"AI omitted spell-check results for IDs: {sorted(missing)}")
    return {
        int(identifier) if identifier.isdigit() else identifier: value
        for identifier, value in results.items()
    }
