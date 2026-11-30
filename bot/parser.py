import re
from typing import Dict, Iterable

def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())

def parse_submission(content: str, categories: Iterable[str]) -> Dict[str, int]:
    """
    Expected format (one category per line):
      Artifacts: 12000
      Cryocubes: 15000
      Wild Cat Gold: 11000

    Category names are matched case-insensitively and punctuation-insensitively.
    A submission must include at least one recognized category.
    """
    known = {normalize(name): name for name in categories}
    quantities: Dict[str, int] = {}

    for line in content.splitlines():
        match = re.match(r"^\s*(.*?)\s*[:=—-]\s*([\d,]+)\s*$", line)
        if not match:
            continue
        key = normalize(match.group(1))
        if key not in known:
            continue
        amount = int(match.group(2).replace(",", ""))
        if amount < 0:
            raise ValueError("Quantities cannot be negative.")
        canonical = known[key]
        quantities[canonical] = quantities.get(canonical, 0) + amount

    if not quantities:
        raise ValueError(
            "I couldn't find any recognized category quantities. "
            "Use one line per category, for example `Artifacts: 12000`."
        )
    return quantities
