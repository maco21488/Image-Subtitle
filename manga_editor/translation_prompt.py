"""What goes into every translation request besides the text: tone preset, the user's own prompt and a reference file."""

CUSTOM_PROMPT_KEY = "translate_custom_prompt"
CONTEXT_FILE_KEY = "translate_context_file"
MAX_CONTEXT_CHARS = 12000  # keeps the reference from eating the model's context window


def read_context_file(path):
    """(text, truncated) of a text file with story context and character names; ("", False) when unreadable."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(200_000)
    except OSError:
        return "", False
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeError:
            text = raw.decode("cp1252", errors="replace")
    text = text.strip()
    return text[:MAX_CONTEXT_CHARS], len(text) > MAX_CONTEXT_CHARS


def compose_prompt(preset_text, custom_text, context_text):
    parts = [str(preset_text or "").strip(), str(custom_text or "").strip()]
    context = str(context_text or "").strip()
    if context:
        parts.append(
            "Reference notes (story context, character names and terms). "
            "Follow them strictly so every translation stays consistent:\n" + context
        )
    return "\n\n".join(part for part in parts if part)
