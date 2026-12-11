from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
import math
import re
from urllib.parse import unquote, urlsplit

import numpy as np
import requests

ASSETS = {
    "Gold futures": "GC=F", "Bitcoin": "BTC-USD", "Ethereum": "ETH-USD",
    "Solana": "SOL-USD", "USD/PKR": "PKR=X", "Apple": "AAPL", "S&P 500": "^GSPC",
    "KSE-100 index (if available)": "^KSE", "Crude oil futures": "CL=F",
}
CRYPTO = {"BTC-USD": "bitcoin", "ETH-USD": "ethereum", "SOL-USD": "solana"}
PERIODS = {"1mo": 30, "3mo": 90, "6mo": 180, "1y": 365}
GOLD_SPEC = {"title": "CME Group — standard GC Gold Futures contract specifications",
             "url": "https://www.cmegroup.com/market-regulation/files/gold-futures-and-options-fact-card.pdf#page=2"}
GOLD_ETF = {"title": "State Street — SPDR Gold Shares product information",
            "url": "https://www.ssga.com/us/en/individual/etfs/spdr-gold-shares-gld"}
OIL_SPEC = {"title": "CME Group — WTI Crude Oil Futures price quotation",
            "url": "https://www.cmegroup.com/trading/files/WTI-Fact-Card.pdf#page=2"}


def instrument(symbol):
    if symbol == "GC=F":
        return "Gold futures benchmark", "troy ounce"
    if symbol == "CL=F":
        return "Futures benchmark", "barrel"
    if symbol in {"GLD", "IAU", "GLDM", "SGOL", "SPY", "QQQ", "VOO", "VTI"}:
        return "Exchange-traded fund or trust", "share"
    if symbol.endswith("=F"):
        return "Futures benchmark", None
    if symbol in CRYPTO or symbol.endswith("-USD"):
        return "Cryptocurrency", symbol.split("-")[0]
    if symbol.endswith("=X"):
        return "FX reference", "USD" if len(symbol) == 5 else symbol[:3]
    if symbol.startswith("^"):
        return "Market index", "index point"
    return "Listed security", "share"


def exchange_rate(history_provider, base, quote, *, as_of=None):
    # Yahoo's shorthand PKR=X is USD/PKR, quoted in PKR per USD.
    inverse = quote == "USD" and base == "PKR"
    symbol = "PKR=X" if {base, quote} == {"USD", "PKR"} else f"{base}{quote}=X"
    data = history_provider(symbol, "1mo")
    expected_currency = "PKR" if inverse else quote
    if data["symbol"] != symbol or data["currency"] != expected_currency or not data["rows"]:
        raise ValueError("No verified exchange-rate quote for this currency pair.")
    row = data["rows"][-1]
    timestamp = row.get("bar_timestamp") or row["date"]
    observed = datetime.fromisoformat(row["date"]).date()
    age = ((as_of or datetime.now(timezone.utc).date()) - observed).days
    rate = Decimal(str(row["close"]))
    if (not rate.is_finite() or rate <= 0 or not 0 <= age <= 7
            or not matches_fx_source(data.get("source"), data.get("url", ""), symbol)):
        raise ValueError("Exchange-rate observation is invalid, stale, or lacks a source.")
    return {"base": base, "quote": quote, "rate": str(1 / rate if inverse else rate),
            "timestamp": timestamp, "source": data["source"], "url": data["url"],
            "provider_symbol": symbol, "provider_rate": str(rate), "inverted": inverse}


def matches_fx_source(source, url, symbol):
    parsed = urlsplit(url)
    return (source == "Yahoo Finance" and parsed.scheme == "https" and parsed.hostname == "finance.yahoo.com"
            and unquote(parsed.path).rstrip("/") == f"/quote/{symbol}/history")


def convert_money(amount, base, quote, history_provider):
    value = Decimal(str(amount))
    if not value.is_finite() or value < 0 or not all(re.fullmatch("[A-Z]{3}", code) for code in (base, quote)):
        raise ValueError("Use a nonnegative amount and valid source and target currency codes.")
    rate = exchange_rate(history_provider, base, quote) if base != quote else None
    converted = value if rate is None else value * Decimal(rate["rate"])
    return {"amount": str(value), "base": base, "quote": quote,
            "converted": str(converted.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)), "fx": rate}


def quote_quantity(amount, currency, data, history_provider):
    stats = statistics(data)
    kind, unit = instrument(stats["symbol"])
    price = Decimal(str(stats["price"]))
    if kind in {"Gold futures benchmark", "Futures benchmark", "Market index"}:
        raise ValueError("A benchmark does not establish a purchasable quantity or margin requirement.")
    if not re.fullmatch("[A-Z]{3}", stats["currency"]) or not price.is_finite() or price <= 0:
        raise ValueError("A verified quote and quote currency are needed to calculate quantity.")
    conversion = convert_money(amount, currency, stats["currency"], history_provider)
    value = Decimal(str(amount))
    if conversion["fx"]:
        value *= Decimal(conversion["fx"]["rate"])
    quantity = (value / price).quantize(Decimal(".00000001"), rounding=ROUND_DOWN)
    return {"symbol": stats["symbol"], "instrument": kind, "unit": unit, "unit_price": str(price),
            "quote_currency": stats["currency"], "timestamp": stats["timestamp"], "budget": conversion,
            "quantity": str(quantity)}


def coingecko(symbol, period):
    from collections import defaultdict
    coin = CRYPTO[symbol]
    endpoint = f"https://api.coingecko.com/api/v3/coins/{coin}/market_chart"
    response = requests.get(endpoint, params={"vs_currency": "usd", "days": min(365, PERIODS[period] + 1)}, timeout=10)
    response.raise_for_status()
    payload = response.json()
    dates = defaultdict(dict)
    volumes = dict(payload.get("total_volumes", []))
    for millis, price in payload["prices"]:
        if not math.isfinite(price):
            continue
        timestamp = datetime.fromtimestamp(millis / 1000, timezone.utc)
        volume = volumes.get(millis)
        dates[timestamp.date().isoformat()] = {
            "date": timestamp.isoformat(), "close": price,
            "volume": volume if volume is not None and math.isfinite(volume) else None,
        }
    if not dates:
        raise ValueError("CoinGecko did not return observations.")
    return {"symbol": symbol, "currency": "USD", "source": "CoinGecko",
            "url": f"https://www.coingecko.com/en/coins/{coin}", "rows": list(dates.values())}


def history(symbol, period="6mo"):
    symbol = symbol.strip().upper()
    if not re.fullmatch(r"[A-Z0-9^][A-Z0-9.^=\-]{0,19}", symbol) or period not in PERIODS:
        raise ValueError("Enter a supported ticker symbol and range.")
    if symbol in CRYPTO:
        try:
            return coingecko(symbol, period)
        except (requests.RequestException, KeyError, ValueError):
            pass
    try:
        import yfinance as yf
        ticker = yf.Ticker(symbol)
        frame = ticker.history(period=period, auto_adjust=False, timeout=10, raise_errors=True)
        rows = []
        for timestamp, row in frame.iterrows():
            close = float(row["Close"])
            if not math.isfinite(close):
                continue
            volume = float(row.get("Volume", 0))
            rows.append({"date": timestamp.date().isoformat(), "bar_timestamp": timestamp.isoformat(), "close": close,
                         "volume": volume if math.isfinite(volume) and volume > 0 else None})
        if not rows:
            raise ValueError("No current observations.")
        return {"symbol": symbol, "currency": ticker.history_metadata.get("currency") or "Unavailable",
                "source": "Yahoo Finance", "url": f"https://finance.yahoo.com/quote/{symbol}/history/",
                "rows": rows}
    except Exception:
        pass
    try:
        # Yahoo exposes chart data independently of yfinance's session setup.
        response = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                                params={"range": period, "interval": "1d"}, timeout=10,
                                headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        chart = response.json()["chart"]["result"][0]
        quote = chart["indicators"]["quote"][0]
        volumes = quote.get("volume") or [None] * len(chart["timestamp"])
        rows = [{"date": datetime.fromtimestamp(ts, timezone.utc).date().isoformat(),
                 "bar_timestamp": datetime.fromtimestamp(ts, timezone.utc).isoformat(),
                 "close": price, "volume": volume if volume and math.isfinite(volume) else None}
                for ts, price, volume in zip(chart["timestamp"], quote["close"], volumes)
                if price is not None and math.isfinite(price)]
        if not rows:
            raise ValueError("No current observations.")
        return {"symbol": symbol, "currency": chart["meta"].get("currency") or "Unavailable",
                "source": "Yahoo Finance", "url": f"https://finance.yahoo.com/quote/{symbol}/history/",
                "rows": rows}
    except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError(f"Market data for {symbol} is currently unavailable from the configured providers.") from exc


def statistics(data):
    rows = data["rows"]
    last = rows[-1]
    dates = [datetime.fromisoformat(row["date"]).date() for row in rows]
    prices = np.array([row["close"] for row in rows], dtype=float)

    def change(days):
        target = dates[-1] - timedelta(days=days)
        prior = [i for i, day in enumerate(dates) if day <= target]
        if not prior or not prices[prior[-1]]:
            return None
        return round(float((prices[-1] / prices[prior[-1]] - 1) * 100), 2)

    daily = round(float((prices[-1] / prices[-2] - 1) * 100), 2) if len(prices) >= 2 and prices[-2] else None
    volatility = None
    observations = 365 if data["symbol"] in CRYPTO or data["symbol"].endswith("-USD") else 252
    if len(prices) >= 3 and (prices > 0).all():
        volatility = round(float(np.std(np.diff(np.log(prices)), ddof=1) * np.sqrt(observations) * 100), 2)
    kind, unit = instrument(data["symbol"])
    result = {"symbol": data["symbol"], "currency": data["currency"], "price": last["close"],
            "instrument": kind, "quote_unit": unit,
            "timestamp": last["date"], "volume": last["volume"], "daily_change_pct": daily,
            "weekly_change_pct": change(7), "monthly_change_pct": change(30),
            "annualized_volatility_pct": volatility, "observations": len(rows),
            "note": "Latest provider observation, potentially delayed or cached. Daily change uses prior observation."}
    if data["symbol"] == "GC=F":
        if data["currency"] != "USD" or not math.isfinite(last["close"]) or last["close"] <= 0:
            raise ValueError("GC=F provider currency conflicts with the USD contract specification.")
        # The provider can return binary float noise for a dollar-and-cent quote.
        price = Decimal(str(last["close"])).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
        result["price"] = float(price)
        result["contract_troy_ounces"] = 100
        result["notional_usd"] = str(price * 100)
    return result


def risk_notes(symbol):
    if symbol in CRYPTO or symbol.endswith("-USD"):
        return "Crypto markets trade continuously. Exchange custody, liquidity, price gaps and local restrictions can affect outcomes."
    if symbol.endswith("=F"):
        return "This futures benchmark can diverge from local physical prices. Contract rolls, leverage and currency costs matter."
    if symbol.endswith("=X"):
        return "The reference exchange rate can differ from dealer rates, spreads and remittance costs."
    return "Market price can fall. Consider liquidity, issuer concentration, trading fees and currency exposure."

