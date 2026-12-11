"""Streamlit views for upcoming payments and the deterministic financial plan."""
from datetime import date

import pandas as pd
import streamlit as st


def money(amount, currency):
    return f"{currency} {amount:,.2f}"


def dashboard_readiness(result, totals, currency):
    st.subheader("Financial Readiness")
    if result["status"] == "Postpone investing":
        st.warning(result["status"])
    else:
        st.info(result["status"])
    a, b, c, d = st.columns(4)
    a.metric("Cash flow this month", money(totals["surplus"], currency))
    b.metric("Uncommitted cash" if not result["questions"] else "Provisional uncommitted cash",
             money(result["uncommitted_capital"], currency))
    c.metric("Cash to keep now", money(result["cash_to_keep"], currency))
    coverage = result["reserve_coverage_months"]
    d.metric("Emergency coverage", f"{coverage:g} months" if coverage is not None else "Needs expense data")
    st.caption("Cash flow this month uses recorded income and spending. Investments may lose value or tie up cash.")
    for line in result["questions"] + result["reasons"]:
        st.write(f"• {line}")
    st.subheader("30-, 60- and 90-day cash forecast")
    forecast = [{
        "Days": row["days"], "Confirmed income": row["confirmed_income"],
        "Expected income": row["expected_income"], "Expected expenses": row["expenses"],
        "Essential expenses": row["essential_expenses"], "Discretionary expenses": row["optional_expenses"],
        "Cash with confirmed income": row["confirmed_balance"],
        "Cash if expected income arrives": row["expected_balance"],
        "Lowest cash after protection": row["lowest_unlocked"],
    } for row in result["forecast"]]
    st.caption(f"Amounts in {currency}. A negative low point signals a gap before a later payment or payday.")
    st.dataframe(pd.DataFrame(forecast), hide_index=True, width="stretch")
    st.subheader("Potential investment allocations")
    st.caption("Educational scenarios. Each scenario shows a possible starting amount for research.")
    st.dataframe(pd.DataFrame([{"Scenario": name, "Allocate": item["amount"],
                                "Cash retained today": item["cash_retained"],
                                "Loss in a 30% decline": item["loss_at_30_percent"]}
                               for name, item in result["allocations"].items()]), hide_index=True, width="stretch")
    with st.expander("Upcoming needs and spending patterns", expanded=bool(result["needs"])):
        if result["needs"]:
            st.dataframe(pd.DataFrame(result["needs"]).rename(columns={
                "due": "Due or estimated date", "label": "Need", "category": "Category",
                "amount": "Amount", "priority": "Priority", "origin": "Basis",
            }), hide_index=True, width="stretch")
        else:
            st.caption("Add upcoming needs in My Finances to include them in your forecast.")
        if result["later_scheduled_needs"]:
            st.caption(f"One-time expenses beyond 90 days also protected · {money(result['later_scheduled_needs'], currency)}.")
        history = result["history"]
        st.write(f"Income stability · **{history['income_stability']}**")
        st.write(f"Months with positive savings · **{history['positive_savings_months']} of {history['months_observed']}**")
        spending = history["current_spending"]
        st.caption(f"This month's spending by category · essential {money(spending['Essential'], currency)} · "
                   f"discretionary {money(spending['Optional'], currency)} · "
                   f"unclassified {money(spending['Unclassified'], currency)}.")
        if history["months"]:
            st.dataframe(pd.DataFrame(history["months"]), hide_index=True, width="stretch")
    with st.expander("Savings roadmap and stress tests"):
        st.write(f"Emergency target · **{money(result['reserve_target'], currency)}**")
        if result["reserve_top_up"]:
            st.write(f"Amount to add to your emergency earmark · **{money(result['reserve_top_up'], currency)}**")
        st.write(f"Typical monthly essentials · **{money(result['typical_essential_cost'], currency)}**")
        st.write(f"Protected goal · **{money(result['protected_goal'], currency)}**")
        st.write(f"Additional liquidity buffer · **{money(result['liquidity_buffer'], currency)}**")
        st.caption("Use the roadmap to cover any gaps first. Positive changes show cash that could be set aside if confirmed income arrives.")
        optional = result["forecast"][-1]["optional_expenses"]
        if optional:
            st.caption(f"Review {money(optional, currency)} of discretionary spending modeled over 90 days "
                       "for costs you could defer to build savings.")
        st.dataframe(pd.DataFrame(result["roadmap"]).rename(columns={
            "days": "Days", "change_in_free_cash": "This period's change",
            "free_cash_after_protection": "Cash after protection", "reserve_shortfall": "Cash gap",
        }), hide_index=True, width="stretch")
        stress = result["stress"]
        st.write(f"25% income reduction · lowest protected cash margin **{money(stress['income_stress_lowest_free_cash'], currency)}**")
        st.write(f"{money(stress['unexpected_expense'], currency)} surprise bill · lowest protected cash margin "
                 f"**{money(stress['expense_stress_lowest_free_cash'], currency)}**")
        st.caption("The surprise bill uses one month of typical essential costs unless you supply a scenario amount. "
                   "The 30% investment loss is shown in the allocation table. These are stress assumptions.")
    with st.expander("How the forecast works"):
        for assumption in result["assumptions"]:
            st.write(f"• {assumption}")
        st.caption("Spending labels come from category names and may need review. "
                   "Estimated dates can be wrong when actual bill or pay dates vary.")


def schedule_editor(data, schedules, records, currency):
    st.subheader("Upcoming money and bills")
    st.caption("Add a one-time need or a monthly bill or paycheck. Confirm only the next payment you know is coming. "
               "Mark it paid or received here when it happens so the ledger and schedule update together.")
    indexed = {row["id"]: row for row in schedules}
    identity = st.selectbox("Upcoming item", [None, *indexed],
                            format_func=lambda id_: f"{indexed[id_]['label']} · {indexed[id_]['due_date']} · {id_[:6]}"
                            if id_ else "Add an upcoming item")
    row = indexed.get(identity, {})
    version = {"due_date": row["due_date"], "active": str(row["active"]).lower(),
               "amount": row["amount"], "kind": row["kind"]} if row else None
    kinds = ["expense", "income"]
    kind = st.selectbox("Money direction", kinds, kinds.index(row.get("kind", "expense")),
                        format_func=lambda k: "Bill or financial need" if k == "expense" else "Income",
                        key=f"schedule-kind-{identity}")
    debt_options = {r["id"]: r["category"] for r in records if r["kind"] == "debt" and "id" in r}
    with st.form(f"schedule-{identity}-{kind}"):
        label = st.text_input("Name", row.get("label", ""), max_chars=100, placeholder="Education fee")
        category = st.text_input("Match a ledger category (optional)", row.get("category", ""), max_chars=100,
                                 help="Use the same category for the same bill or paycheck. Leave blank to use its name.")
        a, b = st.columns(2)
        amount = a.number_input(f"Amount ({currency})", min_value=0.0, max_value=1e12,
                                value=float(row.get("amount", 0)), step=100.0, format="%.2f")
        due = b.date_input("Next due date", date.fromisoformat(row["due_date"]) if row else date.today(),
                           min_value=date(2000, 1, 1), max_value=date(2200, 12, 31))
        cadence = a.selectbox("Repeats", ["once", "monthly"], int(row.get("cadence") == "monthly"),
                              format_func=lambda value: "Monthly" if value == "monthly" else "Once")
        priority, confirmed, debt = "Essential", False, None
        if kind == "income":
            confirmed = b.checkbox("Next receipt is confirmed", value=row.get("confirmed", False))
        else:
            priorities = ["Essential", "Important", "Optional"]
            priority = b.selectbox("Priority", priorities, priorities.index(row.get("priority", "Essential")))
            if debt_options:
                ids = [None, *debt_options]
                current = row.get("debt_id")
                debt = st.selectbox("Already included in an outstanding obligation", ids,
                                    ids.index(current) if current in ids else 0,
                                    format_func=lambda id_: debt_options.get(id_, "No linked obligation"))
        active = st.checkbox("Include in forecast", value=row.get("active", True))
        save = st.form_submit_button("Save upcoming item", type="primary")
    if save:
        if not label.strip() or round(amount, 2) <= 0:
            st.error("Enter a name and an amount greater than zero.")
        else:
            anchor = row.get("anchor_day", due.day) if row.get("due_date") == due.isoformat() else due.day
            data.write("finance_schedule", {"label": label.strip(), "category": category.strip() or label.strip(),
                                            "kind": kind, "amount": round(amount, 2), "due_date": due.isoformat(),
                                            "anchor_day": anchor, "cadence": cadence, "priority": priority,
                                            "confirmed": confirmed, "active": active, "debt_id": debt},
                       identity, match=version)
            st.session_state["notice"] = "Upcoming item saved."
            st.rerun()
    if row and row["active"]:
        with st.form(f"post-item-{identity}"):
            posted = st.date_input("Actual payment or receipt date", date.today(), max_value=date.today())
            if st.form_submit_button("Record as received" if row["kind"] == "income" else "Record as paid"):
                data.record_scheduled(identity, row["due_date"], posted.isoformat())
                st.session_state["notice"] = "Transaction recorded and forecast updated."
                st.rerun()
    if row and st.checkbox("Confirm schedule deletion", key=f"delete-schedule-{identity}"):
        if st.button("Delete upcoming item"):
            data.write("finance_schedule", row_id=identity, delete=True, match=version)
            st.session_state["notice"] = "Upcoming item deleted."
            st.rerun()
    if schedules:
        st.dataframe(pd.DataFrame([{"Due": r["due_date"], "Name": r["label"], "Type": r["kind"],
                                    "Amount": float(r["amount"]), "Priority": r["priority"],
                                    "Timing": r["cadence"], "Included": r["active"],
                                    "Confirmed next receipt": r["confirmed"] if r["kind"] == "income" else None}
                                   for r in schedules]), hide_index=True, width="stretch")

