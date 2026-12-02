from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from eatery_core.domain.models import Addon, LineItemInput, MenuItem


_WORD_NUMBERS: dict[str, int] = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}


class OrderParser(Protocol):
    def parse_lines(
        self,
        raw_text: str,
        menu_items: list[MenuItem],
        addons: list[Addon],
    ) -> list[LineItemInput]:
        """Translate natural language order text into validated LineItemInput entries."""


def _normalize(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_quantity(clause: str) -> int:
    tokens = clause.split()
    for tok in tokens[:4]:
        if tok.isdigit():
            qty = int(tok)
            if qty > 0:
                return qty
        if tok in _WORD_NUMBERS:
            return _WORD_NUMBERS[tok]
    return 1


@dataclass
class DeterministicOrderParser:
    """Catalog-grounded parser that resolves quantities, menu items, and add-ons deterministically."""

    def parse_lines(
        self,
        raw_text: str,
        menu_items: list[MenuItem],
        addons: list[Addon],
    ) -> list[LineItemInput]:
        if not raw_text or not raw_text.strip():
            raise ValueError("Order text cannot be empty")

        clauses = [
            part.strip()
            for part in re.split(r"\b(?:and|also)\b|,|;", raw_text.lower())
            if part.strip()
        ]

        active_menu = [m for m in menu_items if m.is_active]
        active_addons = [a for a in addons if a.is_active]

        menu_candidates: list[tuple[str, MenuItem]] = []
        for item in active_menu:
            for alias in {item.code.replace("_", " "), item.display_name.lower()}:
                norm_alias = _normalize(alias)
                if norm_alias:
                    menu_candidates.append((norm_alias, item))
        # Match longer names/codes first so specific items win over substrings
        menu_candidates.sort(key=lambda pair: len(pair[0]), reverse=True)

        addon_candidates: list[tuple[str, Addon]] = []
        for addon in active_addons:
            for alias in {addon.code.replace("_", " "), addon.display_name.lower()}:
                norm_alias = _normalize(alias)
                if norm_alias:
                    addon_candidates.append((norm_alias, addon))
        addon_candidates.sort(key=lambda pair: len(pair[0]), reverse=True)

        parsed: list[LineItemInput] = []
        for clause in clauses:
            norm_clause = _normalize(clause)
            if not norm_clause:
                continue

            matched_item: MenuItem | None = None
            for alias, item in menu_candidates:
                if re.search(rf"\b{re.escape(alias)}\b", norm_clause):
                    matched_item = item
                    break

            if matched_item is None:
                continue

            matched_addons: list[str] = []
            for alias, addon in addon_candidates:
                if re.search(rf"\b{re.escape(alias)}\b", norm_clause):
                    if addon.code not in matched_addons:
                        matched_addons.append(addon.code)

            qty = _extract_quantity(norm_clause)
            parsed.append(
                LineItemInput(
                    item_code=matched_item.code,
                    quantity=qty,
                    addon_codes=matched_addons,
                )
            )

        if not parsed:
            raise ValueError(f"Could not match any active menu item in order text: '{raw_text}'")

        return parsed


@dataclass
class CloudLLMOrderParser:
    """Optional cloud LLM parser adapter using an OpenAI-compatible chat completions endpoint."""

    api_key: str
    model: str = "gpt-4o-mini"
    base_url: str = "https://api.openai.com/v1"
    timeout_seconds: float = 15.0
    fallback_parser: DeterministicOrderParser | None = None

    @classmethod
    def from_env(cls) -> CloudLLMOrderParser | None:
        api_key = os.getenv("EATERY_LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not api_key:
            return None
        return cls(
            api_key=api_key,
            model=os.getenv("EATERY_LLM_MODEL", "gpt-4o-mini"),
            base_url=os.getenv("EATERY_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            timeout_seconds=float(os.getenv("EATERY_LLM_TIMEOUT_SECONDS", "15.0")),
            fallback_parser=DeterministicOrderParser(),
        )

    def parse_lines(
        self,
        raw_text: str,
        menu_items: list[MenuItem],
        addons: list[Addon],
    ) -> list[LineItemInput]:
        valid_menu_codes = {m.code for m in menu_items if m.is_active}
        valid_addon_codes = {a.code for a in addons if a.is_active}

        catalog_summary = {
            "menu_items": [
                {"code": m.code, "name": m.display_name}
                for m in menu_items
                if m.is_active
            ],
            "addons": [
                {"code": a.code, "name": a.display_name}
                for a in addons
                if a.is_active
            ],
        }

        system_prompt = (
            "You extract structured eatery order lines from user text using ONLY the provided catalog codes. "
            "Return strictly valid JSON with shape: "
            '{"lines": [{"item_code": "string", "quantity": 1, "addon_codes": ["string"]}]}'
        )
        user_prompt = json.dumps(
            {
                "order_text": raw_text,
                "catalog": catalog_summary,
            }
        )

        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                resp.raise_for_status()
                body = resp.json()

            content = body["choices"][0]["message"]["content"].strip()
            if content.startswith("```"):
                content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.DOTALL).strip()

            parsed_obj = json.loads(content)
            raw_lines = parsed_obj.get("lines", [])
            validated: list[LineItemInput] = []

            for entry in raw_lines:
                item_code = str(entry.get("item_code", "")).strip()
                qty = int(entry.get("quantity", 0))
                addon_codes = [
                    str(c).strip()
                    for c in entry.get("addon_codes", [])
                    if str(c).strip() in valid_addon_codes
                ]
                if item_code in valid_menu_codes and qty > 0:
                    validated.append(
                        LineItemInput(
                            item_code=item_code,
                            quantity=qty,
                            addon_codes=addon_codes,
                        )
                    )

            if not validated:
                raise ValueError("LLM returned no valid catalog line items")

            return validated

        except Exception:
            if self.fallback_parser is not None:
                return self.fallback_parser.parse_lines(raw_text, menu_items, addons)
            raise
