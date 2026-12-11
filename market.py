from datetime import datetime, timedelta, timezone
import math
import re

import numpy as np
import requests

ASSETS = {
    "Gold futures": "GC=F", "Bitcoin": "BTC-USD", "Ethereum": "ETH-USD",
    "Solana": "SOL-USD", "USD/PKR": "PKR=X", "Apple": "AAPL", "S&P 500": "^GSPC",
    "KSE-100 index (if available)": "^KSE", "Crude oil futures": "CL=F",
}
CRYPTO = {"BTC-USD": "bitcoin", "ETH-USD": "ethereum", "SOL-USD": "solana"}
PERIODS = {"1mo": 30, "3mo": 90, "6mo": 180, "1y": 365}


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
            rows.append({"date": timestamp.date().isoformat(), "close": close,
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
    return {"symbol": data["symbol"], "currency": data["currency"], "price": last["close"],
            "timestamp": last["date"], "volume": last["volume"], "daily_change_pct": daily,
            "weekly_change_pct": change(7), "monthly_change_pct": change(30),
            "annualized_volatility_pct": volatility, "observations": len(rows),
            "note": "Latest provider observation, potentially delayed or cached. Daily change uses prior observation."}


def risk_notes(symbol):
    if symbol in CRYPTO or symbol.endswith("-USD"):
        return "Crypto markets trade continuously. Exchange custody, liquidity, price gaps and local restrictions can affect outcomes."
    if symbol.endswith("=F"):
        return "This futures benchmark can diverge from local physical prices. Contract rolls, leverage and currency costs matter."
    if symbol.endswith("=X"):
        return "The reference exchange rate can differ from dealer rates, spreads and remittance costs."
    return "Market price can fall. Consider liquidity, issuer concentration, trading fees and currency exposure."

