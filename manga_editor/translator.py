"""
AI Translator for manga translation.
Supports Google Gemini (with model fallback) and OpenAI-compatible APIs.
Batch translation with context memory for consistency.
"""
import json
import math
import os
import re
import threading
import time
import urllib.request
from typing import Callable, List, Dict, Optional
from .context_memory import ContextMemory
from .review_pacing import is_rate_limit_error

MAX_RETRIES = int(os.environ.get("MANGA_TRANSLATOR_MAX_RETRIES", "1"))
RETRY_DELAY_BASE = 0.5
DEFAULT_MAX_PROMPT_TOKENS = int(os.environ.get("MANGA_TRANSLATOR_MAX_PROMPT_TOKENS", "6000"))
DEFAULT_MIN_REQUEST_INTERVAL_SECONDS = float(
    os.environ.get("MANGA_TRANSLATOR_MIN_REQUEST_INTERVAL_SECONDS", "6")
)
_REQUEST_INTERVAL_OVERRIDE = os.environ.get("MANGA_TRANSLATOR_MIN_REQUEST_INTERVAL_SECONDS")
# Conservative gaps from free-tier RPM (pro ~5, 2.5-flash ~10, lite/others ~15); first match wins.
MODEL_REQUEST_INTERVALS = (
    ("pro", 13.0),
    ("flash-lite", 6.0),
    ("2.5-flash", 7.0),
)


def request_interval_for_model(model_name: str) -> float:
    """Minimum seconds between request starts; env var overrides the per-model default."""
    if _REQUEST_INTERVAL_OVERRIDE is not None:
        return DEFAULT_MIN_REQUEST_INTERVAL_SECONDS
    lowered = (model_name or "").lower()
    for hint, seconds in MODEL_REQUEST_INTERVALS:
        if hint in lowered:
            return seconds
    return DEFAULT_MIN_REQUEST_INTERVAL_SECONDS
TOKEN_OVERFLOW_HINTS = (
    "too many tokens",
    "token limit",
    "maximum context length",
    "context length exceeded",
    "prompt is too long",
    "request too large",
    "context window",
    "input is too long",
)

LANG_NAMES = {
    "ja": "Japanese", "zh": "Chinese", "ko": "Korean",
    "en": "English", "vi": "Vietnamese", "th": "Thai",
    "id": "Indonesian", "fr": "French", "de": "German",
    "es": "Spanish", "ru": "Russian",
}

STYLE_PRESETS = {
    "default": "",
    "formal": "Use formal, polite language. Use respectful pronouns.",
    "casual": "Use casual, natural everyday language. Like friends talking.",
    "keep_honorifics": "Keep Japanese honorifics like -san, -kun, -chan, -sama, senpai, sensei untranslated.",
    "action": "Use short, punchy sentences. Quick pace. Impactful dialogue.",
}

# Gemini models to try in order (fallback chain)
GEMINI_MODELS = [
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash-lite",
    "gemini-2.0-flash",
    "gemini-1.5-flash",
]

_NON_TEXT_MODEL_HINTS = ("embedding", "aqa", "imagen", "veo", "tts", "image", "audio", "robotics", "computer-use")


def fetch_gemini_models(api_key: str, timeout: float = 10.0) -> List[str]:
    """List every Gemini API model that supports generateContent for text (newest names first)."""
    base = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200"
    names: List[str] = []
    page_token = ""
    for _ in range(10):
        url = base + (f"&pageToken={page_token}" if page_token else "")
        request = urllib.request.Request(url, headers={"x-goog-api-key": api_key})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", errors="replace"))
        for item in payload.get("models", []):
            methods = item.get("supportedGenerationMethods") or []
            name = str(item.get("name", "")).removeprefix("models/")
            if "generateContent" not in methods or not name:
                continue
            if any(hint in name.lower() for hint in _NON_TEXT_MODEL_HINTS):
                continue
            if name not in names:
                names.append(name)
        page_token = payload.get("nextPageToken") or ""
        if not page_token:
            break
    gemini = sorted((n for n in names if n.startswith("gemini")), reverse=True)
    others = sorted((n for n in names if not n.startswith("gemini")), reverse=True)
    return gemini + others


# Provider options for UI
PROVIDERS = {
    "Gemini": "Google Gemini API (free tier available)",
    "OpenAI (Cloud GPT)": "OpenAI official cloud API",
    "OpenAI Compatible": "OpenAI / Ollama / LM Studio / any compatible API",
    "Google (Deep Translator)": "deep-translator Google backend",
    "Bing (translators)": "translators package Bing backend",
    "Baidu (translators)": "translators package Baidu backend",
    "Helsinki-NLP (HF)": "transformers pipeline opus-mt",
}


class QuotaExceededError(Exception):
    """All Gemini models exceeded quota."""
    pass


class PartialTranslationsError(Exception):
    """Raised when provider returns fewer/more items than requested."""

    def __init__(self, expected: int, actual: int, translations, aligned: bool = False):
        super().__init__(f"Expected {expected} translations, got {actual}")
        self.expected = expected
        self.actual = actual
        self.translations = translations
        self.aligned = aligned


def _build_manga_prompt(texts, source, target, custom_prompt, context_memory):
    """Build the translation prompt (shared between providers)."""
    source_name = LANG_NAMES.get(source, "Japanese")
    target_name = LANG_NAMES.get(target, "Vietnamese")
    style_text = f"\nStyle instructions: {custom_prompt}" if custom_prompt else ""
    context_section = context_memory.generate_context_prompt() if context_memory else ""

    return f"""Bạn là chuyên gia dịch manga/comic từ {source_name} sang {target_name}.
{context_section}
QUY TẮC DỊCH:
1. ĐÂY LÀ HỘI THOẠI NÓI - phải nghe tự nhiên như người thật nói chuyện
2. TUYỆT ĐỐI KHÔNG dịch word-by-word, phải diễn đạt lại theo cách tự nhiên
3. Giữ nguyên cảm xúc, tính cách nhân vật qua cách dùng từ

HƯỚNG DẪN CHO TIẾNG VIỆT:
- TÊN NHÂN VẬT: GIỮ NGUYÊN tên gốc, KHÔNG dịch nghĩa
  + Nhật: Tanaka, Yamato, Sakura (-san, -kun, -chan, senpai, sensei)
  + Hàn: Kim, Park, Lee (sunbae, oppa, hyung, noona)
  + Trung: Lý, Trương, Vương (sư huynh, sư đệ, đại nhân)
  + Việt hóa nhẹ: sunbae → tiền bối, sensei → thầy
- Đại từ nhân xưng: chọn phù hợp với quan hệ và giữ NHẤT QUÁN
  + Bạn bè thân: tao/mày, tớ/cậu
  + Người yêu: anh/em, mình/bạn
  + Người lạ/trang trọng: tôi/anh/chị
  + Gia đình: con/bố/mẹ/ông/bà
- Thán từ dịch tự nhiên (くそ→Chết tiệt, やばい→Toang rồi, すごい→Đỉnh thật, なに→Cái gì)
- Câu ngắn giữ ngắn, impact mạnh
- Dùng khẩu ngữ tự nhiên: oke, ngon, tởm, đỉnh, toang...
- TRÁNH: dịch kiểu sách giáo khoa, dùng quá nhiều Hán Việt, thêm thắt dài dòng{style_text}

Input texts (JSON object - key là ID cố định của bubble, value là text):
{json.dumps({str(index): text for index, text in enumerate(texts)}, ensure_ascii=False)}

IMPORTANT: Trả về ĐÚNG một JSON object. Giữ nguyên chính xác mọi key ID, không đổi hoặc bỏ sót key.
Nếu có tên nhân vật hoặc thuật ngữ mới, đặt chúng trong object "terms"; không viết gì ngoài JSON.
Format: {{"translations":{{"0":"bản dịch 1","1":"bản dịch 2"}},"terms":{{"tên gốc":"tên dịch"}}}}"""


def _parse_json_response(result_text, context_memory=None, expected_count=None):
    """Parse the translation JSON from model response."""
    if context_memory:
        context_memory.parse_extracted_terms(result_text)
    result_text = re.sub(r'\[TERMS\].*?\[/TERMS\]', '', result_text, flags=re.DOTALL).strip()
    object_start = result_text.find("{")
    array_start = result_text.find("[")
    starts = [index for index in (object_start, array_start) if index >= 0]
    if not starts:
        raise ValueError("Translation response did not contain JSON")
    parsed, _ = json.JSONDecoder().raw_decode(result_text[min(starts):])
    if context_memory and isinstance(parsed, dict):
        terms = parsed.get("terms")
        if isinstance(terms, dict):
            for original, translated in terms.items():
                if isinstance(original, str) and isinstance(translated, str):
                    if original.strip() and translated.strip():
                        context_memory.add_term(
                            original.strip(), translated.strip(), is_name=True
                        )
    items = parsed.get("translations") if isinstance(parsed, dict) else parsed
    if isinstance(items, dict):
        if expected_count is None:
            raise ValueError("Expected translation count is required for ID-based responses")
        translations = [None] * expected_count
        for raw_identifier, value in items.items():
            identifier = str(raw_identifier)
            if not identifier.isdigit():
                continue
            index = int(identifier)
            if 0 <= index < expected_count and isinstance(value, str):
                translations[index] = value
        return translations, True

    if not isinstance(items, list):
        raise ValueError("Translation response must contain a translations object or array")

    if items and all(isinstance(item, dict) for item in items):
        if expected_count is None:
            raise ValueError("Expected translation count is required for ID-based responses")
        translations = [None] * expected_count
        duplicate_ids = set()
        for item in items:
            identifier = item.get("id")
            if isinstance(identifier, str) and identifier.isdigit():
                identifier = int(identifier)
            if not isinstance(identifier, int) or not 0 <= identifier < expected_count:
                continue
            if translations[identifier] is not None:
                duplicate_ids.add(identifier)
                continue
            value = item.get("text", item.get("translation"))
            if isinstance(value, str):
                translations[identifier] = value
        for identifier in duplicate_ids:
            translations[identifier] = None
        return translations, True

    if not all(isinstance(item, str) for item in items):
        raise ValueError("Translation array must contain strings or ID-based objects")
    return items, expected_count is None or len(items) == expected_count


def _estimate_text_tokens(text: str) -> int:
    """Estimate token usage conservatively without external tokenizers."""
    if not text:
        return 1
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    non_ascii_chars = len(text) - ascii_chars
    word_count = len(text.split())
    estimated = math.ceil(ascii_chars / 3.5 + non_ascii_chars / 1.5)
    return max(estimated, word_count, 1)


def _estimate_prompt_tokens(
    texts: List[str],
    source: str,
    target: str,
    custom_prompt: Optional[str],
    context_memory: Optional[ContextMemory],
) -> int:
    prompt = _build_manga_prompt(texts, source, target, custom_prompt, context_memory)
    return _estimate_text_tokens(prompt)


def _split_texts_for_prompt_budget(
    texts: List[str],
    source: str,
    target: str,
    custom_prompt: Optional[str],
    context_memory: Optional[ContextMemory],
    max_prompt_tokens: int = DEFAULT_MAX_PROMPT_TOKENS,
) -> List[List[str]]:
    if not texts:
        return []

    chunks = []
    current_chunk = []
    for text in texts:
        candidate_chunk = current_chunk + [text]
        estimated_tokens = _estimate_prompt_tokens(
            candidate_chunk, source, target, custom_prompt, context_memory
        )
        if current_chunk and estimated_tokens > max_prompt_tokens:
            chunks.append(current_chunk)
            current_chunk = [text]
            continue
        current_chunk = candidate_chunk

    if current_chunk:
        chunks.append(current_chunk)
    return chunks


def _is_token_limit_error(error: Exception) -> bool:
    error_text = str(error).lower()
    return any(hint in error_text for hint in TOKEN_OVERFLOW_HINTS)


def _translate_chunk_with_fallback(
    texts: List[str],
    source: str,
    target: str,
    custom_prompt: Optional[str],
    context_memory: Optional[ContextMemory],
    request_fn: Callable[[List[str], str, str, Optional[ContextMemory]], List[str]],
) -> List[str]:
    try:
        return request_fn(texts, source, target, context_memory)
    except Exception as error:
        if len(texts) <= 1 or not _is_token_limit_error(error):
            raise
        midpoint = max(1, len(texts) // 2)
        print(
            "Prompt still exceeded provider token limit; "
            f"splitting chunk of {len(texts)} blocks into {midpoint} + {len(texts) - midpoint}."
        )
        left = _translate_chunk_with_fallback(
            texts[:midpoint], source, target, custom_prompt, context_memory, request_fn
        )
        right = _translate_chunk_with_fallback(
            texts[midpoint:], source, target, custom_prompt, context_memory, request_fn
        )
        return left + right


def _translate_in_chunks(
    texts: List[str],
    source: str,
    target: str,
    custom_prompt: Optional[str],
    context_memory: Optional[ContextMemory],
    request_fn: Callable[[List[str], str, str, Optional[ContextMemory]], List[str]],
) -> List[str]:
    chunks = _split_texts_for_prompt_budget(
        texts, source, target, custom_prompt, context_memory
    )
    if len(chunks) > 1:
        print(
            f"Split translation into {len(chunks)} requests "
            f"(limit ~{DEFAULT_MAX_PROMPT_TOKENS} prompt tokens/request)."
        )

    translations = []
    for index, chunk in enumerate(chunks, start=1):
        if len(chunks) > 1:
            print(f"Translating chunk {index}/{len(chunks)} with {len(chunk)} blocks...")
        translations.extend(
            _translate_chunk_with_fallback(
                chunk, source, target, custom_prompt, context_memory, request_fn
            )
        )
    return translations


class GeminiTranslator:
    """Translator using Google Gemini API with automatic model fallback."""

    def __init__(self, api_key: str = None, custom_prompt: str = None,
                 style: str = "default", model_name: str = None):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY")
        if not self.api_key:
            raise ValueError("Gemini API key required. Set GEMINI_API_KEY or pass api_key.")
        import google.generativeai as genai
        genai.configure(api_key=self.api_key)
        self._genai = genai
        self.custom_prompt = custom_prompt or STYLE_PRESETS.get(style, "")
        # If user picked a specific model, use only that; otherwise use fallback chain
        if model_name:
            self._models = [model_name]
        else:
            self._models = list(GEMINI_MODELS)
        self.max_retries = MAX_RETRIES
        self._request_lock = threading.Lock()
        self._last_request_started = 0.0
        self.allow_model_fallback = False
        self.usage_callback = None  # called as callback(ok=, tokens=, rate_limited=, error=) per API request
        self._current_model_idx = 0
        self._init_model()

    def _report_usage(self, **event):
        callback = getattr(self, "usage_callback", None)
        if callback is None:
            return
        try:
            callback(**event)
        except Exception:  # noqa: BLE001 - statistics must never break a request
            pass

    @staticmethod
    def _response_tokens(response):
        metadata = getattr(response, "usage_metadata", None)
        try:
            return int(getattr(metadata, "total_token_count", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def generate_text(self, prompt):
        """One unpaced request (callers pace themselves); returns the response text."""
        try:
            response = self.model.generate_content(prompt)
        except Exception as exc:
            self._report_usage(ok=False, rate_limited=is_rate_limit_error(exc), error=str(exc))
            raise
        self._report_usage(tokens=self._response_tokens(response))
        return getattr(response, "text", "") or ""

    def _init_model(self):
        name = self._models[self._current_model_idx]
        self.model = self._genai.GenerativeModel(name)
        self.model_name = name
        self.min_request_interval = request_interval_for_model(name)

    def _try_next_model(self):
        """Switch to next fallback model. Returns True if there is one."""
        self._current_model_idx += 1
        if self._current_model_idx < len(self._models):
            self._init_model()
            print(f"Switched to fallback model: {self.model_name}")
            return True
        return False

    def _wait_for_request_slot(self):
        """Keep request start times far enough apart to avoid short RPM bursts."""
        with self._request_lock:
            elapsed = time.monotonic() - self._last_request_started
            wait_seconds = self.min_request_interval - elapsed
            if self._last_request_started and wait_seconds > 0:
                print(
                    f"[AI Translate] RPM pacing: wait {wait_seconds:.1f}s",
                    flush=True,
                )
                time.sleep(wait_seconds)
            self._last_request_started = time.monotonic()

    def translate_batch(
        self,
        texts: List[str],
        source: str = "ja",
        target: str = "vi",
        context_memory: Optional[ContextMemory] = None,
    ) -> List[str]:
        if not texts:
            return []
        indexed = [(i, t) for i, t in enumerate(texts) if t and t.strip()]
        if not indexed:
            return list(texts)
        texts_to_translate = [t for _, t in indexed]
        translations = _translate_in_chunks(
            texts_to_translate,
            source,
            target,
            self.custom_prompt,
            context_memory,
            self._batch_internal,
        )
        result = list(texts)
        for (idx, _), trans in zip(indexed, translations):
            result[idx] = trans
        return result

    def _batch_internal(
        self,
        texts: List[str],
        source: str,
        target: str,
        context_memory: Optional[ContextMemory] = None,
    ) -> List[str]:
        prompt = _build_manga_prompt(texts, source, target, self.custom_prompt, context_memory)

        result = self._try_model(prompt, texts, context_memory)
        if result is not None:
            return result
        raise QuotaExceededError(f"Quota exceeded for {self.model_name}.")

    def _try_model(self, prompt, texts, context_memory):
        """Try translating with current model. Returns translations or None if quota exceeded."""
        attempt = 0
        while attempt < self.max_retries:
            try:
                self._wait_for_request_slot()
                response = self.model.generate_content(prompt)
                self._report_usage(tokens=self._response_tokens(response))
                result_text = response.text.strip()
                translations, aligned = _parse_json_response(
                    result_text, context_memory, len(texts)
                )
                actual = sum(isinstance(item, str) for item in translations)
                if actual != len(texts):
                    raise PartialTranslationsError(
                        len(texts), actual, translations, aligned=aligned
                    )
                print(f"Translation OK with model: {self.model_name}")
                return translations
            except PartialTranslationsError:
                # Bubble up partial outputs so caller can keep successful items.
                raise
            except Exception as e:
                error_str = str(e)
                print(f"{self.model_name} attempt {attempt + 1}/{self.max_retries} failed: {e}")
                if "429" in error_str or "quota" in error_str.lower() or "resource" in error_str.lower():
                    self._report_usage(ok=False, rate_limited=True, error=error_str)
                    print(f"[AI Translate] Rate limit/quota reached; stop translation.", flush=True)
                    return None
                attempt += 1
                if attempt < self.max_retries:
                    delay = RETRY_DELAY_BASE * (2 ** (attempt - 1))
                    print(f"Retrying in {delay}s...")
                    time.sleep(delay)
        # All retries failed (non-quota error)
        raise RuntimeError(f"Dịch thất bại sau {self.max_retries} lần thử với {self.model_name}")

    def translate_pages_batch(
        self,
        pages_texts: Dict[str, List[str]],
        source: str = "ja",
        target: str = "vi",
        context_memory: Optional[ContextMemory] = None,
    ) -> Dict[str, List[str]]:
        if not pages_texts:
            return {}
        # Translate page by page using batch (which has fallback)
        result = {}
        for page_name, texts in pages_texts.items():
            result[page_name] = self.translate_batch(texts, source, target, context_memory)
        return result


class OpenAICompatibleTranslator:
    """Translator using any OpenAI-compatible API (OpenAI, Ollama, LM Studio, etc.)."""

    def __init__(self, api_key: str = "", base_url: str = "http://localhost:11434/v1",
                 model_name: str = "gemma3", custom_prompt: str = None, style: str = "default"):
        self.api_key = api_key
        self.base_url = base_url
        self.model_name = model_name
        self.custom_prompt = custom_prompt or STYLE_PRESETS.get(style, "")
        self.max_retries = MAX_RETRIES
        self.usage_callback = None  # called as callback(ok=, tokens=, rate_limited=, error=) per API request
        # Validate connection lazily on first call

    def _report_usage(self, **event):
        callback = getattr(self, "usage_callback", None)
        if callback is None:
            return
        try:
            callback(**event)
        except Exception:  # noqa: BLE001 - statistics must never break a request
            pass

    def _get_client(self):
        from openai import OpenAI
        return OpenAI(api_key=self.api_key or "ollama", base_url=self.base_url)

    def _list_available_models(self) -> List[str]:
        """Best-effort query model list from OpenAI-compatible endpoint."""
        # Try official client first.
        try:
            client = self._get_client()
            listed = client.models.list()
            names = []
            for item in getattr(listed, "data", []) or []:
                mid = getattr(item, "id", None)
                if mid:
                    names.append(str(mid))
            if names:
                return names
        except Exception:
            pass

        # Fallback HTTP call for compatibility with some gateways.
        try:
            root = self.base_url.rstrip("/")
            if root.endswith("/v1"):
                models_url = root + "/models"
            else:
                models_url = root + "/v1/models"
            with urllib.request.urlopen(models_url, timeout=3) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
            payload = json.loads(body)
            names = []
            for item in payload.get("data", []) or []:
                mid = item.get("id") if isinstance(item, dict) else None
                if mid:
                    names.append(str(mid))
            return names
        except Exception:
            return []

    def translate_batch(
        self,
        texts: List[str],
        source: str = "ja",
        target: str = "vi",
        context_memory: Optional[ContextMemory] = None,
    ) -> List[str]:
        if not texts:
            return []
        indexed = [(i, t) for i, t in enumerate(texts) if t and t.strip()]
        if not indexed:
            return list(texts)
        texts_to_translate = [t for _, t in indexed]
        translations = _translate_in_chunks(
            texts_to_translate,
            source,
            target,
            self.custom_prompt,
            context_memory,
            self._batch_internal,
        )
        result = list(texts)
        for (idx, _), trans in zip(indexed, translations):
            result[idx] = trans
        return result

    def _batch_internal(
        self,
        texts: List[str],
        source: str,
        target: str,
        context_memory: Optional[ContextMemory] = None,
    ) -> List[str]:
        prompt = _build_manga_prompt(texts, source, target, self.custom_prompt, context_memory)

        for attempt in range(self.max_retries):
            try:
                client = self._get_client()
                response = client.chat.completions.create(
                    model=self.model_name,
                    messages=[
                        {"role": "system", "content": "You are a professional manga translator. Always respond with valid JSON."},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.3,
                )
                self._report_usage(tokens=getattr(getattr(response, "usage", None), "total_tokens", 0) or 0)
                result_text = response.choices[0].message.content.strip()
                translations, aligned = _parse_json_response(
                    result_text, context_memory, len(texts)
                )
                actual = sum(isinstance(item, str) for item in translations)
                if actual != len(texts):
                    raise PartialTranslationsError(
                        len(texts), actual, translations, aligned=aligned
                    )
                print(f"Translation OK with {self.model_name} via {self.base_url}")
                return translations
            except PartialTranslationsError:
                # Preserve partial outputs for upstream best-effort handling.
                raise
            except Exception as e:
                err_text = str(e)
                print(f"OpenAI-compatible attempt {attempt + 1}/{self.max_retries} failed: {e}")
                self._report_usage(ok=False, rate_limited=is_rate_limit_error(e), error=err_text)

                lowered = err_text.lower()
                model_not_found = (
                    "not_found" in lowered
                    or "model" in lowered and "not found" in lowered
                    or "does not exist" in lowered
                    or "404" in lowered and "model" in lowered
                )
                if model_not_found:
                    available = self._list_available_models()
                    hint = ""
                    if available:
                        sample = ", ".join(available[:8])
                        if len(available) > 8:
                            sample += ", ..."
                        hint = f"\nModel khả dụng tại endpoint này: {sample}"
                    raise RuntimeError(
                        f"Model '{self.model_name}' không tồn tại trên endpoint {self.base_url}."
                        f"\nHãy chọn model có sẵn (ví dụ với Ollama: gemma3, llama3, qwen2.5)."
                        f"{hint}"
                    )

                if attempt < self.max_retries - 1:
                    delay = RETRY_DELAY_BASE * (2 ** attempt)
                    time.sleep(delay)
        raise RuntimeError(f"Dịch thất bại sau {self.max_retries} lần thử với {self.model_name}")

    def translate_pages_batch(
        self,
        pages_texts: Dict[str, List[str]],
        source: str = "ja",
        target: str = "vi",
        context_memory: Optional[ContextMemory] = None,
    ) -> Dict[str, List[str]]:
        if not pages_texts:
            return {}
        result = {}
        for page_name, texts in pages_texts.items():
            result[page_name] = self.translate_batch(texts, source, target, context_memory)
        return result


class ExternalSimpleTranslator:
    """Simple non-LLM translators inspired by Manga-Translator project."""

    def __init__(self, backend: str = "google", model_name: str = "Helsinki-NLP/opus-mt-ja-en"):
        self.backend = backend
        self.model_name = model_name
        self._hf_pipe = None
        self._hf_model = None
        self._hf_tokenizer = None
        self._hf_torch = None
        self._fallback_warned = False

    def _get_hf_seq2seq(self):
        try:
            from transformers import AutoTokenizer, AutoModelForSeq2SeqLM
            import torch
        except Exception as e:
            raise RuntimeError("Thiếu package HF (transformers/torch/sentencepiece). Hãy cài: pip install transformers torch sentencepiece") from e
        if self._hf_model is None or self._hf_tokenizer is None:
            print(f"[HF] Loading translation model: {self.model_name}")
            self._hf_tokenizer = AutoTokenizer.from_pretrained(self.model_name)
            self._hf_model = AutoModelForSeq2SeqLM.from_pretrained(self.model_name)
            self._hf_model.eval()
            self._hf_torch = torch
            print("[HF] Model loaded")
        return self._hf_model, self._hf_tokenizer, self._hf_torch

    def _translate_hf_batch(self, texts: List[str]) -> List[str]:
        model, tokenizer, torch = self._get_hf_seq2seq()
        if not texts:
            return []

        # Process in chunks to avoid excessive RAM usage for long pages.
        chunk_size = min(16, max(1, len(texts)))
        translated = []
        for i in range(0, len(texts), chunk_size):
            chunk = texts[i : i + chunk_size]
            encoded = tokenizer(
                chunk,
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=512,
            )
            with torch.no_grad():
                generated = model.generate(**encoded, max_new_tokens=256)
            decoded = tokenizer.batch_decode(generated, skip_special_tokens=True)
            translated.extend(decoded)
        return translated

    @staticmethod
    def _normalize_lang(code: str) -> str:
        mapping = {"ja": "jp", "zh": "zh-CN", "vi": "vi", "en": "en", "ko": "ko", "th": "th", "id": "id", "fr": "fr", "de": "de", "es": "es", "ru": "ru"}
        return mapping.get(code, code)

    @staticmethod
    def _normalize_lang_google(code: str) -> str:
        # deep-translator works best with Google codes (and "auto" for source detection).
        mapping = {
            "auto": "auto",
            "ja": "ja",
            "zh": "zh-CN",
            "vi": "vi",
            "en": "en",
            "ko": "ko",
            "th": "th",
            "id": "id",
            "fr": "fr",
            "de": "de",
            "es": "es",
            "ru": "ru",
        }
        return mapping.get(code, code)

    @staticmethod
    def _normalize_lang_translators(code: str) -> str:
        # translators package expects ISO-like codes for most engines.
        mapping = {
            "auto": "auto",
            "ja": "ja",
            "zh": "zh-CN",
            "vi": "vi",
            "en": "en",
            "ko": "ko",
            "th": "th",
            "id": "id",
            "fr": "fr",
            "de": "de",
            "es": "es",
            "ru": "ru",
        }
        return mapping.get(code, code)

    def _translate_single(self, text: str, source: str, target: str) -> str:
        if not text or not text.strip():
            return text

        if self.backend == "google":
            try:
                from deep_translator import GoogleTranslator
            except Exception as e:
                raise RuntimeError("Thiếu package 'deep-translator'. Hãy cài: pip install deep-translator") from e
            src = self._normalize_lang_google(source)
            tgt = self._normalize_lang_google(target)
            return GoogleTranslator(source=src, target=tgt).translate(text) or text

        if self.backend in ("bing", "baidu"):
            try:
                import translators as ts
            except Exception as e:
                raise RuntimeError("Thiếu package 'translators'. Hãy cài: pip install translators") from e
            provider = "bing" if self.backend == "bing" else "baidu"
            try:
                out = ts.translate_text(
                    text,
                    translator=provider,
                    from_language=self._normalize_lang_translators(source),
                    to_language=self._normalize_lang_translators(target),
                )
                if out:
                    return out
                raise RuntimeError("Empty translation result")
            except Exception as e:
                # translators package backends (especially baidu/bing) can be unstable/uncertified.
                # Fallback to Google backend to avoid returning unchanged text for all items.
                detail = str(e) or repr(e)
                if not self._fallback_warned:
                    print(f"[{self.backend}] Backend failed, fallback to Google translator: {detail}", flush=True)
                    self._fallback_warned = True
                try:
                    from deep_translator import GoogleTranslator
                except Exception as inner:
                    raise RuntimeError(
                        f"{self.backend} backend failed ({detail}) and Google fallback unavailable. "
                        "Hãy cài: pip install deep-translator"
                    ) from inner
                src = self._normalize_lang_google(source)
                tgt = self._normalize_lang_google(target)
                return GoogleTranslator(source=src, target=tgt).translate(text) or text

        if self.backend == "hf":
            output = self._translate_hf_batch([text])
            return (output[0] if output else text) or text

        raise ValueError(f"Unsupported backend: {self.backend}")

    def translate_batch(
        self,
        texts: List[str],
        source: str = "ja",
        target: str = "vi",
        context_memory: Optional[ContextMemory] = None,
    ) -> List[str]:
        if self.backend == "hf":
            # HF seq2seq model is much faster when called once with a list instead of per-text calls.
            indexed = [(i, t) for i, t in enumerate(texts) if t and t.strip()]
            if not indexed:
                return list(texts)
            try:
                payload = [t for _, t in indexed]
                print(f"[HF] Translating {len(payload)} blocks in one batch...")
                outputs = self._translate_hf_batch(payload)
                results = list(texts)
                for (i, _), out in zip(indexed, outputs):
                    results[i] = out or texts[i]
                print("[HF] Batch translation completed")
                return results
            except Exception as e:
                print(f"[HF] Batch translate failed, fallback per-text: {e}")

        results = []
        failures = []
        non_empty_count = 0
        for text in texts:
            if text and text.strip():
                non_empty_count += 1
            try:
                results.append(self._translate_single(text, source, target))
            except Exception as e:
                results.append(text)
                failures.append(str(e))

        # Do not silently return all-original when backend actually failed.
        if non_empty_count > 0 and len(failures) >= non_empty_count:
            samples = " | ".join(failures[:2])
            raise RuntimeError(
                f"{self.backend} translator failed for all texts. "
                f"Check Internet/access limits/provider availability. Details: {samples}"
            )
        if failures:
            print(f"[{self.backend}] Partial failures: {len(failures)}/{max(1, non_empty_count)}", flush=True)
        return results

    def translate_pages_batch(
        self,
        pages_texts: Dict[str, List[str]],
        source: str = "ja",
        target: str = "vi",
        context_memory: Optional[ContextMemory] = None,
    ) -> Dict[str, List[str]]:
        result = {}
        for page_name, texts in pages_texts.items():
            result[page_name] = self.translate_batch(texts, source, target, context_memory)
        return result
