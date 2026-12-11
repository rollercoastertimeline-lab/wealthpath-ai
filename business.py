from decimal import Decimal
from math import ceil

OPPORTUNITIES = (
    "Milk shop", "Fruit shop", "Vegetable shop", "Grocery shop", "Sneaker reselling",
    "Cotton trading", "Clothing business", "Mobile accessories", "Online reselling",
    "Small retail business",
)


def number(value):
    return float(round(value, 2))


def annual_to_daily(annual_quantity, days_per_year=365):
    if not 1 <= days_per_year <= 366 or annual_quantity < 0:
        raise ValueError("Use a nonnegative annual quantity and specify the calendar or operating days.")
    return number(Decimal(str(annual_quantity)) / days_per_year)


def calculate_business_profit(initial_capital, purchase_price, selling_price, daily_sales,
                              operating_days, rent=0, electricity=0, employees=0,
                              transportation=0, other=0):
    initial_capital, purchase_price, selling_price, daily_sales = (
        Decimal(str(value)) for value in (initial_capital, purchase_price, selling_price, daily_sales)
    )
    fixed = sum(Decimal(str(value)) for value in (rent, electricity, employees, transportation, other))
    margin = selling_price - purchase_price
    scenarios = {}
    for name, factor in (("low", "0.7"), ("base", "1"), ("high", "1.3")):
        units = daily_sales * operating_days * Decimal(factor)
        revenue = units * selling_price
        variable = units * purchase_price
        profit = revenue - variable - fixed
        scenarios[name] = {
            "monthly_units": number(units), "monthly_revenue": number(revenue),
            "variable_cost": number(variable), "monthly_profit": number(profit),
            "recovery_months": number(initial_capital / profit) if profit > 0 else None,
        }
    return {"fixed_cost": number(fixed), "unit_margin": number(margin),
            "break_even_units_per_month": ceil(fixed / margin) if margin > 0 else None,
            "scenarios": scenarios}


def calculate_investment_scenarios(amount, pessimistic_pct, moderate_pct, optimistic_pct,
                                   entry_fee_pct=0, exit_fee_pct=0, holding_months=12):
    if not -100 <= pessimistic_pct <= moderate_pct <= optimistic_pct:
        raise ValueError("Returns must be ordered and at least -100%.")
    if amount < 0 or not all(0 <= fee <= 100 for fee in (entry_fee_pct, exit_fee_pct)):
        raise ValueError("Capital and fee rates must be nonnegative. Fees are capped at 100%.")
    amount, entry_fee_pct, exit_fee_pct = (Decimal(str(value)) for value in (amount, entry_fee_pct, exit_fee_pct))
    invested = amount * (1 - entry_fee_pct / 100)
    scenarios = {}
    for name, change in (("pessimistic", pessimistic_pct), ("moderate", moderate_pct),
                         ("optimistic", optimistic_pct)):
        value = invested * (1 + Decimal(str(change)) / 100) * (1 - exit_fee_pct / 100)
        scenarios[name] = {"change_pct": change, "net_value": number(value),
                           "profit_loss": number(value - amount)}
    return {"holding_months": holding_months, "entry_cost": number(amount - invested),
            "scenarios": scenarios}


def compare_opportunities(available_capital, opportunities):
    balance = Decimal(str(available_capital))
    return [{
        **item,
        "affordable": available_capital > 0 and item["required_capital"] <= available_capital,
        "capital_remaining": number(balance - Decimal(str(item["required_capital"]))),
    } for item in opportunities]

