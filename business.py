from math import ceil

OPPORTUNITIES = (
    "Milk shop", "Fruit shop", "Vegetable shop", "Grocery shop", "Sneaker reselling",
    "Cotton trading", "Clothing business", "Mobile accessories", "Online reselling",
    "Small retail business",
)


def calculate_business_profit(initial_capital, purchase_price, selling_price, daily_sales,
                              operating_days, rent=0, electricity=0, employees=0,
                              transportation=0, other=0):
    fixed = rent + electricity + employees + transportation + other
    margin = selling_price - purchase_price
    scenarios = {}
    for name, factor in (("low", 0.7), ("base", 1), ("high", 1.3)):
        units = daily_sales * operating_days * factor
        revenue = units * selling_price
        variable = units * purchase_price
        profit = revenue - variable - fixed
        scenarios[name] = {
            "monthly_units": round(units, 2), "monthly_revenue": round(revenue, 2),
            "variable_cost": round(variable, 2), "monthly_profit": round(profit, 2),
            "recovery_months": round(initial_capital / profit, 2) if profit > 0 else None,
        }
    return {"fixed_cost": round(fixed, 2), "unit_margin": round(margin, 2),
            "break_even_units_per_month": ceil(fixed / margin) if margin > 0 else None,
            "scenarios": scenarios}


def calculate_investment_scenarios(amount, pessimistic_pct, moderate_pct, optimistic_pct,
                                   entry_fee_pct=0, exit_fee_pct=0, holding_months=12):
    if not -100 <= pessimistic_pct <= moderate_pct <= optimistic_pct:
        raise ValueError("Returns must be ordered and at least -100%.")
    if amount < 0 or not all(0 <= fee <= 100 for fee in (entry_fee_pct, exit_fee_pct)):
        raise ValueError("Capital and fee rates must be nonnegative. Fees are capped at 100%.")
    invested = amount * (1 - entry_fee_pct / 100)
    scenarios = {}
    for name, change in (("pessimistic", pessimistic_pct), ("moderate", moderate_pct),
                         ("optimistic", optimistic_pct)):
        value = invested * (1 + change / 100) * (1 - exit_fee_pct / 100)
        scenarios[name] = {"change_pct": change, "net_value": round(value, 2),
                           "profit_loss": round(value - amount, 2)}
    return {"holding_months": holding_months, "entry_cost": round(amount - invested, 2),
            "scenarios": scenarios}


def compare_opportunities(available_capital, opportunities):
    return [{
        **item, "affordable": item["required_capital"] <= available_capital,
        "capital_remaining": round(available_capital - item["required_capital"], 2),
    } for item in opportunities]

