from pathlib import Path
import time
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


APP = Path(__file__).resolve().parents[1] / 'app.py'


class Website(unittest.TestCase):
    def test_sign_in_and_signup(self):
        app = AppTest.from_file(str(APP)).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.button[0].label, "Log in")
        app.segmented_control[0].set_value("Sign up").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.button[0].label, "Sign up")

    def test_all_private_pages_with_empty_test_account(self):
        app = AppTest.from_file(str(APP), default_timeout=10)
        app.session_state["session"] = {"access_token": "mock", "expires_at": time.time() + 900,
                                        "user": {"id": "test", "email": "test@example.org"}}
        with (patch("database.PrivateData.profile", return_value={}),
              patch("database.PrivateData.finances", return_value=[]),
              patch("database.PrivateData.schedule", return_value=[]),
              patch("database.PrivateData.plans", return_value=[])):
            app.run()
            self.assertFalse(app.exception)
            for page in app.radio[0].options:
                with self.subTest(page=page):
                    app.radio[0].set_value(page).run()
                    self.assertFalse(app.exception)
            app.radio[0].set_value("Compare Opportunities").run()
            app.text_input[0].set_value("Milk shop")
            app.text_input[1].set_value("Gold")
            next(button for button in app.button if button.label == "Continue to AI Planner").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.radio[0].value, "AI Planner")
            self.assertIn("Milk shop", app.text_area[0].value)

    def test_dashboard_with_data_and_charts(self):
        app = AppTest.from_file(str(APP))
        app.session_state["session"] = {"access_token": "mock", "expires_at": time.time() + 900,
                                        "user": {"id": "test"}}
        from datetime import date
        row = {"kind": "expense", "category": "Groceries", "amount": 250,
               "entry_date": date.today().isoformat()}
        with (patch("database.PrivateData.profile", return_value={}),
              patch("database.PrivateData.schedule", return_value=[]),
              patch("database.PrivateData.finances", return_value=[row])):
            app.run()
        self.assertFalse(app.exception)
        self.assertIn("PKR 250.00", [metric.value for metric in app.metric])
        self.assertIn("Financial Readiness", [item.value for item in app.subheader])
        self.assertEqual(len(app.get("plotly_chart")), 3)

    def test_compare_saved_reports_with_the_same_citation(self):
        app = AppTest.from_file(str(APP))
        app.session_state["session"] = {"access_token": "mock", "expires_at": time.time() + 900,
                                        "user": {"id": "test"}}
        report = {"text": "A report [S1].", "prompt": "Research", "activity": [],
                  "sources": {"S1": {"title": "Source", "url": "https://example.org/"}}}
        plans = [{"id": key, "title": key, "created_at": "2026-12-10", "category": "Business",
                  "report": report} for key in ("first", "second")]
        with (patch("database.PrivateData.profile", return_value={}),
              patch("database.PrivateData.finances", return_value=[]),
              patch("database.PrivateData.plans", return_value=plans)):
            app.run()
            app.radio[0].set_value("Saved Plans").run()
            app.selectbox[1].set_value("second").run()
        self.assertFalse(app.exception)

    def test_create_upcoming_bill_through_finances(self):
        app = AppTest.from_file(str(APP))
        app.session_state["session"] = {"access_token": "mock", "expires_at": time.time() + 900,
                                        "user": {"id": "test"}}
        with (patch("database.PrivateData.profile", return_value={}),
              patch("database.PrivateData.finances", return_value=[]),
              patch("database.PrivateData.schedule", return_value=[]),
              patch("database.PrivateData.write") as write):
            app.run()
            app.radio[0].set_value("My Finances").run()
            next(field for field in app.text_input if field.label == "Name").set_value("School fee")
            amounts = [field for field in app.number_input if field.label == "Amount (PKR)"]
            amounts[-1].set_value(1500.0)
            next(button for button in app.button if button.label == "Save upcoming item").click().run()
        self.assertFalse(app.exception)
        table, record, identity = write.call_args.args
        self.assertEqual((table, identity), ("finance_schedule", None))
        self.assertEqual((record["label"], record["amount"], record["priority"]), ("School fee", 1500, "Essential"))


if __name__ == "__main__":
    unittest.main()


