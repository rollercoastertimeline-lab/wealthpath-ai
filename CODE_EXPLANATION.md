# Code explanation

| File | Responsibilities |
| --- | --- |
| `app.py` | Streamlit navigation and forms. `main` renews auth and dispatches pages. `planner` runs the agent and `show_report` renders citations and activity. Public caches store shared provider data and RAG resources. |
| `config.py` | Loads local dotenv configuration and reads deployment secrets. |
| `database.py` | Sends requests to Supabase Auth and the Data API. `PrivateData` keeps the JWT and authenticated owner scoped to one server session. |
| `auth.py` | Implements password signup, login, expiry tracking, refresh-token exchange and logout. |
| `finance.py` | `summarize` combines cash flows and the opening snapshot, then calculates available capital and savings projections. |
| `readiness.py` | Finds observed monthly patterns, simulates confirmed and expected cash paths, protects obligations and liquidity, and computes bounded allocations and stress tests. |
| `readiness_ui.py` | Renders the Financial Readiness dashboard and recurring or one-time schedule forms. |
| `business.py` | Computes investment scenarios, business P&L, break-even, payback and capital affordability. |
| `market.py` | `history` fetches CoinGecko or Yahoo Finance data. `statistics` computes returns and annualized volatility from logged daily returns. |
| `news.py` | Fetches RSS feeds, strips markup, ranks headlines by keyword matches and assigns basic sentiment labels. |
| `rag.py` | Downloads public sources, extracts PDFs and web text, makes overlapping chunks, embeds them and searches FAISS. Metadata preserves source and physical page. |
| `tools.py` | Defines the allowlisted functions and Pydantic schemas. `ResearchTools.execute` validates model input before dispatch. |
| `agent.py` | `run_agent` calls Groq, dispatches tools, and collects the research evidence. |
| `report.py` | Builds reports from tool evidence and the readiness snapshot. Checks arithmetic, quote units, FX provenance, contradictions and source links before presentation. |
| `scripts/ingest.py` | Rebuilds cached vectors and prints source errors. |
| `scripts/evaluate_rag.py` | Checks whether four representative queries retrieve the expected public documents among the first four results. |
| `scripts/smoke_live.py` | Checks provider data and can exercise a live Groq task with calculator and RAG tools. |
| `scripts/check_accounts.py` | Checks hosted login, persistence, and RLS with two disposable user accounts. |
| `tests/test_core.py` | Offline tests for ledger calculations, business and investment scenarios, news, chunks and the tool loop. |
| `tests/test_ui.py` | Tests Streamlit login and signup screens, chart rendering, and signed-in routes with mocked account data. |

`supabase_schema.sql` creates the private tables, constraints, grants and owner policies. `scripts/check_isolation.sql` exercises these policies with two temporary identities in a rolled-back transaction.

