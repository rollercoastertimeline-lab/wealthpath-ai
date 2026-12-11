from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace as Obj
import unittest

import httpx
from groq import RateLimitError

from agent import run_agent
from business import annual_to_daily, calculate_business_profit
from finance import summarize
from market import GOLD_SPEC, convert_money, instrument, quote_quantity, statistics
from report import render_report
from tools import ResearchTools

TODAY = datetime.now(timezone.utc).date()
ZERO_CEILING = {"status": "Postpone investing", "allocations": {"Conservative": {"amount": 0}},
                "questions": ["What bills are due?"], "reasons": []}


def data(symbol, currency, price, day=TODAY):
    return {"symbol": symbol, "currency": currency, "source": "Yahoo Finance",
            "url": f"https://finance.yahoo.com/quote/{symbol}/history/",
            "rows": [{"date": day.isoformat(), "close": price, "volume": None}]}


def history(symbol, period):
    fixtures = {
        "GC=F": ("USD", 2450), "PKR=X": ("PKR", 280), "GLD": ("USD", 225),
        "BTC-USD": ("USD", 50000), "AAPL": ("USD", 200), "CL=F": ("USD", 70), "^GSPC": ("USD", 6000),
    }
    return data(symbol, *fixtures[symbol])


def run_fixture(calls, final_text="", readiness=ZERO_CEILING, provider=history, retrieve=None):
    queue = iter(calls)

    def complete(**options):
        item = next(queue, None)
        if item is None:
            return Obj(choices=[Obj(message=Obj(tool_calls=None, content=final_text))])
        name, args = item
        call = Obj(id=name, function=Obj(name=name, arguments=json.dumps(args)))
        return Obj(choices=[Obj(message=Obj(tool_calls=[call], content=None))])

    client = Obj(chat=Obj(completions=Obj(create=complete)))
    research = ResearchTools(summarize([]), {"currency": "PKR"}, provider, None, retrieve,
                             readiness=readiness)
    return run_agent(client, "mock", "Compare gold and a milk shop", research)


class FinancialAccuracy(unittest.TestCase):
    def test_gold_is_usd_per_troy_ounce_and_notional_is_for_100_ounces(self):
        stats = statistics(history("GC=F", "6mo"))
        self.assertEqual((stats["currency"], stats["quote_unit"], stats["price"]), ("USD", "troy ounce", 2450))
        self.assertEqual(stats["contract_troy_ounces"], 100)
        self.assertEqual(stats["notional_usd"], "245000.00")
        noisy = statistics(data("GC=F", "USD", 2450.39990234375))
        self.assertEqual((noisy["price"], noisy["notional_usd"]), (2450.4, "245040.00"))
        with self.assertRaises(ValueError):
            statistics(data("GC=F", "PKR", 2450))

    def test_fx_conversion_uses_observed_rate_and_rejects_stale_or_wrong_currency(self):
        value = convert_money(2450, "USD", "PKR", history)
        self.assertEqual(value["converted"], "686000.00")
        self.assertEqual(value["fx"]["timestamp"], TODAY.isoformat())
        self.assertEqual(value["fx"]["source"], "Yahoo Finance")
        self.assertEqual(convert_money(28000, "PKR", "USD", history)["converted"], "100.00")
        for quote in (data("PKR=X", "USD", 280), data("PKR=X", "PKR", 1, TODAY - timedelta(days=8)),
                      data("EURPKR=X", "PKR", 280), data("PKR=X", "PKR", 0)):
            with self.subTest(quote=quote), self.assertRaises(ValueError):
                convert_money(2450, "USD", "PKR", lambda *args: quote)

    def test_other_assets_use_real_units_and_benchmark_quantity_is_forbidden(self):
        for symbol, unit, quantity in (("GLD", "share", "4.00000000"), ("AAPL", "share", "4.50000000"),
                                       ("BTC-USD", "BTC", "0.01800000")):
            with self.subTest(symbol=symbol):
                result = quote_quantity(252000, "PKR", history(symbol, "1mo"), history)
                self.assertEqual((result["unit"], result["quantity"]), (unit, quantity))
        self.assertEqual(instrument("CL=F")[1], "barrel")
        self.assertEqual(instrument("PKR=X")[1], "USD")
        for symbol in ("CL=F", "GC=F", "^GSPC"):
            with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                quote_quantity(252000, "PKR", history(symbol, "1mo"), history)

    def test_production_and_decimal_scenario_recalculate(self):
        self.assertEqual(annual_to_daily(360000, 365), 986.30)
        self.assertEqual(annual_to_daily(360000, 300), 1200)
        with self.assertRaises(ValueError):
            annual_to_daily(360000, 0)
        result = calculate_business_profit(0, 0.2, 0.3, 10, 30, rent=1)
        self.assertEqual(result["break_even_units_per_month"], 10)
        self.assertEqual(result["scenarios"]["base"]["monthly_profit"], 29)

    def test_report_blocks_invented_numbers_citations_and_immediate_recommendation(self):
        source = {"title": "SMEDA — Dairy Shop (2023)", "page": 8, "origin": "Original document",
                  "url": "https://example.org/study.pdf#page=8", "text": "The study modeled 360,000 litres per year."}
        report = run_fixture([
            ("get_market_price", {"symbol": "GC=F"}),
            ("calculate_daily_production", {"annual_quantity": 360000, "days_per_year": 365, "unit": "litres"}),
            ("search_knowledge_base", {"query": "dairy"}),
            ("compare_opportunities", {"opportunities": [{"name": "Gold", "required_capital": 0},
                                                            {"name": "Milk shop", "required_capital": 10}],
                                       "hypothetical_savings": 50000}),
        ], "Invest immediately. Gold costs PKR 2,450, the shop produces 8,888 litres daily [S77].",
           retrieve=lambda _: [source])
        text = report["text"]
        for expected in ("2,450 USD per troy ounce", "245,000 USD", "686,000 PKR per troy ounce",
                         "986.3 litres per day", "allocation ceiling is PKR 0", "Hypothetical future savings",
                         "remain unknown", "Historical SMEDA", "360,000 litres per year",
                         "Physical gold", "Gold ETF", "Leveraged gold futures", "page 8"):
            self.assertIn(expected, text)
        for false_claim in ("8,888", "Invest immediately", "[S77]", "fits the ceiling"):
            self.assertNotIn(false_claim, text)
        self.assertTrue(any(item == GOLD_SPEC for item in report["sources"].values()))

    def test_missing_fx_keeps_usd_and_does_not_show_fake_rate(self):
        def no_fx(symbol, period):
            if symbol == "PKR=X":
                raise RuntimeError("No data")
            return history(symbol, period)

        report = run_fixture([("get_market_price", {"symbol": "GC=F"})],
                             "USD and PKR are equal", provider=no_fx)
        self.assertIn("verified exchange rate was unavailable", report["text"])
        self.assertNotIn("Converted benchmark", report["text"])
        self.assertNotIn("are equal", report["text"])

    def test_corrupt_arithmetic_and_conflicting_quotes_are_withheld(self):
        report = run_fixture([("get_market_price", {"symbol": "GC=F"}),
                              ("get_historical_prices", {"symbol": "GC=F"}),
                              ("calculate_daily_production", {"annual_quantity": 360000})])
        report["evidence"][1]["result"]["price"] = 3000
        report["evidence"][2]["result"]["daily_quantity"] = 1100
        text = render_report(report["prompt"], report["evidence"], report["sources"], readiness=ZERO_CEILING)
        self.assertIn("Conflicting market observations", text)
        self.assertIn("could not be reconciled", text)
        self.assertNotIn("3,000 USD", text)
        self.assertNotIn("1,100 litres", text)
        self.assertNotIn("2,450 USD", text)

    def test_forged_citation_and_fx_with_wrong_source_are_withheld(self):
        report = run_fixture([("get_market_price", {"symbol": "GC=F"})])
        market = report["evidence"][0]["result"]
        market["conversion"]["fx"]["url"] = market["market_source_url"]
        market["conversion"]["fx"]["provider_rate"] = "1"
        text = render_report(report["prompt"], report["evidence"], report["sources"], readiness=ZERO_CEILING)
        self.assertIn("conversion did not pass validation", text)
        self.assertNotIn("686,000", text)

    def test_missing_business_costs_are_labeled_and_zero_cap_never_affords_zero_cost(self):
        report = run_fixture([("calculate_business_profit", {
            "initial_capital": 1000, "daily_sales": 10, "purchase_price": 5, "selling_price": 10, "operating_days": 30,
        }), ("compare_opportunities", {"opportunities": [{"name": "Gold", "required_capital": 0},
                                                          {"name": "Milk shop", "required_capital": 1000}]})])
        self.assertIn("Costs missing from this illustration: rent", report["text"])
        self.assertFalse(report["evidence"][-1]["result"]["account_comparison"][0]["affordable"])

    def test_foreign_comparison_costs_cannot_be_deducted_from_ledger_balance(self):
        readiness = {"status": "Consider a limited allocation",
                     "allocations": {"Conservative": {"amount": 5000}}}
        report = run_fixture([("compare_opportunities", {"currency": "USD", "opportunities": [
            {"name": "ETF", "required_capital": 20}, {"name": "Milk shop", "required_capital": 1000},
        ]})], readiness=readiness)
        comparison = report["evidence"][0]["result"]
        self.assertFalse(comparison["currencies_comparable"])
        self.assertIsNone(comparison["account_comparison"][0]["capital_remaining"])
        self.assertIn("20 USD", report["text"])
        self.assertNotIn("20 PKR", report["text"])
        self.assertNotIn("fits the ceiling", report["text"])

    def test_rate_limit_keeps_verified_results_with_partial_status(self):
        def complete(**options):
            if options["messages"][-1]["role"] == "tool":
                response = httpx.Response(429, request=httpx.Request("POST", "https://example.org"))
                raise RateLimitError("Try again in 41s", response=response, body=None)
            call = Obj(id="quote", function=Obj(name="get_market_price", arguments='{"symbol":"GC=F"}'))
            return Obj(choices=[Obj(message=Obj(tool_calls=[call], content=None))])

        client = Obj(chat=Obj(completions=Obj(create=complete)))
        tools = ResearchTools(summarize([]), {"currency": "PKR"}, history, None, None, readiness=ZERO_CEILING)
        report = run_agent(client, "mock", "Compare gold options", tools)
        self.assertEqual(report["status"], "Partial")
        self.assertTrue(report["research_interrupted"])
        self.assertIn("2,450 USD per troy ounce", report["text"])
        self.assertIn("allocation ceiling is PKR 0", report["text"])


if __name__ == "__main__":
    unittest.main()

