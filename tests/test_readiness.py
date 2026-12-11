from datetime import date
import json
import unittest

from finance import summarize
from readiness import assess_readiness
from tools import ResearchTools, assess_opportunity


DAY = date(2026, 12, 10)
PROFILE = {"planning_reviewed": True, "investment_months": 36, "risk": "High", "currency": "PKR"}


def entry(kind, amount, day="2026-12-01", category="General", identity=None):
    return {"id": identity or f"{kind}-{day}-{category}", "entry_date": day,
            "kind": kind, "category": category, "amount": amount}


def scheduled(label, amount, due, *, kind="expense", cadence="once", confirmed=False,
              debt_id=None, priority="Essential"):
    return {"label": label, "category": label, "amount": amount, "due_date": due,
            "kind": kind, "cadence": cadence, "priority": priority,
            "confirmed": confirmed, "debt_id": debt_id}


def history(incomes=(6000, 6000, 6000), expense=1000):
    rows = []
    for month, income in zip((9, 10, 11), incomes):
        rows += [entry("income", income, f"2026-{month:02}-02", "Salary"),
                 entry("expense", expense, f"2026-{month:02}-20", "Rent"),
                 entry("expense", 100, f"2026-{month:02}-22", "Entertainment")]
    return rows


def account(cash=20000, reserve=4000, **history_options):
    return [*history(**history_options), entry("opening", cash), entry("reserve", reserve)]


class ReadinessScenarios(unittest.TestCase):
    def test_missing_inputs_disallow_allocation(self):
        result = assess_readiness([], [], {}, DAY)
        self.assertEqual(result["status"], "Postpone investing")
        self.assertTrue(result["questions"])
        self.assertTrue(all(item["amount"] == 0 for item in result["allocations"].values()))

    def test_future_payday_does_not_rescue_bill_due_first(self):
        flows = [scheduled("Tuition", 2500, "2026-12-12"),
                 scheduled("Salary", 10000, "2026-12-14", kind="income", confirmed=True)]
        result = assess_readiness(account(cash=1500), flows, PROFILE, DAY)
        self.assertLess(result["forecast"][0]["lowest_cash"], 0)
        self.assertGreater(result["forecast"][0]["confirmed_balance"], 0)
        self.assertEqual(result["uncommitted_capital"], 0)
        self.assertEqual(result["status"], "Postpone investing")

    def test_monthly_income_only_confirms_next_receipt_and_recurring_schedule_replaces_history(self):
        rows = account() + [entry("expense", 100, "2026-12-05", "Entertainment")]
        flows = [scheduled("Salary", 6000, "2026-12-31", kind="income", cadence="monthly", confirmed=True),
                 scheduled("Rent", 1100, "2026-12-20", cadence="monthly")]
        result = assess_readiness(rows, flows, PROFILE, DAY)
        final = result["forecast"][-1]
        self.assertEqual(final["confirmed_income"], 6000)
        self.assertEqual(final["expected_income"], 12000)
        rent = [row for row in result["needs"] if row["category"] == "Rent"]
        self.assertEqual(len(rent), 3)
        self.assertTrue(all(row["origin"] == "Scheduled" and row["amount"] == 1100 for row in rent))
        self.assertFalse(any(row["due"].startswith("2026-12") and row["label"] == "Entertainment"
                             for row in result["needs"]))

    def test_linked_debt_payment_reduces_liability_in_the_same_forecast(self):
        rows = [entry("opening", 10000), entry("reserve", 3000), entry("debt", 2000, identity="loan")]
        flows = [scheduled("Rent", 1000, "2026-12-19", cadence="monthly"),
                 scheduled("Loan installment", 1000, "2026-12-21", debt_id="loan"),
                 scheduled("Final installment", 1000, "2027-05-01", debt_id="loan")]
        result = assess_readiness(rows, flows, PROFILE, DAY)
        self.assertEqual(result["forecast"][0]["lowest_unlocked"], 4000)
        self.assertEqual(result["uncommitted_capital"], 2000)
        self.assertEqual(result["later_scheduled_needs"], 1000)

    def test_due_today_and_later_extra_need_keep_cash_uncommitted(self):
        result = assess_readiness(account(), [scheduled("Rent", 1000, DAY.isoformat()),
                                               scheduled("School enrollment", 3000, "2027-07-01")], PROFILE, DAY)
        baseline = assess_readiness(account(), [], PROFILE, DAY)
        self.assertEqual(result["forecast"][0]["expenses"], 1100)
        self.assertEqual(result["uncommitted_capital"], baseline["uncommitted_capital"] - 3000)
        self.assertIn(DAY.isoformat(), [row["due"] for row in result["needs"]])

    def test_unstable_income_limits_even_higher_risk_scenario(self):
        result = assess_readiness(account(incomes=(11000, 100, 9000)), [], PROFILE, DAY)
        self.assertEqual(result["history"]["income_stability"], "Unstable")
        self.assertGreater(result["allocations"]["Conservative"]["amount"], 0)
        self.assertEqual(result["allocations"]["Conservative"]["amount"],
                         result["allocations"]["Higher risk"]["amount"])

    def test_high_expenses_and_reserve_shortfall_call_for_postponement(self):
        result = assess_readiness(account(expense=7500), [], PROFILE, DAY)
        self.assertGreater(result["reserve_top_up"], 0)
        self.assertEqual(result["history"]["positive_savings_months"], 0)
        self.assertEqual(result["status"], "Postpone investing")

    def test_sufficient_reserves_generate_bounded_allocations_and_stress_losses(self):
        result = assess_readiness(account(), [], PROFILE, DAY, shock=2000)
        self.assertEqual(result["status"], "Consider a limited allocation")
        self.assertEqual(result["uncommitted_capital"], 12700)
        self.assertEqual(result["allocations"]["Higher risk"]["amount"], 5715)
        self.assertEqual(result["allocations"]["Higher risk"]["loss_at_30_percent"], 1714.5)
        self.assertEqual(result["stress"]["unexpected_expense"], 2000)
        self.assertLessEqual(result["allocations"]["Higher risk"]["amount"], result["stress"]["expense_stress_lowest_free_cash"])
        self.assertEqual(len(result["roadmap"]), 3)

    def test_recalculates_after_ledger_changes_and_opportunity_can_be_rejected(self):
        rows = account()
        later = [*rows, entry("expense", 1200, DAY.isoformat(), "Car repair")]
        before = assess_readiness(rows, [], PROFILE, DAY)
        after = assess_readiness(later, [], PROFILE, DAY)
        self.assertEqual(after["uncommitted_capital"], before["uncommitted_capital"] - 1200)
        blocked = assess_opportunity(after, PROFILE, 10000, "high", "illiquid", 60)
        self.assertEqual(blocked["allocation_ceiling"], 0)
        allowed = assess_opportunity(after, PROFILE, 500, "low", "liquid", 12)
        self.assertGreater(allowed["allocation_ceiling"], 0)

    def test_agent_comparison_uses_allocation_ceiling_instead_of_raw_savings(self):
        rows = account(cash=1500)
        result = assess_readiness(rows, [], PROFILE, DAY)
        tools = ResearchTools(summarize(rows, DAY), PROFILE, None, None, None, readiness=result)
        _, answer, _ = tools.execute("calculate_available_capital", "{}")
        self.assertEqual(answer["available_capital"], 0)
        _, answer, _ = tools.execute("compare_opportunities", json.dumps({
            "opportunities": [{"name": "Kiosk", "required_capital": 100},
                              {"name": "Gold", "required_capital": 50}],
        }))
        self.assertTrue(all(not row["affordable"] for row in answer["account_comparison"]))


if __name__ == "__main__":
    unittest.main()

