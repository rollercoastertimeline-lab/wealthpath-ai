# WealthPath AI demo

**Target length: 4 minutes 20 seconds.** Open the deployed app and prewarm the RAG index. Prepare one test account, a second test account, and a saved example. Use demonstration amounts and keep the Secrets panel off camera.

| Time | On screen | Narration |
| --- | --- | --- |
| 0:00–0:30 | Login page and dashboard | “Salaried earners often know their savings balance but have trouble estimating how much they can invest or spend on a business. WealthPath first calculates available capital, then researches options with evidence.” |
| 0:30–1:15 | Sign in, add an expense, return to the dashboard | “Income, expenses, savings, debt, and emergency reserves are stored in Supabase. This expense updates cash flow and available capital. An opening balance counts transactions only after its snapshot date.” |
| 1:15–1:50 | Load gold in Market Explorer and show one publisher headline | “This is the latest provider observation with a timestamp. Gold futures are a benchmark. Here are historical prices, volatility, and the original source link. Sentiment describes the headline language.” |
| 1:50–2:25 | Change the selling price in the milk shop calculator | “The calculator takes supplier quotes and sales assumptions. Python recomputes profit, break-even volume and payback when I change the selling price.” |
| 2:25–3:30 | Submit the sample prompt and show tool activity and a real PDF page | “Groq chooses the tools. Python validates and executes them, and Groq receives the results before choosing its next step. The milk shop information comes from a public SMEDA PDF. Sentence Transformers embeds the query and FAISS retrieves the closest passages. This link opens the original PDF page.” |
| 3:30–4:20 | Save the report, open it from Saved Plans, sign into the second account | “The report keeps the assumptions, calculations and sources. The second account sees only its own records. Supabase applies row-level security to all three private tables.” |

### Sample prompt

> Compare a milk shop with a hypothetical gold investment for a PKR 150,000 budget. Use my ledger to check affordability. For the shop assume PKR 100,000 upfront, PKR 160 per litre purchase cost, PKR 195 selling price, 30 litres per day, 26 operating days, PKR 15,000 rent and PKR 6,000 electricity per month. Use the business calculator and cite SMEDA. Compare liquidity, potential losses and time commitment.

If research takes longer than the demo slot, show the pre-run report and its recorded tool results while the new request completes.

