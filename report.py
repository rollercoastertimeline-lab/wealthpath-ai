"""Render research reports from validated tool evidence, never from model-written claims."""
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP
from html import escape
import re

from business import annual_to_daily, calculate_business_profit, calculate_investment_scenarios
from market import GOLD_ETF, GOLD_SPEC, OIL_SPEC, instrument, matches_fx_source, risk_notes

MARKET_TOOLS = {"get_market_price", "get_historical_prices", "calculate_market_volatility"}


def literal(value, limit=350):
    text = " ".join(str(value).split())[:limit]
    return re.sub(r"([\\`*_\[\]~|$!])", r"\\\1", escape(text, quote=False))


def dec(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("Non-finite evidence value.")
    return result


def fmt(value):
    return f"{dec(value):,.8f}".rstrip("0").rstrip(".")


def cite(sources, url, permitted=None):
    return next((f"[{sid}]" for sid, source in sources.items()
                 if source["url"] == url and (permitted is None or sid in permitted)), "")


def valid_fx(conversion, sources, ids):
    base, quote = conversion["base"], conversion["quote"]
    amount = dec(conversion["amount"])
    fx = conversion["fx"]
    if base == quote:
        if fx is not None:
            raise ValueError("An equal-currency calculation must not use FX.")
        return "", ""
    if not fx or (fx["base"], fx["quote"]) != (base, quote):
        raise ValueError("Conversion has no matching FX observation.")
    datetime.fromisoformat(fx["timestamp"])
    inverse = (base, quote) == ("PKR", "USD")
    expected_symbol = "PKR=X" if {base, quote} == {"USD", "PKR"} else f"{base}{quote}=X"
    provider_rate = dec(fx["provider_rate"])
    if (provider_rate <= 0 or fx["provider_symbol"] != expected_symbol or fx["inverted"] != inverse
            or not matches_fx_source(fx["source"], fx["url"], expected_symbol)):
        raise ValueError("Exchange-rate pair or observation conflicts with the calculation.")
    rate = 1 / provider_rate if inverse else provider_rate
    if dec(fx["rate"]) != rate:
        raise ValueError("Exchange-rate arithmetic is inconsistent.")
    citation = cite(sources, fx["url"], ids)
    if not citation or dec(conversion["converted"]) != (amount * rate).quantize(Decimal(".01"), rounding=ROUND_HALF_UP):
        raise ValueError("FX result has inconsistent arithmetic or missing evidence.")
    return citation, (f"FX reference: {fmt(rate)} {quote} per {base}, provider observation "
                      f"{literal(fx['timestamp'])} via {literal(fx['source'])} {citation}. "
                      "Provider reference rates can differ from executable rates.")


def add_gold_sources(prompt, evidence, sources):
    gold = re.search(r"\b(?:gold|gld|iau|gldm)\b", prompt, re.I) or any(
        isinstance(item.get("result"), dict) and item["result"].get("symbol") == "GC=F" for item in evidence)
    if gold:
        for source in (GOLD_SPEC, GOLD_ETF):
            if not cite(sources, source["url"]):
                sources[f"S{len(sources) + 1}"] = source
    return bool(gold)


def market_conflicts(evidence):
    observations, conflicts = {}, set()
    for item in evidence:
        result = item.get("result")
        if item.get("tool") not in MARKET_TOOLS or not isinstance(result, dict) or not result.get("market_source_url"):
            continue
        symbol = result.get("symbol")
        try:
            observed = (result["currency"], dec(result["price"]))
            identity = (symbol, result["timestamp"])
            if identity in observations and observed != observations[identity]:
                conflicts.add(symbol)
            observations[identity] = observed
        except (KeyError, ValueError, InvalidOperation):
            conflicts.add(symbol)
    return conflicts


def market_lines(result, sources):
    symbol = result["symbol"]
    kind, unit = instrument(symbol)
    ids = result["source_ids"]
    price_cite = cite(sources, result["market_source_url"], ids)
    price = dec(result["price"])
    currency = result["currency"]
    datetime.fromisoformat(result["timestamp"])
    if not price_cite or price <= 0 or not re.fullmatch("[A-Z]{3}", currency):
        raise ValueError("Market quote lacks valid price, currency or source.")
    label = f" per {unit}" if unit else " (provider quote)"
    lines = [f"- **{literal(symbol)} · {kind}:** {fmt(price)} {currency}{label}, observed "
             f"{literal(result['timestamp'])} {price_cite}. This provider observation may be delayed."]
    if symbol == "GC=F":
        spec = cite(sources, GOLD_SPEC["url"], ids)
        if currency != "USD" or not spec or result.get("quote_unit") != "troy ounce" or result.get("contract_troy_ounces") != 100 or dec(result["notional_usd"]) != (price * 100).quantize(Decimal(".01")):
            raise ValueError("Gold contract unit or notional conflicts with exchange specifications.")
        lines.append(f"  - The standard contract represents 100 troy ounces {spec}. "
                     f"Notional exposure: **{fmt(result['notional_usd'])} USD** {price_cite} {spec}. "
                     "Notional is the value of the exposure. Margin is broker- and exchange-dependent.")
    elif symbol == "CL=F":
        spec = cite(sources, OIL_SPEC["url"], ids)
        if currency != "USD" or not spec:
            raise ValueError("The WTI quote unit or currency could not be verified.")
        lines[0] += f" Contract quote unit: barrel {spec}."
    if result.get("conversion"):
        try:
            conversion = result["conversion"]
            if conversion["base"] != currency or dec(conversion["amount"]) != price:
                raise ValueError("The conversion input differs from the quoted price.")
            fx_cite, detail = valid_fx(conversion, sources, ids)
            lines.append(f"  - Converted benchmark: {fmt(conversion['converted'])} {conversion['quote']}{label} "
                         f"{price_cite} {fx_cite}. {detail}")
        except (KeyError, ValueError, InvalidOperation, TypeError):
            lines.append("  - The currency conversion did not pass validation. Use the original quote currency.")
    elif result.get("conversion_unavailable"):
        lines.append("  - A verified exchange rate was unavailable. The price remains in its original currency.")
    performance = []
    for field, label in (("daily_change_pct", "prior observation"), ("weekly_change_pct", "weekly"),
                         ("monthly_change_pct", "monthly"), ("annualized_volatility_pct", "annualized volatility")):
        if result.get(field) is not None:
            performance.append(f"{label} {fmt(result[field])}%")
    if performance:
        lines.append(f"  - Historical metrics: {', '.join(performance)} {price_cite}.")
    lines.append(f"  - {risk_notes(symbol)}")
    return lines


def calculated_lines(tool, args, result, sources):
    if tool == "calculate_daily_production":
        daily = annual_to_daily(args["annual_quantity"], args["days_per_year"])
        if result != {**args, "daily_quantity": daily}:
            raise ValueError("Production arithmetic is inconsistent.")
        unit = args["unit"]
        return [f"- **Illustrative production conversion:** {fmt(args['annual_quantity'])} {unit} per year ÷ "
                f"{args['days_per_year']} days = **{fmt(daily)} {unit} per day**. "
                "This calculation uses the entered volume and calendar or operating days."]
    if tool == "convert_currency":
        _, detail = valid_fx(result, sources, result.get("source_ids", []))
        if dec(result["amount"]) != dec(args["amount"]) or (result["base"], result["quote"]) != (args["base"], args["quote"]):
            raise ValueError("Conversion result differs from the inputs.")
        if not detail:
            if dec(result["converted"]) != dec(args["amount"]).quantize(Decimal(".01"), rounding=ROUND_HALF_UP):
                raise ValueError("Equal-currency amount was changed.")
            detail = "The input and output currencies are the same."
        return [f"- **Currency example:** {fmt(result['amount'])} {result['base']} → "
                f"{fmt(result['converted'])} {result['quote']}. {detail}"]
    if tool == "calculate_quote_quantity":
        ids = result.get("source_ids", [])
        price_cite = cite(sources, result["market_source_url"], ids)
        budget = result["budget"]
        price = dec(result["unit_price"])
        kind, unit = instrument(result["symbol"])
        if (not price_cite or price <= 0 or budget["base"] != args["currency"] or dec(budget["amount"]) != dec(args["amount"])
                or budget["quote"] != result["quote_currency"] or (kind, unit) != (result["instrument"], result["unit"])
                or kind in {"Gold futures benchmark", "Futures benchmark", "Market index"}
                or result["symbol"] != args["symbol"].upper()):
            raise ValueError("Quantity uses a mismatched or untradeable unit.")
        datetime.fromisoformat(result["timestamp"])
        fx_cite, detail = valid_fx(budget, sources, ids)
        ratio = dec(budget["fx"]["rate"]) if budget["fx"] else Decimal(1)
        if dec(result["quantity"]) != (dec(args["amount"]) * ratio / price).quantize(Decimal(".00000001"), rounding=ROUND_DOWN):
            raise ValueError("Quantity arithmetic is inconsistent.")
        return [f"- **Hypothetical quantity:** {fmt(result['quantity'])} {unit} at {fmt(price)} "
                f"{result['quote_currency']} per {unit}, quote observed {literal(result['timestamp'])} "
                f"{price_cite} {fx_cite}. Excludes costs, lot sizes and broker restrictions. {detail}"]
    if tool == "calculate_business_profit":
        expected = calculate_business_profit(**args)
        if expected != result:
            raise ValueError("Business scenario arithmetic is inconsistent.")
        lines = ["- **Hypothetical business model.** Verify today's supplier, lease, equipment, staffing, "
                 "utility and working-capital costs. Inputs in this model are assumptions."]
        inputs = ", ".join(f"{key.replace('_', ' ')} {fmt(value)}" for key, value in args.items())
        lines.append(f"  - Model inputs: {inputs}, in the scenario's monetary units where applicable.")
        missing = [key for key in ("rent", "electricity", "employees", "transportation", "other") if key not in args]
        if missing:
            lines.append(f"  - Costs missing from this illustration: {', '.join(missing)}. "
                         "The profit and break-even figures are incomplete until those costs are confirmed.")
        for name, row in expected["scenarios"].items():
            payback = f"{fmt(row['recovery_months'])} months" if row["recovery_months"] is not None else "unavailable"
            lines.append(f"  - {name.title()}: {fmt(row['monthly_units'])} units/month, "
                         f"revenue {fmt(row['monthly_revenue'])}, profit/loss {fmt(row['monthly_profit'])}, "
                         f"simple payback {payback}.")
        if expected["break_even_units_per_month"] is not None:
            lines.append(f"  - Break-even: {fmt(expected['break_even_units_per_month'])} units/month.")
        return lines
    if tool == "calculate_investment_scenarios":
        expected = calculate_investment_scenarios(**args)
        if any(result.get(key) != value for key, value in expected.items()):
            raise ValueError("Investment scenario arithmetic is inconsistent.")
        lines = [f"- **Hypothetical investment only:** {fmt(args['amount'])} over {expected['holding_months']} "
                 "months in the scenario's monetary units. This is separate from current affordability."]
        for name, row in expected["scenarios"].items():
            lines.append(f"  - {name.title()}: assumed move {fmt(row['change_pct'])}%, "
                         f"net value {fmt(row['net_value'])}, profit/loss {fmt(row['profit_loss'])}.")
        return lines
    return []


def render_report(prompt, evidence, sources, *, readiness=None, currency="PKR"):
    lines = ["### Financial readiness"]
    ceiling = None
    if readiness is None:
        lines.append("Current affordability is unverified. Confirm your budget, upcoming bills and readiness first.")
    else:
        ceiling = max([Decimal(0), *(dec(row["amount"]) for row in readiness["allocations"].values())])
        if readiness["status"] == "Postpone investing" or ceiling == 0:
            ceiling = Decimal(0)
            lines.append(f"**Postpone investing. The current allocation ceiling is {currency} 0.**")
        else:
            lines.append(f"**Current allocation ceiling: {currency} {fmt(ceiling)}.** "
                         "This is a planning limit. Confirm today's total costs and opportunity requirements.")
        lines.extend(f"- {literal(reason)}" for reason in readiness.get("reasons", []))
        lines.extend(f"- {literal(question)}" for question in readiness.get("questions", []))
        if readiness.get("cash_to_keep") is not None:
            lines.append(f"- Cash to keep available: {currency} {fmt(readiness['cash_to_keep'])}.")
        for period in readiness.get("forecast", []):
            lines.append(f"- At {period['days']} days: confirmed income {currency} {fmt(period['confirmed_income'])}, "
                         f"expected income {currency} {fmt(period['expected_income'])}, "
                         f"modeled expenses {currency} {fmt(period['expenses'])}.")
    lines.append("Upcoming expenses without amounts or due dates remain unknown. Confirm them before committing cash.")
    market, scenarios, research, gaps = [], [], [], []
    conflicts = market_conflicts(evidence)
    if conflicts:
        gaps.append("Conflicting market observations were withheld for " + ", ".join(literal(s) for s in sorted(conflicts)) + ".")
    seen = set()
    gold = bool(cite(sources, GOLD_SPEC["url"]))
    if gold:
        spec, etf = cite(sources, GOLD_SPEC["url"]), cite(sources, GOLD_ETF["url"])
        market.extend([
            "- **Physical gold:** Obtain a local dealer quote with weight, purity, currency and buyback spread. "
            "Budget for any storage and verification costs.",
            f"- **Gold ETF or trust:** Shares trade at their own price. Check broker access, fees and tracking. "
            f"GLD is one example {etf}.",
            f"- **Leveraged gold futures:** GC is a standardized, deliverable contract with margin and expiry "
            f"{spec}. A futures benchmark does not establish a retail bullion or ETF price.",
        ])
    for item in evidence:
        tool, args, result = item.get("tool"), item.get("arguments", {}), item.get("result")
        if isinstance(result, dict) and result.get("error"):
            gaps.append(f"{literal(tool.replace('_', ' '))} could not verify an input.")
            continue
        try:
            if tool in MARKET_TOOLS:
                identity = (result["symbol"], result["timestamp"])
                if identity not in seen and identity[0] not in conflicts:
                    market.extend(market_lines(result, sources))
                    seen.add(identity)
            elif tool in {"search_knowledge_base", "search_financial_news"}:
                for row in result:
                    sid = row["source_id"]
                    if sid in seen or not cite(sources, row["url"], (sid,)):
                        continue
                    if tool == "search_knowledge_base":
                        label = "Historical SMEDA case study" if "smeda" in row["title"].lower() else "Retrieved reference"
                        page = f", page {row['page']}" if row.get("page") else ""
                        basis = "source-linked summary" if row.get("origin") == "WealthPath source summary" else "source excerpt"
                        suffix = "…" if len(" ".join(row["text"].split())) > 350 else ""
                        research.append(f"- {label}, {basis}{page} [{sid}]: “{literal(row['text'])}{suffix}”")
                    else:
                        research.append(f"- Reported headline: “{literal(row['title'])}” "
                                        f"({literal(row.get('published') or 'date unavailable')}) [{sid}].")
                        if row.get("sentiment") in {"Positive", "Negative", "Neutral", "Mixed or uncertain"}:
                            research.append(f"  - Headline tone: {row['sentiment']}. It does not predict returns.")
                    seen.add(sid)
            elif tool == "compare_opportunities":
                input_currency = args.get("currency")
                scenarios.append("- **Capital inputs for comparison (unverified assumptions):** " + "; ".join(
                    f"{literal(row['name'], 80)}: {fmt(row['required_capital'])} {input_currency or '(currency unspecified)'}"
                    for row in args["opportunities"]) + ". These figures need current quotes and matching currencies.")
                if ceiling is not None and input_currency == currency:
                    for row in args["opportunities"]:
                        name = row["name"]
                        if re.search(r"\bfutures?\b|=F\b", name, re.I):
                            scenarios.append(f"  - {literal(name, 80)} needs separate margin, fees and loss limits. "
                                             "The quote and contract notional cannot establish affordability.")
                            continue
                        if name.strip().casefold() == "gold":
                            scenarios.append("  - Specify physical gold, an ETF or trust, or futures before comparing costs.")
                            continue
                        cost = dec(row["required_capital"])
                        fits = ceiling > 0 and 0 < cost <= ceiling
                        verdict = "fits the ceiling under these assumptions" if fits else "has no supported allocation today"
                        scenarios.append(f"  - {literal(name, 80)} {verdict}.")
                elif input_currency != currency:
                    scenarios.append("  - Current affordability is unavailable until all costs are stated in the ledger currency.")
                if args.get("hypothetical_savings") is not None:
                    scenarios.append(f"  - Hypothetical future savings: {fmt(args['hypothetical_savings'])} {currency}. "
                                     "This hypothetical does not change the current ceiling.")
                    if result.get("hypothetical_allocation_ceiling") is not None:
                        scenarios.append("  - Modeled allocation ceiling in that hypothetical: "
                                         f"{fmt(result['hypothetical_allocation_ceiling'])} {currency}.")
            else:
                scenarios.extend(calculated_lines(tool, args, result, sources))
        except (KeyError, ValueError, InvalidOperation, IndexError, TypeError, AttributeError):
            gaps.append(f"{literal(tool.replace('_', ' '))} was withheld because its figures or sources could not be reconciled.")
    if market:
        lines.extend(["### Market evidence and risks", *market])
    if scenarios:
        lines.extend(["### Calculations and hypothetical scenarios", *scenarios])
    if research:
        lines.extend(["### Sources and context", *research])
    if any("Historical SMEDA" in row for row in research):
        lines.append("SMEDA figures describe the study's historical scale and assumptions. Obtain current local quotes "
                     "and confirm actual demand, operating days and capacity before using them in a business plan.")
    lines.extend(["### Next steps"])
    if any(item.get("tool") == "calculate_business_profit" for item in evidence) or re.search(r"shop|business|dairy", prompt, re.I):
        lines.append("- Confirm demand and supplier terms, check premises, storage, permits, staffing and operating costs, "
                     "then test sales and break-even assumptions before a launch decision.")
    lines.append("- Review costs, liquidity and loss scenarios only after protecting upcoming obligations and cash reserves.")
    if gaps:
        lines.extend(["### Verification gaps", *(f"- {gap}" for gap in dict.fromkeys(gaps))])
    return "\n\n".join(lines)

