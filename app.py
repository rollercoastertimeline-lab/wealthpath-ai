"""Streamlit entry point for the WealthPath AI workspace."""
from datetime import date
from html import escape

import pandas as pd
import streamlit as st

import auth
import market
import news
import rag
from agent import run_agent
from business import OPPORTUNITIES, calculate_business_profit, calculate_investment_scenarios
from config import setting
from database import PrivateData, ServiceError
from finance import SETTINGS, SINGLE_SETTINGS, summarize
from tools import ResearchTools
from readiness import assess_readiness
from readiness_ui import dashboard_readiness, money, schedule_editor
from report import render_report

st.set_page_config(page_title="WealthPath AI", page_icon="🌱", layout="wide")
st.markdown("""
<style>
[data-testid="stSidebar"] { background:#eaf0f7; }
.block-container { max-width:1280px; padding-top:3rem; }
.wp-hero { background:linear-gradient(115deg,#102844,#174651); border-radius:18px;
  padding:clamp(1.3rem,4vw,3rem); margin-bottom:1.5rem; }
.wp-hero h1 { color:white; letter-spacing:-.04em; margin:0; padding:.15rem 0;
  font-size:clamp(2rem,5vw,3.5rem); }
.wp-hero p { color:#d5e7ee; margin:.4rem 0 0; }
.wp-brand { color:#7ce0bf; font-weight:750; font-size:.85rem; letter-spacing:.08em; }
[data-testid="stMetric"] { background:white; border:1px solid #dce6ef; border-radius:13px; padding:.85rem; }
[data-testid="stMetricValue"] { color:#0d5b47; font-size:clamp(1rem,2.3vw,1.8rem); }
</style>
""", unsafe_allow_html=True)


def hero(title, description):
    brand = '<div class="wp-brand">WEALTHPATH AI</div>' if title != "WealthPath AI" else ""
    st.markdown(f'<div class="wp-hero">{brand}<h1>{escape(title)}</h1>'
                f'<p>{escape(description)}</p></div>', unsafe_allow_html=True)


def pct(value):
    return f"{value:,.2f}%" if value is not None else "Unavailable"


def chart(frame, kind, x, y, color=None):
    import plotly.express as px

    if kind == "line":
        figure = px.line(frame, x=x, y=y)
        figure.update_traces(line_color="#087f5b")
    elif kind == "pie":
        figure = px.pie(frame, names=x, values=y, hole=.48,
                        color_discrete_sequence=["#087f5b", "#153d61", "#66bba0", "#8ea7cf"])
    else:
        figure = px.bar(frame, x=x, y=y, color=color, barmode="group",
                        color_discrete_sequence=["#087f5b", "#153d61"])
    figure.update_layout(height=320, margin=dict(l=12, r=12, t=12, b=12))
    st.plotly_chart(figure, width="stretch")


@st.cache_data(ttl=900, show_spinner=False, max_entries=128)
def public_history(symbol, period="6mo"):
    return market.history(symbol, period)


@st.cache_data(ttl=900, show_spinner=False)
def public_headlines():
    return news.headlines()


@st.cache_resource(show_spinner=False)
def public_embedding_model():
    return rag.embedder()


@st.cache_resource(show_spinner=False, max_entries=1)
def public_knowledge(index_version):
    model = public_embedding_model()
    return model, rag.load(model)


def retrieve(query):
    try:
        index_file = rag.BASE / "index" / "public.npz"
        model, knowledge = public_knowledge(index_file.stat().st_mtime_ns if index_file.exists() else None)
        return rag.search(model, knowledge, query)
    except Exception as exc:
        raise RuntimeError("Public knowledge index unavailable. Check ingestion and model downloads.") from exc


def latest_news(query):
    return news.search(public_headlines(), query)


def account_screen():
    hero("WealthPath AI", "Track how much you can set aside and research where it could go next.")
    left, right = st.columns([1.05, 1], gap="large")
    with left:
        st.subheader("Your account")
        action = st.segmented_control("Account action", ["Log in", "Sign up"], default="Log in",
                                      label_visibility="collapsed") or "Log in"
        with st.form("credentials", clear_on_submit=True):
            email = st.text_input("Email address", max_chars=254)
            password = st.text_input("Password", type="password", max_chars=128)
            submitted = st.form_submit_button(action, type="primary", width="stretch")
        if submitted:
            if "@" not in email or not password or (action == "Sign up" and len(password) < 8):
                st.error("Enter a valid email and password. New accounts require at least 8 characters.")
            else:
                try:
                    session = auth.authenticate(email, password, signup=action == "Sign up")
                    if session:
                        st.session_state["session"] = session
                        st.rerun()
                    st.success("Confirm your email, then return here and log in.")
                except ServiceError as exc:
                    st.error(str(exc))
    with right:
        with st.container(border=True):
            st.subheader("Cash flow and savings")
            st.write("See your monthly surplus, emergency reserve, and available investment capital.")
        with st.container(border=True):
            st.subheader("Markets and business research")
            st.write("Explore market prices and business costs, then save a plan with sources and scenario calculations.")


def dashboard(records, totals, currency, profile, readiness):
    name = profile.get("name")
    hero(f"Welcome, {name}" if name else "Financial dashboard",
         "Review your cash flow, upcoming bills and the money you need to keep available.")
    metrics = ("Monthly income", "Monthly expenses", "Total savings")
    for col, label, key in zip(st.columns(3), metrics, ("income", "expense", "savings")):
        col.metric(label, money(totals[key], currency))
    if not records:
        st.info("Add income, expenses and an opening balance under My Finances to populate your dashboard.")
    if readiness is not None:
        dashboard_readiness(readiness, totals, currency)
    left, right = st.columns(2)
    with left:
        st.subheader("Income and expenses")
        if totals["months"]:
            frame = pd.DataFrame.from_dict(totals["months"], orient="index").rename_axis("Month").reset_index()
            chart(frame.melt("Month", var_name="Type", value_name="Amount"), "bar", "Month", "Amount", "Type")
            st.caption(f"All records · income {money(totals['total_income'], currency)} · "
                       f"expenses {money(totals['total_expenses'], currency)}")
        else:
            st.caption("Your monthly activity will appear here.")
    with right:
        st.subheader("Savings growth")
        if records:
            chart(pd.DataFrame(totals["growth"].items(), columns=["Month", "Savings"]), "line", "Month", "Savings")
    left, right = st.columns(2)
    with left:
        st.subheader("Expense categories")
        if any(totals["categories"].values()):
            chart(pd.DataFrame(totals["categories"].items(), columns=["Category", "Amount"]), "pie", "Category", "Amount")
        else:
            st.caption("No expenses recorded this month.")
    with right:
        st.subheader("Financial health")
        st.write(f"Monthly surplus · **{money(totals['surplus'], currency)}**")
        st.write(f"Savings rate · **{pct(totals['savings_rate'])}**")
        st.write(f"Emergency reserve · **{money(totals['reserve'], currency)}**")
        st.write(f"Outstanding obligations · **{money(totals['debt'], currency)}**")
        if (progress := totals["goal_progress"]) is not None:
            st.progress(min(1.0, progress), text=f"Savings goal · {progress:.0%} of {money(totals['goal'], currency)}")


def record_editor(data, records, currency):
    st.caption(f"Ledger currency is {currency}. Record salary and recurring expenses as they occur.")
    st.caption("For an item already in your schedule, use Record as paid or Record as received there.")
    st.caption("Opening savings is the balance at the end of its date. Later cash flows change that balance.")
    index = {row["id"]: row for row in records}

    def record_label(key):
        row = index[key]
        return f"{row['entry_date']} · {row['category']} · {money(float(row['amount']), currency)} · {key[:6]}"

    identity = st.selectbox("Record", [None, *index],
                            format_func=lambda key: record_label(key) if key else "Add a record")
    choice = index.get(identity)
    kinds = {"income": "Income", "expense": "Expense", **SETTINGS}
    kind = st.selectbox("Record type", list(kinds), format_func=kinds.get,
                        index=list(kinds).index(choice["kind"]) if choice else 0, key=f"kind-{identity}")
    with st.form(f"record-{identity}-{kind}", clear_on_submit=not choice):
        category = kinds[kind]
        if kind not in SINGLE_SETTINGS:
            category = st.text_input("Category", max_chars=100,
                                     value=choice["category"] if choice and choice["kind"] == kind else
                                     kinds[kind] if kind in SETTINGS else "")
        amount = st.number_input(f"Amount ({currency})", 0.0, 1e12,
                                 value=float(choice["amount"]) if choice else 0.0, step=100.0, format="%.2f")
        day = st.date_input("Date", value=date.fromisoformat(choice["entry_date"]) if choice else date.today(),
                            max_value=date.today())
        save = st.form_submit_button("Save record", type="primary")
    if save:
        if not category.strip() or (kind in ("income", "expense") and round(amount, 2) <= 0):
            st.error("Enter a category and a positive amount for income or expenses.")
        elif kind in SINGLE_SETTINGS and any(row["kind"] == kind and row["id"] != identity for row in records):
            st.error("This setting already has an entry. Select it to edit its value.")
        else:
            data.write("finance_records", {"kind": kind, "category": category.strip(),
                                           "amount": round(amount, 2), "entry_date": day.isoformat()}, identity)
            st.session_state["notice"] = "Record saved."
            st.rerun()
    if choice and st.checkbox("Confirm record deletion", key=f"confirm-{identity}") and st.button("Delete record"):
        data.write("finance_records", row_id=identity, delete=True)
        st.session_state["notice"] = "Record deleted."
        st.rerun()
    if records:
        st.subheader("Ledger")
        ledger = [{"Date": row["entry_date"], "Type": kinds[row["kind"]], "Category": row["category"],
                   f"Amount ({currency})": float(row["amount"])} for row in records]
        st.dataframe(ledger, hide_index=True, width="stretch")


def profile_editor(data, profile, records, schedule):
    hero("My Profile", "Set the location, goals, and risk preference used in personalized research.")
    currencies, levels = ["PKR", "USD", "EUR", "GBP", "AED"], ["Low", "Moderate", "High"]
    with st.form("profile"):
        name = st.text_input("Name", profile.get("name", ""), max_chars=100)
        a, b = st.columns(2)
        country = a.text_input("Country", profile.get("country", "Pakistan"), max_chars=100)
        city = b.text_input("City", profile.get("city", ""), max_chars=100)
        currency = a.selectbox("Ledger currency", currencies, currencies.index(profile.get("currency", "PKR")),
                               disabled=bool(records or schedule))
        risk = b.selectbox("Risk tolerance", levels, levels.index(profile.get("risk", "Moderate")))
        goal = st.text_input("Financial goal", profile.get("goal", ""), max_chars=300)
        planning = {}
        if schedule is not None:
            st.subheader("Planning preferences")
            a, b = st.columns(2)
            planning["investment_months"] = a.number_input("Months you can leave investment money untouched",
                                                           min_value=1, max_value=120,
                                                           value=profile.get("investment_months"))
            planning["liquidity_buffer"] = b.number_input("Extra cash to keep available", min_value=0.0,
                                                          max_value=1e12, value=float(profile.get("liquidity_buffer", 0)),
                                                          help="Add only cash needs you have not already recorded.")
            shock = profile.get("stress_expense")
            planning["stress_expense"] = a.number_input("Surprise bill to test (optional)", min_value=0.0, max_value=1e12,
                                                        value=float(shock) if shock is not None else None)
            planning["protect_goal"] = b.checkbox("Set aside my ledger savings goal", profile.get("protect_goal", False),
                                                 help="Use this for a separate goal without a scheduled bill.")
            planning["planning_reviewed"] = st.checkbox(
                "I reviewed my cash balance, planned income, upcoming needs and outstanding obligations",
                profile.get("planning_reviewed", False),
            )
        if records or schedule:
            st.caption("The currency is fixed while ledger or scheduled records exist.")
        if st.form_submit_button("Save profile", type="primary"):
            data.save_profile({"name": name.strip(), "country": country.strip(), "city": city.strip(),
                               "currency": currency, "risk": risk, "goal": goal.strip(), **planning})
            st.session_state["notice"] = "Profile saved."
            st.rerun()


def open_planner(prompt, category):
    st.session_state.update({"queued_prompt": prompt, "queued_category": category, "next_page": "AI Planner"})
    st.rerun()



def market_explorer(currency):
    hero("Market Explorer", "Look up price history, volatility and publisher headlines.")
    selection = st.selectbox("Asset", [*market.ASSETS, "Custom Yahoo Finance ticker"])
    symbol = market.ASSETS.get(selection)
    if symbol is None:
        symbol = st.text_input("Ticker", max_chars=20).strip().upper()
    period = st.selectbox("History", list(market.PERIODS), index=2)
    if st.button("Load market data", type="primary"):
        st.session_state["market_selection"] = (symbol, period)
    if st.session_state.get("market_selection") == (symbol, period):
        with st.spinner("Retrieving provider data…"):
            try:
                data = public_history(symbol, period)
                stats = market.statistics(data)
            except (ValueError, RuntimeError) as exc:
                st.warning(str(exc))
            else:
                a, b, c, d = st.columns(4)
                a.metric("Latest observation", money(stats["price"], stats["currency"]))
                b.metric("Daily change", pct(stats["daily_change_pct"]))
                c.metric("Weekly change", pct(stats["weekly_change_pct"]))
                d.metric("Monthly change", pct(stats["monthly_change_pct"]))
                unit = f" · {stats['currency']} per {stats['quote_unit']}" if stats.get("quote_unit") else ""
                st.caption(f"As of {stats['timestamp']}{unit} · Potentially delayed or cached · "
                           f"Annualized volatility {pct(stats['annualized_volatility_pct'])} · "
                           f"Volume {stats['volume'] if stats['volume'] is not None else 'unavailable'}")
                frame = pd.DataFrame(data["rows"]).rename(columns={"date": "Date", "close": "Price"})
                frame["Date"] = pd.to_datetime(frame["Date"], utc=True)
                chart(frame, "line", "Date", "Price")
                st.link_button(data["source"], data["url"])
                st.info(market.risk_notes(symbol))
    if symbol and st.button("Research this investment"):
        open_planner(f"Research {selection} ({symbol}) as a hypothetical investment. "
                     "Include sources, price history, volatility, fees and downside scenarios.", "Investment")
    st.subheader("Publisher headlines")
    with st.form(f"news_search_{symbol}"):
        default = {"GC=F": "gold", "PKR=X": "rupee", "CL=F": "oil"}.get(symbol, selection.split()[0])
        topic = st.text_input("News keywords", value=default if symbol else "", max_chars=100)
        find_news = st.form_submit_button("Find headlines")
    if find_news:
        with st.spinner("Reading publisher feeds…"):
            st.session_state["news_result"] = (symbol, latest_news(topic or "financial news"))
    shown_symbol, articles = st.session_state.get("news_result", (None, []))
    if shown_symbol == symbol:
        if not articles:
            st.info("No matching headlines are available. Try a broader keyword or try again later.")
        for row in articles:
            with st.container(border=True):
                st.text(row["title"])
                st.caption(f"{row['publisher']} · {row['published'] or 'Date unavailable'} · {row['sentiment']}")
                if row["summary"]:
                    st.text(row["summary"])
                st.caption(row["implications"])
                st.link_button("Read original article", row["url"])
    investment_calculator(currency)


def investment_calculator(currency):
    st.subheader("Investment scenarios")
    st.caption("Hypothetical price changes and fees over your selected holding period. Capital is at risk.")
    a, b, c = st.columns(3)
    amount = a.number_input(f"Hypothetical investment ({currency})", 0.0, 1e12, step=1000.0)
    entry = b.number_input("Entry fee (%)", 0.0, 100.0, value=0.5, step=0.1)
    exit_fee = c.number_input("Exit fee (%)", 0.0, 100.0, value=0.5, step=0.1)
    pessimistic = a.number_input("Pessimistic price change (%)", -100.0, 1e4, value=-20.0)
    moderate = b.number_input("Moderate price change (%)", -100.0, 1e4, value=5.0)
    optimistic = c.number_input("Optimistic price change (%)", -100.0, 1e4, value=20.0)
    months = st.number_input("Holding period (months)", 1, 120, value=12)
    try:
        result = calculate_investment_scenarios(amount, pessimistic, moderate, optimistic, entry, exit_fee, months)
    except ValueError as exc:
        st.warning(str(exc))
    else:
        st.dataframe(pd.DataFrame(result["scenarios"]).T, width="stretch")
        st.caption(f"Entry cost · {money(result['entry_cost'], currency)}. Add applicable tax and exchange costs separately.")


def business_explorer(currency):
    hero("Business Explorer", "Estimate running costs and break-even using your own supplier and premises quotes.")
    opportunity = st.selectbox("Business", [*OPPORTUNITIES, "Other business"])
    if opportunity == "Other business":
        opportunity = st.text_input("Business to research", max_chars=120)
    st.subheader("Profit and break-even calculator")
    st.caption(f"Enter assumptions or quotes in {currency}. Scenarios vary daily sales by ±30%.")
    a, b, c = st.columns(3)

    def cost(col, label):
        return col.number_input(label, 0.0, 1e12, step=100.0, format="%.2f")

    inputs = {
        "initial_capital": cost(a, "Initial capital required"),
        "purchase_price": cost(b, "Purchase cost per unit"),
        "selling_price": cost(c, "Selling price per unit"),
        "daily_sales": a.number_input("Units sold daily", 0.0, 1e7, step=1.0),
        "operating_days": b.number_input("Operating days per month", 1, 31, value=26),
        "rent": cost(c, "Monthly rent"), "electricity": cost(a, "Monthly electricity"),
        "employees": cost(b, "Monthly employees"), "transportation": cost(c, "Monthly transportation"),
        "other": cost(a, "Other monthly costs"),
    }
    result = calculate_business_profit(**inputs)
    a, b, c = st.columns(3)
    base = result["scenarios"]["base"]
    a.metric("Base monthly profit / loss", money(base["monthly_profit"], currency))
    units = result["break_even_units_per_month"]
    b.metric("Break-even units / month", f"{units:,}" if units is not None else "Unavailable")
    recovery = base["recovery_months"]
    c.metric("Base payback (months)", f"{recovery:g}" if recovery is not None else "Unavailable")
    st.dataframe(pd.DataFrame(result["scenarios"]).T, width="stretch")
    if opportunity.strip() and st.button("Research this business", type="primary"):
        observed = ", ".join(f"{key}={value}" for key, value in inputs.items() if value)
        open_planner(f"Research opening a {opportunity.strip()}. Amounts are {currency}. "
                     f"User calculator inputs: {observed}. Request quotes for missing local costs.", "Business")


CATEGORIES = ["Comparison", "Business", "Investment", "Personal finance"]


def comparison(currency):
    hero("Compare Opportunities", "Research trade-offs between businesses and investments in the same currency.")
    with st.form("comparison"):
        left = st.text_input("First opportunity", placeholder="Milk shop", max_chars=120)
        right = st.text_input("Second opportunity", placeholder="Gold", max_chars=120)
        details = st.text_area(f"Optional quotes, capital limits or assumptions ({currency})", max_chars=1200)
        start = st.form_submit_button("Continue to AI Planner", type="primary")
    if start:
        if not left.strip() or not right.strip():
            st.error("Enter two opportunities.")
        else:
            open_planner(f"Compare {left.strip()} and {right.strip()} in {currency}. Consider capital, affordability, "
                         f"risk, income, downside, liquidity, time and costs. {details}", "Comparison")


def show_report(report, *, widget_key="draft", expanded=False):
    snapshot = report.get("financial_readiness")
    if snapshot:
        st.caption(f"Financial readiness when researched · {snapshot['as_of']} · {snapshot['status']}")
    if report.get("report_version") != 2:
        st.caption("Earlier saved research. Refresh it to verify current prices, costs and affordability.")
    if report.get("research_interrupted"):
        st.caption("The AI provider interrupted research. This partial report uses the evidence collected so far.")
    st.markdown(render_report(report.get("prompt", ""), report.get("evidence", []), report.get("sources", {}),
                              readiness=snapshot, currency=report.get("currency") or "ledger currency (unrecorded)"))
    with st.expander("Research activity and sources", expanded=expanded):
        st.write(f"Research status · {report.get('status', 'Completed')}")
        if report.get("limit_reached"):
            st.caption("Research reached its iteration limit. Review the gaps in the report.")
        if report["activity"]:
            st.dataframe(pd.DataFrame(report["activity"]), hide_index=True, width="stretch")
        for sid, source in report["sources"].items():
            page = f" · page {source['page']}" if source.get("page") else ""
            st.text(f"{sid} · {source['title']}{page}")
            if source.get("origin") == "WealthPath source summary":
                st.caption("Retrieved from WealthPath's summary of the linked source.")
            st.link_button(f"Open {sid}", source["url"], key=f"{widget_key}-source-{sid}")
        if report.get("evidence"):
            st.download_button("Download research evidence", pd.Series(report["evidence"]).to_json(indent=2),
                               file_name="wealthpath-evidence.json", mime="application/json", key=f"{widget_key}-download")


def planner(data, totals, profile, readiness, scenario_readiness):
    hero("AI Planner", "Run multi-step research using market data, documents and financial calculations.")
    queue = st.session_state.pop("queued_prompt", None)
    if queue is not None:
        st.session_state["planner_prompt"] = queue
        st.session_state["planner_category"] = st.session_state.pop("queued_category")
        st.session_state.pop("report", None)
        st.session_state.pop("saved_draft", None)
    st.caption("Your request and relevant financial totals may be sent to Groq for this educational report.")
    if readiness is None:
        st.warning("Install the schedule schema to use personalized financial planning.")
    else:
        st.info(f"{readiness['status']} · Allocation ceiling "
                f"{money(max(row['amount'] for row in readiness['allocations'].values()), profile.get('currency', 'PKR'))}")
        for question in readiness["questions"]:
            st.caption(question)
    with st.form("research"):
        category = st.selectbox("Plan category", CATEGORIES, key="planner_category")
        prompt = st.text_area("Research request", key="planner_prompt", max_chars=2400, height=140,
                              placeholder="Compare opening a milk shop with investing in gold using my available capital.")
        submit = st.form_submit_button("Start research", type="primary", disabled=readiness is None)
    if submit:
        key = setting("GROQ_API_KEY")
        if not prompt.strip():
            st.error("Enter a research question.")
        elif not key or key.startswith("PASTE_"):
            st.error("Set GROQ_API_KEY in .env or Streamlit secrets.")
        else:
            from groq import Groq
            st.session_state.pop("report", None)
            st.session_state.pop("saved_draft", None)
            activity = st.status("Researching opportunities…", expanded=True)

            def progress(name, status):
                activity.write(f"{name.replace('_', ' ').capitalize()} · {status}")

            research = ResearchTools(totals, profile, public_history, latest_news, retrieve,
                                     readiness=readiness, scenario_readiness=scenario_readiness)
            try:
                report = run_agent(Groq(api_key=key, timeout=35, max_retries=1),
                                   setting("GROQ_MODEL", "openai/gpt-oss-20b"), prompt.strip(), research, progress)
            except Exception as exc:
                activity.update(label=f"Research interrupted ({type(exc).__name__})", state="error")
                st.error("Check the Groq model, key, and quota, then try again.")
            else:
                activity.update(label=f"Research {report['status'].lower()}", state="complete", expanded=False)
                report["category"] = category
                report["financial_readiness"] = readiness
                st.session_state["report"] = report
    report = st.session_state.get("report")
    if report:
        if report.get("financial_readiness") != readiness:
            st.warning("Your financial inputs changed. Start research again to refresh this draft before saving.")
            show_report(report)
            return
        show_report(report, expanded=True)
        if st.session_state.get("saved_draft"):
            st.success("This report is saved in Saved Plans.")
            return
        with st.form("save_plan"):
            title = st.text_input("Plan title", report["prompt"][:85], max_chars=160)
            save = st.form_submit_button("Save plan")
        if save:
            if not title.strip():
                st.error("Enter a title.")
            else:
                data.write("plans", {"title": title.strip(), "category": report["category"], "report": report})
                st.session_state["saved_draft"] = True
                st.rerun()


def saved_plans(data):
    hero("Saved Plans", "Revisit evidence, refresh a research question, or compare two saved reports.")
    plans = data.plans()
    if not plans:
        st.info("Saved research from AI Planner will appear here.")
        return
    index = {row["id"]: row for row in plans}

    def label(key):
        row = index[key]
        return f"{row['title']} · {row['created_at'][:10]} · {row['id'][:6]}"

    selected = st.selectbox("Plan", list(index), format_func=label)
    item = index[selected]
    report = item["report"]
    a, b = st.columns(2)
    if a.button("Update research"):
        open_planner(report["prompt"], item["category"])
    with b:
        if st.checkbox("Confirm plan deletion", key=f"delete-{selected}") and st.button("Delete plan"):
            data.write("plans", row_id=selected, delete=True)
            st.session_state["notice"] = "Plan deleted."
            st.rerun()
    compare_to = st.selectbox("Compare with", [None, *[key for key in index if key != selected]],
                              format_func=lambda key: label(key) if key else "Select another saved plan")
    if compare_to:
        for col, row in zip(st.columns(2), (item, index[compare_to])):
            with col:
                st.subheader(row["title"])
                st.caption(row["created_at"][:10])
                show_report(row["report"], widget_key=row["id"])
    else:
        show_report(report, widget_key=selected)


def main():
    session = st.session_state.get("session")
    if not session:
        account_screen()
        return
    try:
        session = auth.refresh(session)
        st.session_state["session"] = session
    except ServiceError:
        st.warning("Your session could not be renewed.")
        if st.button("Return to login"):
            st.session_state.clear()
            st.rerun()
        return
    data = PrivateData(session)
    pages = ("Dashboard", "My Finances", "Market Explorer", "Business Explorer",
             "Compare Opportunities", "AI Planner", "Saved Plans", "My Profile")
    if "next_page" in st.session_state:
        st.session_state["navigation"] = st.session_state.pop("next_page")
    with st.sidebar:
        st.title("WealthPath AI")
        page = st.radio("Workspace", pages, key="navigation")
        st.divider()
        st.caption(session["user"].get("email", "Signed in"))
        if st.button("Log out", width="stretch"):
            auth.logout(session)
            st.session_state.clear()
            st.rerun()
    if notice := st.session_state.pop("notice", None):
        st.success(notice)
    try:
        profile = data.profile()
        currency = profile.get("currency", "PKR")
        if page in ("Dashboard", "My Finances", "My Profile", "AI Planner"):
            records = data.finances()
            try:
                schedule = data.schedule()
            except ServiceError as exc:
                if "supabase_schema.sql" not in str(exc):
                    raise
                schedule = None
                st.warning("Run the updated supabase_schema.sql in Supabase to enable upcoming payments and readiness.")
        if page in ("Dashboard", "AI Planner"):
            totals = summarize(records)
            readiness = (assess_readiness(records, schedule, profile, totals=totals, shock=profile.get("stress_expense"))
                         if schedule is not None else None)
        if page == "Dashboard":
            dashboard(records, totals, currency, profile, readiness)
        elif page == "My Finances":
            hero("My Finances", "Record money already received or spent, and plan what comes next.")
            if schedule is None:
                record_editor(data, records, currency)
            else:
                ledger_tab, schedule_tab = st.tabs(["Ledger", "Upcoming bills and income"])
                with ledger_tab:
                    record_editor(data, records, currency)
                with schedule_tab:
                    schedule_editor(data, schedule, records, currency)
        elif page == "Market Explorer":
            market_explorer(currency)
        elif page == "Business Explorer":
            business_explorer(currency)
        elif page == "Compare Opportunities":
            comparison(currency)
        elif page == "AI Planner":
            planner(data, totals, profile, readiness, lambda savings: assess_readiness(
                records, schedule, profile, totals=totals, savings_override=savings, shock=profile.get("stress_expense")))
        elif page == "Saved Plans":
            saved_plans(data)
        else:
            profile_editor(data, profile, records, schedule)
    except ServiceError as exc:
        st.error(str(exc))


main()

