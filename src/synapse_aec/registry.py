import re
from collections import defaultdict
from dataclasses import dataclass

from .models import Detail, Duplicate, Sheet

_TRANSLATE = str.maketrans("abcdefghijklmnopqrstuvwxyz‐‑‒–—−", "ABCDEFGHIJKLMNOPQRSTUVWXYZ------")


def sheet_key(value: str) -> str:
    return re.sub(r"(?<=\d)\u00ad(?=\d)", "-", value.strip().translate(_TRANSLATE))


def has_identifier(value: str) -> bool:
    """A blank or punctuation-only field cannot identify a sheet or detail."""
    return any(character.isalnum() for character in value)


@dataclass
class Index:
    sheets: dict[str, list[Sheet]]
    by_sheet: dict[str, list[Detail]]
    details: dict[tuple[str, str], list[Detail]]

    @classmethod
    def build(cls, sheets: list[Sheet], details: list[Detail]):
        idx = cls(defaultdict(list), defaultdict(list), defaultdict(list))
        for sheet in sheets:
            idx.sheets[sheet.sheet_id].append(sheet)
        for d in details:
            idx.by_sheet[d.sheet_id].append(d)
            idx.details[d.sheet_id, d.detail_id].append(d)
        return idx

    def duplicates(self) -> list[Duplicate]:
        sheets = [Duplicate(sheet_id=key, lines=[s.line for s in rows])
                  for key, rows in self.sheets.items() if len(rows) > 1]
        details = [Duplicate(sheet_id=key[0], detail_id=key[1], lines=[d.line for d in rows])
                   for key, rows in self.details.items() if len(rows) > 1]
        return sheets + details
