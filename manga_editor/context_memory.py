"""
Context Memory for consistent manga translation.
Tracks character names, pronouns, terms, and story context.
"""
import re
from typing import Dict, List, Tuple
from collections import defaultdict


class ContextMemory:
    NAME_PATTERNS = [
        r'(\w+)[-\s]?(さん|君|くん|ちゃん|様|さま|先生|先輩|後輩|殿)',
        r'(\w+)[-\s]?(씨|님|선배|후배|형|누나|오빠|언니)',
        r'(\w+)[-\s]?(先生|小姐|大人|师父|师兄|师姐)',
        r'\b([A-Z][a-z]{2,})\b',
    ]
    MAX_RECENT_PAGES = 5

    def __init__(self):
        self.story_summary = ""
        self.terms: Dict[str, str] = {}
        self.term_usage: Dict[str, int] = defaultdict(int)
        self.recent_translations: List[Dict] = []
        self.character_names: Dict[str, str] = {}

    def update_from_translation(self, original_texts: Dict[str, List[str]], translated_texts: Dict[str, List[str]]):
        for page_name in original_texts:
            orig_list = original_texts.get(page_name, [])
            trans_list = translated_texts.get(page_name, [])
            self.recent_translations.append({
                'page': page_name,
                'original': orig_list,
                'translated': trans_list,
            })
            if len(self.recent_translations) > self.MAX_RECENT_PAGES:
                self.recent_translations = self.recent_translations[-self.MAX_RECENT_PAGES:]
            self._extract_terms(orig_list, trans_list)
        self._update_summary()

    def _extract_terms(self, originals: List[str], translations: List[str]):
        if len(originals) != len(translations):
            return
        for orig, trans in zip(originals, translations):
            if not orig or not trans:
                continue
            for pattern in self.NAME_PATTERNS:
                matches = re.findall(pattern, orig)
                for match in matches:
                    name = match[0] if isinstance(match, tuple) else match
                    if len(name) >= 2:
                        self.term_usage[name] += 1

    def _update_summary(self):
        if not self.recent_translations:
            self.story_summary = ""
            return
        all_texts = []
        for entry in self.recent_translations[-3:]:
            all_texts.extend(entry.get('translated', []))
        lines = [t for t in all_texts if t and len(t) > 10][:3]
        self.story_summary = " | ".join(lines) + "..." if lines else ""

    def add_term(self, original: str, translated: str, is_name: bool = False):
        self.terms[original] = translated
        self.term_usage[original] += 5
        if is_name:
            self.character_names[original] = translated

    def generate_context_prompt(self) -> str:
        sections = []
        if self.character_names:
            names_text = "CHARACTER NAMES (use consistently):\n"
            for orig, trans in list(self.character_names.items())[:15]:
                names_text += f"  {orig} → {trans}\n"
            sections.append(names_text)
        priority = sorted(self.term_usage.items(), key=lambda x: x[1], reverse=True)
        frequent = [(t, c) for t, c in priority if c >= 2][:15]
        if frequent:
            terms_text = "KEY TERMS (translate consistently):\n"
            for term, count in frequent:
                if term in self.terms:
                    terms_text += f"  {term} → {self.terms[term]}\n"
                else:
                    terms_text += f"  {term} (×{count})\n"
            sections.append(terms_text)
        if self.story_summary:
            sections.append(f"STORY SO FAR:\n  {self.story_summary}\n")
        if not sections:
            return ""
        return "---\nCONTEXT MEMORY:\n" + "".join(sections) + "---\n"

    def parse_extracted_terms(self, response_text: str) -> Dict[str, str]:
        extracted = {}
        match = re.search(r'\[TERMS\](.*?)\[/TERMS\]', response_text, re.DOTALL)
        if match:
            for line in match.group(1).strip().split('\n'):
                line = line.strip()
                if '→' in line:
                    parts = line.split('→', 1)
                    if len(parts) == 2:
                        orig, trans = parts[0].strip(), parts[1].strip()
                        if orig and trans:
                            extracted[orig] = trans
        for orig, trans in extracted.items():
            self.add_term(orig, trans, is_name=True)
        return extracted

    def clear(self):
        self.story_summary = ""
        self.terms.clear()
        self.term_usage.clear()
        self.recent_translations.clear()
        self.character_names.clear()

    def to_dict(self) -> dict:
        return {
            'story_summary': self.story_summary,
            'terms': dict(self.terms),
            'term_usage': dict(self.term_usage),
            'character_names': dict(self.character_names),
            'recent_translations': self.recent_translations,
        }

    @classmethod
    def from_dict(cls, data: dict) -> 'ContextMemory':
        mem = cls()
        mem.story_summary = data.get('story_summary', '')
        mem.terms = data.get('terms', {})
        mem.term_usage = defaultdict(int, data.get('term_usage', {}))
        mem.character_names = data.get('character_names', {})
        mem.recent_translations = data.get('recent_translations', [])
        return mem
