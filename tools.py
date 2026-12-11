"""An allowlist of typed functions. Authenticated data arrives through a closure."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from business import calculate_business_profit, calculate_investment_scenarios, compare_opportunities

Money = Annotated[float, Field(ge=0, le=1e12, allow_inf_nan=False)]
Fee = Annotated[float, Field(ge=0, le=100)]
Change = Annotated[float, Field(ge=-100, le=10000)]
Symbol = Annotated[str, Field(pattern=r"^[A-Za-z0-9^][A-Za-z0-9.^=\-]{0,19}$")]
Query = Annotated[str, Field(min_length=2, max_length=180)]
Label = Annotated[str, Field(min_length=1, max_length=180)]


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Asset(Empty):
    symbol: Symbol


class History(Asset):
    period: Literal["1mo", "3mo", "6mo", "1y"] = "6mo"


class Search(Empty):
    query: Query


class Investment(Empty):
    amount: Money
    pessimistic_pct: Change
    moderate_pct: Change
    optimistic_pct: Change
    entry_fee_pct: Fee = 0
    exit_fee_pct: Fee = 0
    holding_months: Annotated[int, Field(ge=1, le=120)] = 12


class Business(Empty):
    initial_capital: Money
    purchase_price: Money
    selling_price: Money
    daily_sales: Money
    operating_days: Annotated[int, Field(ge=1, le=31)]
    rent: Money = 0
    electricity: Money = 0
    employees: Money = 0
    transportation: Money = 0
    other: Money = 0


class Opportunity(Empty):
    name: Label
    required_capital: Money


class Comparison(Empty):
    opportunities: Annotated[list[Opportunity], Field(min_length=2, max_length=5)]
    hypothetical_savings: Money | None = None


class Readiness(Empty):
    required_capital: Money | None = None
    opportunity_risk: Literal["low", "moderate", "high", "unknown"] = "unknown"
    liquidity: Literal["liquid", "limited", "illiquid", "unknown"] = "unknown"
    minimum_holding_months: Annotated[int, Field(ge=1, le=120)] | None = None


REGISTRY = {
    "get_user_finances": (Empty, "Get account finance summary, goal, currency, location and risk preference."),
    "calculate_available_capital": (Empty, "Get protected cash, uncommitted capital, readiness, and the allocation ceiling."),
    "get_financial_readiness": (Readiness, "Get the deterministic forecast, savings roadmap and stress tests. "
                                            "Call with no arguments first. After researching an opportunity, "
                                            "supply sourced or user-provided capital requirements and risk, liquidity "
                                            "and holding-period assessments. Leave unknown inputs unknown."),
    "get_market_price": (Asset, "Get latest available market close with timestamp. Use GC=F for gold futures, "
                                "PKR=X for USD/PKR, BTC-USD or ETH-USD for cryptocurrency."),
    "get_historical_prices": (History, "Get historical price performance and recent observations."),
    "calculate_market_volatility": (History, "Calculate annualized historical close-to-close volatility."),
    "search_financial_news": (Search, "Find genuine recent relevant financial headlines. Use short keywords."),
    "search_knowledge_base": (Search, "Retrieve cited passages from the public financial and business document index."),
    "calculate_investment_scenarios": (Investment, "Calculate net outcomes for hypothetical returns after entry and exit fees."),
    "calculate_business_profit": (Business, "Calculate sales scenarios, monthly profit, break-even and payback. "
                                           "All costs and sales inputs are assumptions."),
    "compare_opportunities": (Comparison, "Compare required capital with the account's available capital. "
                                         "Each opportunity must contain just name and required_capital. Discuss risk, "
                                         "income, costs, liquidity and time separately in the report. "
                                         "Use one account currency. Supply hypothetical_savings only when the user "
                                         "explicitly provides a different savings amount for comparison."),
}


def catalog():
    return [{"type": "function", "function": {
        "name": name, "description": description, "parameters": schema.model_json_schema()
    }} for name, (schema, description) in REGISTRY.items()]


class ResearchTools:
    def __init__(self, summary, profile, history, news, retrieve, *, readiness=None, scenario_readiness=None):
        self.summary = summary
        self.profile = profile
        self.history = history
        self.news = news
        self.retrieve = retrieve
        self.readiness = readiness
        self.scenario_readiness = scenario_readiness

    def allocation_ceiling(self, readiness):
        return max(row["amount"] for row in readiness["allocations"].values())

    def execute(self, name, raw_arguments):
        if name not in REGISTRY or len(raw_arguments) > 10000:
            raise ValueError("Unknown tool or oversized input.")
        try:
            args = REGISTRY[name][0].model_validate_json(raw_arguments).model_dump()
        except ValidationError as exc:
            fields = ", ".join(".".join(map(str, item["loc"])) for item in exc.errors())
            raise ValueError(f"Invalid arguments: {fields or 'expected a JSON object'}.") from exc
        result, sources = self.dispatch(name, args)
        return args, result, sources

    def dispatch(self, name, args):
        if name == "get_user_finances":
            profile = {key: self.profile.get(key) for key in ("country", "city", "currency", "goal", "risk")}
            profile["currency"] = profile["currency"] or "PKR"
            fields = ("income", "expense", "surplus", "savings", "reserve", "debt", "available_capital")
            result = {**{k: self.summary[k] for k in fields}, **profile}
            if self.readiness is not None:
                result["available_capital"] = self.allocation_ceiling(self.readiness)
                result["readiness"] = self.readiness["status"]
            return result, []
        if name == "calculate_available_capital":
            if self.readiness is not None:
                return {"available_capital": self.allocation_ceiling(self.readiness),
                        "uncommitted_capital": self.readiness["uncommitted_capital"],
                        "cash_to_keep": self.readiness["cash_to_keep"], "status": self.readiness["status"],
                        "reasons": self.readiness["reasons"], "questions": self.readiness["questions"],
                        "currency": self.profile.get("currency", "PKR")}, []
            return {"available_capital": self.summary["available_capital"],
                    "savings": self.summary["savings"], "reserve": self.summary["reserve"],
                    "obligations": self.summary["debt"], "currency": self.profile.get("currency", "PKR")}, []
        if name == "get_financial_readiness":
            if self.readiness is None:
                raise RuntimeError("A current account cash-flow forecast is unavailable.")
            currency = self.profile.get("currency", "PKR")
            if any(value is not None and value != "unknown" for value in args.values()):
                return {"currency": currency, "account_status": self.readiness["status"],
                        "opportunity": assess_opportunity(self.readiness, self.profile, **args)}, []
            fields = ("as_of", "status", "questions", "reasons", "forecast", "stress", "roadmap", "allocations",
                      "reserve_coverage_months", "uncommitted_capital", "cash_to_keep",
                      "investment_months", "protected_goal", "reserve_top_up", "assumptions")
            result = {k: self.readiness[k] for k in fields}
            result["currency"] = currency
            result["income_stability"] = self.readiness["history"]["income_stability"]
            result["upcoming_needs"] = [{k: item[k] for k in ("due", "amount", "priority", "origin")}
                                        for item in self.readiness["needs"][:12]]
            return result, []
        if name in ("get_market_price", "get_historical_prices", "calculate_market_volatility"):
            from market import statistics
            history = self.history(args["symbol"], args.get("period", "6mo"))
            stats = statistics(history)
            if name == "get_historical_prices":
                stats["recent_observations"] = history["rows"][-12:]
                stats["first_observation"] = history["rows"][0]
            return stats, [{"title": history["source"], "url": history["url"]}]
        if name in ("search_financial_news", "search_knowledge_base"):
            rows = self.news(args["query"]) if name == "search_financial_news" else self.retrieve(args["query"])
            if not rows:
                raise RuntimeError("No relevant results were available for this query.")
            return rows, [{key: row[key] for key in ("title", "url", "page", "publisher", "origin") if key in row}
                          for row in rows]
        if name == "calculate_investment_scenarios":
            result = calculate_investment_scenarios(**args)
            if self.readiness is not None:
                result["hypothetical_exceeds_account_allocation_ceiling"] = (
                    args["amount"] > self.allocation_ceiling(self.readiness)
                )
            return result, []
        if name == "calculate_business_profit":
            return calculate_business_profit(**args), []
        capital = self.allocation_ceiling(self.readiness) if self.readiness is not None else self.summary["available_capital"]
        result = {
            "account_available_capital": capital, "currency": self.profile.get("currency", "PKR"),
            "account_comparison": compare_opportunities(capital, args["opportunities"]),
        }
        if args["hypothetical_savings"] is not None:
            if self.scenario_readiness is not None:
                scenario = self.scenario_readiness(args["hypothetical_savings"])
                result["hypothetical_uncommitted_capital"] = scenario["uncommitted_capital"]
                result["hypothetical_allocation_ceiling"] = self.allocation_ceiling(scenario)
                result["hypothetical_comparison"] = compare_opportunities(
                    result["hypothetical_allocation_ceiling"], args["opportunities"])
                return result, []
            if self.readiness is not None:
                result["hypothetical_unavailable"] = "A cash-flow forecast for the hypothetical balance is unavailable."
                return result, []
            scenario_capital = max(0, args["hypothetical_savings"] - self.summary["reserve"] - self.summary["debt"])
            cap = self.summary["budget_cap"]
            if cap is not None:
                scenario_capital = min(scenario_capital, cap)
            result["hypothetical_available_capital"] = round(scenario_capital, 2)
            result["hypothetical_comparison"] = compare_opportunities(scenario_capital, args["opportunities"])
        return result, []


def assess_opportunity(readiness, profile, required_capital, opportunity_risk, liquidity, minimum_holding_months):
    maximum = max(item["amount"] for item in readiness["allocations"].values())
    notes = []
    if required_capital is None:
        notes.append("Confirm the required capital, including fees or working capital.")
    if opportunity_risk == "unknown" or liquidity == "unknown":
        notes.append("Verify the opportunity's risk and access to cash before committing.")
    horizon = readiness["investment_months"] or 0
    if minimum_holding_months and minimum_holding_months > horizon:
        notes.append("The planned horizon is shorter than the opportunity's holding period.")
    levels = {"low": 0, "moderate": 1, "high": 2}
    if levels.get(opportunity_risk, 0) > levels.get(profile.get("risk", "Moderate").lower(), 1):
        notes.append("The opportunity's risk exceeds the stated tolerance.")
    if opportunity_risk == "high" and horizon < 24:
        notes.append("This higher-risk opportunity needs a longer planning horizon.")
    if liquidity in ("limited", "illiquid"):
        maximum = min(maximum, readiness["allocations"]["Conservative"]["amount"])
        if horizon < 24:
            notes.append("An illiquid or limited-liquidity opportunity ties up cash beyond a short horizon.")
    if required_capital is not None and required_capital > maximum:
        notes.append("Required capital exceeds the opportunity's allocation ceiling.")
    return {"allocation_ceiling": maximum if not notes else 0, "required_capital": required_capital,
            "status": "Postpone or verify details" if notes or not maximum else "Within planning limits",
            "reasons": notes or (readiness["reasons"] if not maximum else [])}

