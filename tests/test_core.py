from datetime import date
import json
from types import SimpleNamespace as Obj
import unittest

import httpx
from groq import BadRequestError

from agent import complete, run_agent
from business import calculate_business_profit, calculate_investment_scenarios
from finance import summarize
from market import statistics
from news import search, sentiment
from rag import chunks
from tools import ResearchTools


def record(kind, amount, day, category="General"):
    return {"kind": kind, "amount": amount, "entry_date": day, "category": category}


class Calculations(unittest.TestCase):
    def test_opening_snapshot_monthly_cash_flow_and_cap(self):
        records = [record("opening", 1000, "2026-11-30"), record("income", 800, "2026-11-30"),
                   record("income", 200, "2026-12-01"), record("expense", 100, "2026-12-03", "Food"),
                   record("expense", 900, "2026-12-20"), record("reserve", 250, "2026-12-01"),
                   record("debt", 115, "2026-12-01"), record("capital", 600, "2026-12-01")]
        result = summarize(records, date(2026, 12, 10))
        self.assertEqual(result["savings"], 1100)
        self.assertEqual(result["surplus"], 100)
        self.assertEqual(result["available_capital"], 600)
        self.assertEqual(result["savings_rate"], 50)
        self.assertEqual(result["projected"], {"3": 1400, "6": 1700, "12": 2300})
        self.assertEqual(result["categories"], {"Food": 100})

    def test_no_opening_snapshot(self):
        totals = summarize([record("expense", 60, "2026-12-01")], date(2026, 12, 2))
        self.assertEqual(totals["savings"], -60)
        self.assertEqual(totals["available_capital"], 0)
        self.assertIsNone(totals["savings_rate"])

    def test_business_and_investment(self):
        result = calculate_business_profit(10000, 4, 6, 100, 25, rent=1000)
        self.assertEqual(result["break_even_units_per_month"], 500)
        self.assertEqual(result["scenarios"]["base"]["monthly_profit"], 4000)
        self.assertEqual(result["scenarios"]["base"]["recovery_months"], 2.5)
        loss = calculate_business_profit(10000, 7, 6, 100, 25, rent=1000)
        self.assertIsNone(loss["scenarios"]["base"]["recovery_months"])
        self.assertIsNone(loss["break_even_units_per_month"])
        investment = calculate_investment_scenarios(1000, -100, 0, 20, 1, 2)
        self.assertEqual(investment["scenarios"]["pessimistic"]["profit_loss"], -1000)
        self.assertEqual(investment["scenarios"]["moderate"]["net_value"], 970.2)
        with self.assertRaises(ValueError):
            calculate_investment_scenarios(1000, 5, 0, 20)

    def test_market_periods_and_volatility(self):
        rows = [{"date": day, "close": px, "volume": None}
                for day, px in [("2026-10-31", 80), ("2026-11-23", 100),
                                ("2026-11-29", 105), ("2026-11-30", 110)]]
        data = statistics({"symbol": "GC=F", "currency": "USD", "rows": rows})
        self.assertEqual(data["weekly_change_pct"], 10)
        self.assertEqual(data["monthly_change_pct"], 37.5)
        self.assertGreater(data["annualized_volatility_pct"], 0)

    def test_headline_classification_and_original_url(self):
        row = {"title": "Bitcoin rises as stocks fall", "summary": "", "url": "https://example.org/article"}
        self.assertEqual(sentiment(row["title"])[0], "Mixed or uncertain")
        self.assertEqual(search([row], "BTC")[0]["url"], row["url"])
        self.assertEqual(search([row], "gold"), [])


class RetrievalAndAgent(unittest.TestCase):
    def test_provider_tool_validation_error_gets_a_schema_retry(self):
        calls = []

        def completion(**kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                response = httpx.Response(400, request=httpx.Request("POST", "https://example.org"))
                raise BadRequestError("Tool rejected", response=response,
                                      body={"error": {"code": "tool_use_failed"}})
            return "retried"

        client = Obj(chat=Obj(completions=Obj(create=completion)))
        self.assertEqual(complete(client, messages=[]), "retried")
        self.assertEqual(calls[1]["temperature"], 0)
        self.assertIn("rejected", calls[1]["messages"][-1]["content"])

    def test_chunks_overlap(self):
        spans = list(chunks(" ".join(map(str, range(32))), 16, 4))
        self.assertEqual(spans[0].split()[-4:], spans[1].split()[:4])

    def test_tool_args_and_multiple_dependent_rounds(self):
        summary = summarize([])
        tools = ResearchTools(summary, {}, None, None, lambda _: [
            {"title": "Source", "url": "https://example.org/guide#page=3", "page": 3, "text": "Evidence"}])
        with self.assertRaises(ValueError):
            tools.execute("get_user_finances", '{"user_id":"other"}')
        with self.assertRaises(ValueError):
            tools.execute("calculate_investment_scenarios", '{"amount":"200"}')

        def completion(**kwargs):
            messages = kwargs["messages"]
            if messages[-1]["role"] == "user":
                call = Obj(id="a", function=Obj(name="calculate_available_capital", arguments="{}"))
            elif messages[-1]["tool_call_id"] == "a":
                self.assertIn("available_capital", messages[-1]["content"])
                call = Obj(id="b", function=Obj(name="search_knowledge_base", arguments='{"query":"dairy"}'))
            else:
                self.assertIn('"source_id": "S1"', messages[-1]["content"])
                return Obj(choices=[Obj(message=Obj(tool_calls=None, content="Guide [S1], unknown [S9]."))])
            return Obj(choices=[Obj(message=Obj(tool_calls=[call], content=None))])

        client = Obj(chat=Obj(completions=Obj(create=completion)))
        report = run_agent(client, "mock", "Compare options", tools)
        self.assertEqual(len(report["activity"]), 2)
        self.assertEqual(report["sources"]["S1"]["page"], 3)
        self.assertIn("Evidence”", report["text"])
        self.assertIn("[S1]", report["text"])
        self.assertNotIn("[S9]", report["text"])

    def test_comparison_respects_reserves_and_budget_cap_for_a_hypothetical(self):
        records = [record("reserve", 200, "2026-12-01"), record("debt", 100, "2026-12-01"),
                   record("capital", 500, "2026-12-01")]
        totals = summarize(records, date(2026, 12, 2))
        tools = ResearchTools(totals, {}, None, None, None)
        item = {"name": "Milk shop", "required_capital": 450}
        _, result, _ = tools.execute("compare_opportunities", json.dumps({
            "opportunities": [item, {**item, "name": "Gold", "required_capital": 600}],
            "hypothetical_savings": 1000,
        }))
        self.assertEqual(result["account_available_capital"], 0)
        self.assertEqual(result["hypothetical_available_capital"], 500)
        self.assertEqual([row["affordable"] for row in result["hypothetical_comparison"]], [True, False])


if __name__ == "__main__":
    unittest.main()

