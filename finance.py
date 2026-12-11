from datetime import date
from decimal import Decimal

SETTINGS = {
    "opening": "Opening savings",
    "reserve": "Emergency reserve",
    "debt": "Outstanding obligations",
    "goal": "Savings goal target",
    "capital": "Investment budget cap",
}
SINGLE_SETTINGS = {"opening", "reserve", "capital"}


def summarize(records, as_of=None):
    today = as_of or date.today()
    current_month = today.isoformat()[:7]
    months, categories, settings = {}, {}, {}
    opening = next((row for row in records if row["kind"] == "opening"), None)
    cutoff = opening["entry_date"] if opening else ""
    running = Decimal(0)
    if opening and cutoff <= today.isoformat():
        running = Decimal(str(opening["amount"]))
    flows = []
    for row in records:
        day, kind = row["entry_date"], row["kind"]
        if day > today.isoformat():
            continue
        amount = Decimal(str(row["amount"]))
        if kind in SETTINGS:
            settings[kind] = settings.get(kind, Decimal(0)) + amount
        else:
            month = day[:7]
            bucket = months.setdefault(month, {"income": Decimal(0), "expense": Decimal(0)})
            bucket[kind] += amount
            flows.append((day, kind, amount))
            if kind == "expense" and month == current_month:
                label = row["category"]
                categories[label] = categories.get(label, Decimal(0)) + amount
    growth = {}
    if opening and cutoff <= today.isoformat():
        growth[cutoff[:7]] = running
    for day, kind, amount in sorted(flows):
        if day > cutoff:
            running += amount if kind == "income" else -amount
            growth[day[:7]] = running
    growth[current_month] = running
    month = months.get(current_month, {"income": Decimal(0), "expense": Decimal(0)})
    surplus = month["income"] - month["expense"]
    reserves, debt = settings.get("reserve", 0), settings.get("debt", 0)
    capital = max(Decimal(0), running - reserves - debt)
    if "capital" in settings:
        capital = min(capital, settings["capital"])
    target = settings.get("goal", 0)
    return {
        "income": float(month["income"]), "expense": float(month["expense"]),
        "total_income": float(sum(row["income"] for row in months.values())),
        "total_expenses": float(sum(row["expense"] for row in months.values())),
        "surplus": float(surplus), "savings": float(running), "available_capital": float(capital),
        "budget_cap": float(settings["capital"]) if "capital" in settings else None,
        "savings_rate": float(surplus / month["income"] * 100) if month["income"] else None,
        "reserve": float(reserves), "debt": float(debt), "goal": float(target),
        "goal_progress": float(max(0, running) / target) if target else None,
        "projected": {str(n): float(running + surplus * n) for n in (3, 6, 12)},
        "months": {key: {k: float(v) for k, v in months[key].items()} for key in sorted(months)},
        "categories": {key: float(v) for key, v in categories.items()},
        "growth": {key: float(v) for key, v in sorted(growth.items())},
    }

