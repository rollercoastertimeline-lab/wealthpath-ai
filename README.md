# WealthPath AI

WealthPath AI helps salaried earners, first-time investors, and aspiring small-business owners understand how much they can commit after reserves and obligations. It combines a private ledger with an agent that researches financial investments and businesses, runs reproducible scenarios, and saves the result with its evidence.

## What you can do

- Track income, categories, expenses, savings, emergency reserves, debt, and goals in a private PKR-first ledger.
- Plan upcoming bills and income in My Finances. Financial Readiness forecasts cash at 30, 60 and 90 days, protects reserves and obligations, and can recommend waiting.
- Explore historical prices and volatility from Yahoo Finance and CoinGecko. Read original publisher headlines with lightweight sentiment labels.
- Estimate business revenue, costs, break-even and payback from your own quotes, or test investment returns after fees.
- Ask a Groq agent to research a business, investment, or opportunity comparison. Inspect executed tools and citations, save the report, and compare two saved versions.

## Architecture

```mermaid
flowchart LR
    User[Browser] <--> App[Streamlit]
    App <--> Auth[Supabase Auth]
    App -->|User JWT| DB[PostgREST and PostgreSQL RLS]
    App --> Agent[Bounded Python agent]
    Agent <-->|Tool calls and results| Groq[Groq]
    Agent --> Finance[User financial summary and Python calculators]
    Agent --> Markets[Yahoo Finance, CoinGecko and publisher RSS]
    Agent --> RAG[FAISS semantic retrieval]
    Docs[Public PDFs and web text] --> Extract[PyPDF and overlapping chunks]
    Extract --> Embed[MiniLM Sentence Transformer]
    Embed --> RAG
```

Streamlit renders the app. Requests connects to Supabase Auth, PostgREST and public providers. Pandas and Plotly render interactive views. NumPy handles volatility and vector arrays. Pydantic validates the model's tool arguments.

### Function calling

The agent sends Groq an allowlist of functions and their JSON schemas. Groq chooses tools and supplies typed arguments. Python validates and executes each call and feeds the result back to Groq. When research ends, Python builds the report from tool results, the readiness snapshot, and source-linked excerpts. It checks scenario arithmetic, quote units, currency conversions and evidence references before display. The UI shows tool outcomes and source links. The authenticated data client stays in Streamlit and the agent receives scoped account summaries.

For gold, the report distinguishes GC futures quoted in USD per troy ounce, the notional value of the standard 100-ounce contract, ETF share prices, and local physical gold quotes. Cross-currency figures require a dated provider rate. SMEDA case study figures remain historical, and modeled costs and budgets are labeled as hypothetical. Earlier saved records can be refreshed for current verified figures.

### RAG and citations

`knowledge_base/sources.json` identifies public sources from SMEDA, CFPB, and SEC Investor.gov. The ingestion script fetches documents, extracts PDFs one page at a time, and creates overlapping chunks. Sentence Transformers maps each chunk and query into normalized numeric vectors that represent meaning. FAISS uses inner product on normalized vectors to rank chunks by cosine similarity. The model sees only retrieved passages and assigned source IDs. Citations link to the original document and physical PDF page where available. When a source cannot be downloaded or extracted, ingestion can use independently written, source-linked notes from `knowledge_base/source_notes.json`. These passages are labeled in the report. Rerun ingestion to pick up the originals when they become available.

### Persistence and access control

`profiles` holds currency, location, goals and risk preferences. `finance_records` stores ledger transactions and planning settings. `plans` stores reports, calculations, citations, and activity. Each row has an owner linked to Supabase Auth. PostgreSQL RLS enforces the owner on selection, insertion, update and deletion. Every private request uses the current user's access token. Streamlit stores access and refresh tokens in that browser session and clears private widget state on logout. A fresh browser session can require sign-in again.

The opening savings entry is an end-of-day snapshot. Current savings add only later transactions. Reserve and obligations are deductions for the available-capital estimate and the optional budget cap applies after them. Enter income and recurring expenses as they occur. Projections repeat the recorded current-month surplus. The selected currency applies to all ledger entries.

## Local setup on Windows

1. Install Python 3.12. Open PowerShell in this directory and run the following. If using the prepared uv environment in this workspace, skip creating it and use `.venv/Scripts/uv.exe pip install --python .venv312/Scripts/python.exe -r requirements.txt` to reinstall dependencies if needed.

   ```powershell
   py -3.12 -m venv .venv312
   .venv312/Scripts/python.exe -m pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` if the file is absent. Supply your Supabase project URL and publishable key. Create a Groq API key and put it in `GROQ_API_KEY`. Set `GROQ_MODEL` if you want another currently available tool-capable model. The default is `openai/gpt-oss-20b`. Keep `.env` and Streamlit secrets out of Git. [Groq tool use](https://console.groq.com/docs/tool-use/overview)
3. In the [Supabase dashboard](https://supabase.com/dashboard), open your project and go to **SQL Editor → New query**. Copy the entire contents of [supabase_schema.sql](supabase_schema.sql) into the query, click **Run**, and look for success. In **Table Editor**, confirm `profiles`, `finance_records`, and `plans` exist. In **Authentication**, enable the Email provider and signups. With email confirmation enabled, sign up, click the confirmation email link, and then sign in manually. The built-in SMTP service is rate-limited and can restrict recipients. Configure custom SMTP for public signup if needed. [Supabase password authentication](https://supabase.com/docs/guides/auth/passwords)
4. Build and evaluate retrieval from the repository root. If a source blocks automated downloads, open its URL in a browser, save the original to `knowledge_base/downloads/` using the filename in the manifest, then rerun ingestion. For the website source, the downloader extracts its main text. First run also downloads the embedding model.

   ```powershell
   .venv312/Scripts/python.exe -m scripts.ingest
   .venv312/Scripts/python.exe -m scripts.evaluate_rag
   .venv312/Scripts/python.exe -m streamlit run app.py
   ```

5. Open the local URL printed by Streamlit, normally [localhost:8501](http://localhost:8501). If you change `.env`, restart the server.

For local email confirmation, set **Supabase → Authentication → URL Configuration → Site URL** to the local Streamlit URL while testing locally. Update it to the production URL before sharing the live app.

## Run the checks

```powershell
.venv312/Scripts/python.exe -m unittest discover -s tests -v
.venv312/Scripts/python.exe -m scripts.evaluate_rag
.venv312/Scripts/python.exe -m scripts.smoke_live --agent
.venv312/Scripts/python.exe -m scripts.smoke_live --comparison
```

The unit and Streamlit tests cover calculations, financial readiness, the agent loop, sign-in and signup screens, mocked signed-in navigation, and chart rendering. The public smoke test uses actual providers and Groq. To verify RLS and scheduled payment posting, run [scripts/check_isolation.sql](scripts/check_isolation.sql) in a new Supabase SQL Editor query after installing the schema. The test rolls back its temporary identities and rows.

For hosted testing, create two disposable confirmed users in **Supabase → Authentication → Users → Add user**. Run `python -m scripts.check_accounts` in the active virtual environment and enter both accounts at the prompts. The script tests live login, CRUD, and attempts to access the first user's rows as the second user, then removes its fixture rows and signs out. To verify the email signup flow in a browser, register and confirm a fresh account, add a ledger item, then restart Streamlit and log back in to check persistence.

### Verification

The baseline live checks covered Streamlit sign-in and logout, hosted persistence, two-account RLS, Yahoo Finance and CoinGecko history, CNBC and Dawn headlines, a Groq-generated milk-shop report saved through the planner, and a cited milk-shop versus gold comparison. Email-based confirmation and the Community Cloud build require a check in your deployment.

## Financial Readiness on an existing installation

1. Rerun the complete updated [supabase_schema.sql](supabase_schema.sql) in **Supabase → SQL Editor → New query → Run**. The migration adds planning preferences, a private schedule table, and a payment-posting function to the existing installation.
2. Under **My Finances**, enter your opening cash balance, current emergency earmark and outstanding obligation balances. Scroll to **Upcoming money and bills** to add a one-time or monthly item. Link a payment to its outstanding obligation when it is already part of that balance. Use **Record as paid** or **Record as received** from the schedule instead of entering the same transaction manually.
3. Under **My Profile**, enter your investment horizon, add any additional liquidity needs, and confirm your inputs are complete. Use the dashboard to review low points in cash, possible allocations, and the savings roadmap.
4. Rebuild the public knowledge index with `.venv312/Scripts/python.exe -m scripts.ingest` to add the CFPB cash-flow and emergency savings guidance. Run `.venv312/Scripts/python.exe -m scripts.evaluate_rag` to check retrieval.

The forecast reserves funds for bills even when expected pay could cover them. Only the next receipt you confirm counts on the confirmed track. Monthly trends are based on recorded history and may miss irregular spending. Three months of typical essential expenses, the 15%/30%/45% scenario rates, and the stress shocks are transparent application policies. Risk tolerance, holding period, liquidity, and scenario losses can lower allocations to zero. Draft research becomes stale when the deterministic plan changes, and saved reports retain their original readiness snapshot.

The updated build passed 24 automated tests and retrieved the expected source first in all five RAG evaluation questions. A live planner check cited public guidance and advised postponement for a synthetic account facing a cash shortfall. The hosted schedule test verified two-account isolation, debt reduction, and protection against posting a bill twice.

## GitHub and Streamlit Community Cloud

1. Sign in at [GitHub](https://github.com/new) and create an empty repository named `wealthpath-ai`. Leave the README and gitignore setup unchecked. In this project folder, initialize and review the revision before pushing.

   ```powershell
   git init -b main
   git check-ignore --no-index .env .streamlit/secrets.toml .venv312/Scripts/python.exe knowledge_base/index/public.npz
   git add --all
   git diff --cached --name-only
   git commit -m "Build WealthPath AI"
   git remote add origin https://github.com/YOUR-USERNAME/wealthpath-ai.git
   git push -u origin main
   ```

   Review the staging list before committing. The example files `.env.example` and `.streamlit/secrets.example.toml` contain placeholders. Keep the actual credentials, local virtual environments, downloaded documents, and generated FAISS cache out of Git. If the project is already initialized, inspect `git status` and `git remote -v` before setting the remote or pushing. [GitHub upload instructions](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)
2. Sign in to [Streamlit Community Cloud](https://share.streamlit.io/) with GitHub, choose **Create app** and select your repository, the `main` branch and `app.py`. Pick any available free `.streamlit.app` subdomain.
3. In **Advanced settings**, select **Python 3.12** and paste your actual values into **Secrets**, using the [template](.streamlit/secrets.example.toml) below. Use the URL and publishable key for the existing Supabase project to retain its records. Use a fresh Groq key if the previous key was shared. Save the settings. Click **Deploy** only when ready to publish. [Community Cloud deployment](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Production secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

   ```toml
   SUPABASE_URL = "https://your-project.supabase.co"
   SUPABASE_KEY = "your_publishable_key"
   GROQ_API_KEY = "your_groq_key"
   GROQ_MODEL = "openai/gpt-oss-20b"
   ```

4. After deployment, set **Supabase → Authentication → URL Configuration → Site URL** to your deployed app URL. The first knowledge-base request downloads the public MiniLM model and builds the FAISS index from the tracked source manifest. Publisher downloads may fall back to the tracked source-linked notes. Verify sign-in, email confirmation, Market Explorer, and a planner request that retrieves a citation. Check the Community Cloud logs for dependency, model-download, or memory errors.

## Limits

Market prices are latest available provider observations and can be delayed or cached. Gold futures are a reference benchmark. Local physical and retail costs depend on quotes, taxes and spreads. News sentiment describes headline language and cannot predict price direction. Historical feasibility studies are dated cases. Scenarios are educational assumptions. The app does not forecast prices, place trades, or ingest private uploads. Community Cloud cold starts can require model download and index rebuild. Live availability depends on provider and Groq quotas.

[Demo script](DEMO_SCRIPT.md) · [Viva questions](VIVA_QUESTIONS.md) · [Code explanation](CODE_EXPLANATION.md)


