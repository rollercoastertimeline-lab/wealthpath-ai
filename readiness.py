"""Cash-flow planning in decimal currency, with observed and scheduled inputs kept separate."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from statistics import median
import re

from finance import summarize

ZERO = Decimal(0)
CENT = Decimal("0.01")
HORIZONS = (30, 60, 90)
ESSENTIAL = set("rent housing utility utilities electricity water gas grocery groceries food medicine medical insurance transport tuition education childcare internet mortgage".split())
OPTIONAL = set("entertainment restaurant restaurants dining takeaway games streaming leisure vacation shopping hobby gifts".split())
RATES = {"Conservative": Decimal(".15"), "Moderate": Decimal(".30"), "Higher risk": Decimal(".45")}
RISK_CAP = {"Low": Decimal(".15"), "Moderate": Decimal(".30"), "High": Decimal(".45")}
ASSUMPTIONS = (
    "The current balance comes from the ledger. An opening snapshot already includes same-day transactions.",
    "History uses up to six completed calendar months. Categories seen in at least two months, including a recent "
    "month, may repeat at their median recorded amount and typical day.",
    "A monthly schedule replaces the matching historical category and direction. Dated one-offs replace "
    "matching historical estimates in their due month. Use a separate category for a genuinely additional cost.",
    "Linked debt is protected as an outstanding balance. Paying a linked bill uses that earmark first, "
    "and only your entered installments are scheduled for that loan category.",
    "Ledger entries reduce the matching month's historical estimate. Record scheduled items as received or paid "
    "in the schedule so the same payment cannot remain due.",
    "Only the next receipt explicitly marked confirmed supports the protected cash calculation. Bills are paid before "
    "income arriving on the same day. Overdue scheduled payments are due immediately and overdue income is expected.",
    "Cash protection covers outstanding debt, all modeled 90-day outflows, later declared one-time needs, "
    "and the greater of the emergency earmark or three months of typical essential costs.",
    "Allocation scenarios retain at least 55% of uncommitted capital in cash. A goal balance is earmarked "
    "only when the profile says to protect it from investment.",
    "Income needs at least three completed months and variation of 20% or less to count as stable. "
    "The 15%, 30% and 45% scenarios start from the smaller of your budget cap or uncommitted cash. "
    "They can shrink with unstable income, a short holding period, "
    "lower risk tolerance or a failed stress test. Holding periods under six months trigger a pause.",
)


def decimal(value):
    return Decimal(str(value))


def money(value):
    return float(value.quantize(CENT, rounding=ROUND_HALF_UP))


def month_shift(day, count, anchor=1):
    year, month = divmod(day.year * 12 + day.month - 1 + count, 12)
    return date(year, month + 1, min(anchor, monthrange(year, month + 1)[1]))


def key(value):
    return " ".join(value.casefold().split())


def spending_class(label):
    words = set(re.findall(r"[a-z]+", key(label)))
    if words & ESSENTIAL:
        return "Essential"
    return "Optional" if words & OPTIONAL else "Unclassified"


def analyze_history(records, today):
    flows = [row for row in records if row["kind"] in ("income", "expense")
             and date.fromisoformat(row["entry_date"]) <= today]
    current = today.replace(day=1)
    first = min((date.fromisoformat(r["entry_date"]).replace(day=1) for r in flows), default=current)
    months = [month_shift(current, -n) for n in range(6, 0, -1) if month_shift(current, -n) >= first]
    # Gaps between observed months count as zero in stability measures.
    monthly = {m: {"income": ZERO, "expense": ZERO} for m in months}
    observed, groups, days, labels = defaultdict(lambda: ZERO), defaultdict(dict), defaultdict(list), {}
    for row in flows:
        day = date.fromisoformat(row["entry_date"])
        month = day.replace(day=1)
        kind, name = row["kind"], key(row["category"])
        amount = decimal(row["amount"])
        observed[(month, kind, name)] += amount
        if month in monthly:
            monthly[month][kind] += amount
            groups[kind, name][month] = observed[(month, kind, name)]
            days[kind, name].append(day.day)
            labels[kind, name] = row["category"]
    recent = {month_shift(current, -1), month_shift(current, -2)}
    patterns = [{
        "kind": kind, "category": labels[kind, name], "name": name,
        "amount": median(amounts.values()), "day": int(median(days[kind, name])),
        "priority": spending_class(name) if kind == "expense" else None,
    } for (kind, name), amounts in sorted(groups.items()) if len(amounts) >= 2 and recent.intersection(amounts)]
    incomes = [m["income"] for m in monthly.values()]
    stability = "Limited history"
    if len(incomes) >= 3:
        mean = sum(incomes) / len(incomes)
        variance = sum((value - mean) ** 2 for value in incomes) / len(incomes)
        stability = "Stable" if mean and all(incomes) and variance <= (mean * Decimal(".20")) ** 2 else "Unstable"
    surplus = [m["income"] - m["expense"] for m in monthly.values()]
    current_spending = {"Essential": ZERO, "Optional": ZERO, "Unclassified": ZERO}
    for (month, kind, name), amount in observed.items():
        if kind == "expense" and month == current:
            current_spending[spending_class(name)] += amount
    history = {"income_stability": stability, "months_observed": len(months),
               "positive_savings_months": sum(value > ZERO for value in surplus),
               "median_monthly_surplus": money(median(surplus)) if surplus else None,
               "current_spending": {label: money(amount) for label, amount in current_spending.items()},
               "months": [{"month": m.isoformat()[:7], "income": money(row["income"]),
                           "expenses": money(row["expense"]), "net": money(row["income"] - row["expense"])}
                          for m, row in monthly.items()]}
    return patterns, observed, history


def forecast_events(schedule, patterns, observed, loan_categories, today, end):
    events, replacements, recurring = [], set(), set()
    later = defaultdict(lambda: ZERO)
    for row in schedule:
        if not row.get("active", True):
            continue
        due = date.fromisoformat(row["due_date"])
        first_due = due
        kind, name = row["kind"], key(row["category"])
        monthly = row["cadence"] == "monthly"
        if monthly:
            recurring.add((kind, name))
        anchor = row.get("anchor_day") or due.day
        while due <= end:
            replacements.add((due.replace(day=1), kind, name))
            events.append({"date": max(today, due), "due": due, "kind": kind, "amount": decimal(row["amount"]),
                           "category": row["category"], "label": row["label"], "priority": row["priority"],
                           "origin": "Scheduled", "confirmed": row["confirmed"] and due == first_due and due >= today,
                           "debt_id": row.get("debt_id")})
            if not monthly:
                break
            due = month_shift(due, 1, anchor)
        else:
            if not monthly and kind == "expense":
                later[row.get("debt_id")] += decimal(row["amount"])
    month = today.replace(day=1)
    while month <= end:
        for item in patterns:
            kind, name = item["kind"], item["name"]
            match = (month, kind, name)
            if match in replacements or (kind, name) in recurring or kind == "expense" and name in loan_categories:
                continue
            due = month_shift(month, 0, item["day"])
            amount = item["amount"] - observed[match]
            if amount > ZERO and (due >= today or kind == "expense") and due <= end:
                events.append({**item, "date": max(today, due), "due": due, "amount": amount,
                               "label": item["category"], "origin": "Historical estimate",
                               "confirmed": False, "debt_id": None})
        month = month_shift(month, 1)
    return sorted(events, key=lambda event: (event["date"], event["kind"] != "expense")), dict(later)


def locked_cash(hold, outstanding, later):
    obligations = outstanding.keys() | later.keys()
    return hold + sum((max(outstanding.get(k, ZERO), later.get(k, ZERO)) for k in obligations), ZERO)


def cash_path(events, debts, later, today, balance, hold, income_factor=Decimal(1), shock=ZERO):
    outstanding = debts.copy()
    protected_cash, expected_cash = balance - shock, balance - shock
    locked = locked_cash(hold, outstanding, later)
    low = protected_cash - locked
    confirmed, expected, expenses, essentials, discretionary = ZERO, ZERO, ZERO, ZERO, ZERO
    low_cash = protected_cash
    index = 0
    results = []
    for days in HORIZONS:
        while index < len(events) and events[index]["date"] <= today + timedelta(days=days):
            event = events[index]
            amount = event["amount"]
            if event["kind"] == "expense":
                expected_cash -= amount
                protected_cash -= amount
                expenses += amount
                if event["priority"] == "Essential":
                    essentials += amount
                elif event["priority"] == "Optional":
                    discretionary += amount
                debt_id = event["debt_id"]
                if debt_id in outstanding:
                    outstanding[debt_id] -= min(outstanding[debt_id], amount)
            elif event["confirmed"]:
                confirmed += amount * income_factor
                expected_cash += amount * income_factor
                protected_cash += amount * income_factor
            else:
                expected += amount * income_factor
                expected_cash += amount * income_factor
            locked = locked_cash(hold, outstanding, later)
            low = min(low, protected_cash - locked)
            low_cash = min(low_cash, protected_cash)
            index += 1
        results.append({"days": days, "confirmed_income": confirmed, "expected_income": expected,
                        "expenses": expenses, "essential_expenses": essentials, "optional_expenses": discretionary,
                        "confirmed_balance": protected_cash,
                        "expected_balance": expected_cash, "lowest_cash": low_cash,
                        "lowest_unlocked": low, "closing_unlocked": protected_cash - locked})
    return results


def assess_readiness(records, schedule, profile, as_of=None, *, shock=None, totals=None, savings_override=None):
    today = as_of or date.today()
    totals = totals if totals is not None else summarize(records, today)
    balance = decimal(totals["savings"]) if savings_override is None else decimal(savings_override)
    reserve = decimal(totals["reserve"])
    debts = {row.get("id", f"debt-{i}"): decimal(row["amount"]) for i, row in enumerate(records)
             if row["kind"] == "debt" and date.fromisoformat(row["entry_date"]) <= today}
    patterns, observed, history = analyze_history(records, today)
    loan_categories = {key(row["category"]) for row in schedule if row.get("debt_id") in debts}
    events, later = forecast_events(schedule, patterns, observed, loan_categories, today, today + timedelta(days=90))
    monthly_bills = [row for row in schedule if row.get("active", True) and row["kind"] == "expense"
                     and row["cadence"] == "monthly"]
    scheduled_categories = {key(row["category"]) for row in monthly_bills}
    recurring_essentials = sum((row["amount"] for row in patterns if row["kind"] == "expense"
                                and row["priority"] in ("Essential", "Unclassified")
                                and row["name"] not in loan_categories
                                and row["name"] not in scheduled_categories), ZERO)
    recurring_essentials += sum((decimal(entry["amount"]) for entry in monthly_bills
                                 if entry["priority"] == "Essential" and entry.get("debt_id") not in debts), ZERO)
    # Non-recurring essential history still informs coverage, without creating a future bill.
    realized = defaultdict(lambda: ZERO)
    month_keys = {row["month"] for row in history["months"]}
    for (month, kind, name), amount in observed.items():
        if (kind == "expense" and month.isoformat()[:7] in month_keys and name not in loan_categories
                and spending_class(name) != "Optional"):
            realized[month] += amount
    essential = max(recurring_essentials, median([realized[m] for m in sorted(realized)])
                    if realized else ZERO)
    target = (3 * essential).quantize(CENT, rounding=ROUND_HALF_UP)
    goal = decimal(totals.get("goal", 0)) if profile.get("protect_goal", False) else ZERO
    extra = decimal(profile.get("liquidity_buffer", 0))
    hold = max(reserve, target) + extra + goal
    projections = cash_path(events, debts, later, today, balance, hold)
    limit = projections[-1]["lowest_unlocked"]
    uncommitted = max(ZERO, limit)
    cap = totals.get("budget_cap")
    budget = uncommitted if cap is None else min(decimal(cap), uncommitted)
    reasons, questions = [], []
    if not any(row["kind"] == "opening" and date.fromisoformat(row["entry_date"]) <= today for row in records):
        questions.append("What is your opening cash savings balance and its date?")
    if not profile.get("planning_reviewed"):
        questions.append("Have you entered your upcoming bills, expected pay and outstanding obligations?")
    if not essential:
        questions.append("What are your typical essential costs? Add past expenses or a monthly essential bill.")
    horizon = profile.get("investment_months")
    if horizon is None:
        questions.append("How many months can you keep investment money set aside?")
    if reserve < target:
        reasons.append("The emergency earmark falls below the three-month planning target.")
    if projections[-1]["lowest_cash"] < ZERO:
        reasons.append("Confirmed income and cash cannot cover at least one upcoming payment on time.")
    elif limit <= ZERO:
        reasons.append("Protecting bills, debt and cash reserves leaves no uncommitted capital.")
    if history["income_stability"] != "Stable":
        reasons.append(f"Income history is {history['income_stability'].lower()}. Keep more cash accessible.")
    if history["median_monthly_surplus"] is not None and history["median_monthly_surplus"] <= 0:
        reasons.append("The typical completed month had no positive savings.")
    if horizon is not None and horizon < 6:
        reasons.append("The planned holding period is under six months.")
    if projections[-1]["expected_income"]:
        reasons.append("Expected income could be delayed or fail to arrive.")
    if not budget and uncommitted > ZERO:
        reasons.append("Your investment budget cap is zero.")
    postpone = bool(questions or reserve < target or limit <= ZERO or horizon is not None and horizon < 6
                    or not budget or history["median_monthly_surplus"] is not None
                    and history["median_monthly_surplus"] < 0)
    income_stress = cash_path(events, debts, later, today, balance, hold, Decimal(".75"))[-1]
    shock = essential if shock is None else decimal(shock)
    expense_stress = cash_path(events, debts, later, today, balance, hold, shock=shock)[-1]
    stress_room = max(ZERO, min(income_stress["lowest_unlocked"], expense_stress["lowest_unlocked"]))
    if stress_room < budget:
        reasons.append("A drop in income or an unexpected bill reduces the cash you can commit.")
    if not stress_room and budget:
        postpone = True
    risk_cap = RISK_CAP.get(profile.get("risk"), Decimal(".30"))
    if (history["income_stability"] != "Stable" or history["median_monthly_surplus"] is not None
            and history["median_monthly_surplus"] <= 0):
        risk_cap = min(risk_cap, Decimal(".15"))
    if horizon is not None and horizon < 24:
        risk_cap = min(risk_cap, Decimal(".30"))
    amounts = {name: ZERO if postpone else min(budget * min(rate, risk_cap), stress_room).quantize(CENT, rounding=ROUND_DOWN)
               for name, rate in RATES.items()}
    reasons.append("Each allocation retains part of your uncommitted cash for timing changes and surprises.")
    roadmap = []
    last = balance - locked_cash(hold, debts, later)
    for period in projections:
        close = period["closing_unlocked"]
        roadmap.append({"days": period["days"], "change_in_free_cash": money(close - last),
                        "free_cash_after_protection": money(close),
                        "reserve_shortfall": money(max(ZERO, -close))})
        last = close
    return {
        "as_of": today.isoformat(),
        "status": "Postpone investing" if postpone else "Consider a limited allocation",
        "questions": questions, "reasons": reasons, "history": history, "assumptions": list(ASSUMPTIONS),
        "investment_months": horizon, "protected_goal": money(goal), "liquidity_buffer": money(extra),
        "reserve_coverage_months": round(float(reserve / essential), 1) if essential else None,
        "reserve": money(reserve), "reserve_target": money(target), "typical_essential_cost": money(essential),
        "reserve_top_up": money(max(ZERO, target - reserve)),
        "outstanding_obligations": money(sum(debts.values(), ZERO)), "later_scheduled_needs": money(sum(later.values(), ZERO)),
        "uncommitted_capital": money(uncommitted), "capped_budget": money(budget),
        "cash_to_keep": money(max(ZERO, balance - uncommitted)),
        "allocations": {name: {"amount": money(amount), "cash_retained": money(balance - amount),
                                "loss_at_30_percent": money(amount * Decimal(".30")),
                                "investment_after_loss": money(amount * Decimal(".70")),
                                "lowest_stressed_cash_margin": money(
                                    min(income_stress["lowest_unlocked"], expense_stress["lowest_unlocked"]) - amount)}
                        for name, amount in amounts.items()},
        "stress": {"income_reduction_pct": 25, "income_stress_lowest_free_cash": money(income_stress["lowest_unlocked"]),
                   "unexpected_expense": money(shock),
                   "expense_stress_lowest_free_cash": money(expense_stress["lowest_unlocked"]),
                   "investment_loss_pct": 30},
        "forecast": [{k: money(v) if isinstance(v, Decimal) else v for k, v in row.items()} for row in projections],
        "needs": [{"due": e["due"].isoformat(), "amount": money(e["amount"]), "category": e["category"],
                   "label": e["label"], "priority": e["priority"], "origin": e["origin"]}
                  for e in events if e["kind"] == "expense"],
        "roadmap": roadmap,
    }

