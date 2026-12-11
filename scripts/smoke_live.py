"""Checks public integrations and autonomous Groq work without accessing any user account."""
import argparse
from datetime import date
from functools import lru_cache
from groq import Groq

from agent import run_agent
from config import setting
from finance import summarize
import market
import news
import rag
from tools import ResearchTools


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", action="store_true")
    parser.add_argument("--comparison", action="store_true", help="Run a milk-shop versus gold comparison")
    args = parser.parse_args()
    history = lru_cache(maxsize=10)(market.history)
    data = history("GC=F", "6mo")
    print("Gold benchmark provider:", data["source"], "| observations:", len(data["rows"]))
    articles = news.headlines()
    if not articles:
        raise RuntimeError("No RSS feeds returned articles.")
    print("RSS articles:", len(articles), "| publishers:", sorted({row["publisher"] for row in articles}))
    model = rag.embedder()
    index = rag.load(model)
    if not args.agent and not args.comparison:
        return

    records = []
    required = {"search_knowledge_base", "calculate_business_profit"}
    prompt = ("For this hypothetical PKR 150,000 example, research a milk shop using public sources. "
              "Assume PKR 100,000 startup cost, a PKR 160 purchase price per litre, PKR 195 selling price, "
              "30 litres daily, 26 days monthly, and PKR 15,000 monthly rent. "
              "Use the business calculator and cite the document evidence.")
    if args.comparison:
        day = date.today().isoformat()
        amounts = {"opening": 150000, "reserve": 30000, "debt": 10000}
        records = [{"kind": kind, "amount": amount, "entry_date": day} for kind, amount in amounts.items()]
        prompt += (" Then compare the shop to a PKR 100,000 gold investment using the synthetic account's "
                   "available capital. Retrieve the original gold benchmark and historical volatility. "
                   "Use compare_opportunities to check affordability.")
        required.update({"get_market_price", "compare_opportunities"})
    research = ResearchTools(summarize(records), {"currency": "PKR", "country": "Pakistan"},
                             history, lambda q: news.search(articles, q),
                             lambda q: rag.search(model, index, q))
    report = run_agent(Groq(api_key=setting("GROQ_API_KEY"), timeout=35),
                       setting("GROQ_MODEL", "openai/gpt-oss-20b"), prompt, research,
                       lambda name, status: print(name, status, flush=True))
    successful = {row["tool"] for row in report["activity"] if row["status"] == "Completed"}
    assert required <= successful, f"Missing successful tools: {required - successful}"
    assert report["sources"] and any(f"[{sid}]" in report["text"] for sid in report["sources"])
    print(f"Groq generated a cited report using {len(successful)} successful tool types.")


if __name__ == "__main__":
    main()

