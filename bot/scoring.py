from typing import Dict, Any

def calculate(quantities: Dict[str, int], categories: list[str],
              points_per_unit: float, minimum_per_category: int) -> Dict[str, Any]:
    normalized = {name: int(quantities.get(name, 0)) for name in categories}
    total_units = sum(normalized.values())
    total_points = total_units * float(points_per_unit)
    eligible = (
        total_units >= minimum_per_category * len(categories)
        and all(value >= minimum_per_category for value in normalized.values())
    ) if minimum_per_category > 0 else True

    return {
        "quantities": normalized,
        "total_units": total_units,
        "total_points": total_points,
        "eligible": eligible,
    }
