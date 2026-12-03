"""
app/modules/finance/ticker_resolver.py
Enterprise Ticker & Entity Resolution Engine
Maps natural-language company names, indices, and aliases to canonical exchange tickers.
"""

import re
from typing import Optional, Tuple
from app.modules.finance.schemas import AssetType

# =========================================================================
# CANONICAL TICKER REGISTRY (Indian Equities, Indices, US Blue-chips, Crypto)
# Key: Normalized lowercase alias -> Value: (canonical_symbol, display_name, exchange, currency, asset_type)
# =========================================================================

EQUITY_REGISTRY: dict[str, Tuple[str, str, str, str, AssetType]] = {
    # ------------------ Major Indian Indices ------------------
    "nifty": ("^NSEI", "NIFTY 50", "NSE", "INR", AssetType.INDEX),
    "nifty 50": ("^NSEI", "NIFTY 50", "NSE", "INR", AssetType.INDEX),
    "nifty50": ("^NSEI", "NIFTY 50", "NSE", "INR", AssetType.INDEX),
    "sensex": ("^BSESN", "BSE SENSEX", "BSE", "INR", AssetType.INDEX),
    "bse sensex": ("^BSESN", "BSE SENSEX", "BSE", "INR", AssetType.INDEX),
    "bank nifty": ("^NSEBANK", "NIFTY BANK", "NSE", "INR", AssetType.INDEX),
    "banknifty": ("^NSEBANK", "NIFTY BANK", "NSE", "INR", AssetType.INDEX),
    "nifty it": ("^CNXIT", "NIFTY IT", "NSE", "INR", AssetType.INDEX),
    "nifty auto": ("^CNXAUTO", "NIFTY AUTO", "NSE", "INR", AssetType.INDEX),
    "nifty metal": ("^CNXMETAL", "NIFTY METAL", "NSE", "INR", AssetType.INDEX),
    "nifty pharma": ("^CNXPHARMA", "NIFTY PHARMA", "NSE", "INR", AssetType.INDEX),
    "nifty midcap": ("NIFTY_MIDCAP_100.NS", "NIFTY MIDCAP 100", "NSE", "INR", AssetType.INDEX),

    # ------------------ Top Indian Equities (NSE) ------------------
    "reliance": ("RELIANCE.NS", "Reliance Industries Limited", "NSE", "INR", AssetType.EQUITY),
    "reliance industries": ("RELIANCE.NS", "Reliance Industries Limited", "NSE", "INR", AssetType.EQUITY),
    "ril": ("RELIANCE.NS", "Reliance Industries Limited", "NSE", "INR", AssetType.EQUITY),

    "tcs": ("TCS.NS", "Tata Consultancy Services Limited", "NSE", "INR", AssetType.EQUITY),
    "tata consultancy": ("TCS.NS", "Tata Consultancy Services Limited", "NSE", "INR", AssetType.EQUITY),

    "hdfc": ("HDFCBANK.NS", "HDFC Bank Limited", "NSE", "INR", AssetType.EQUITY),
    "hdfc bank": ("HDFCBANK.NS", "HDFC Bank Limited", "NSE", "INR", AssetType.EQUITY),

    "icici": ("ICICIBANK.NS", "ICICI Bank Limited", "NSE", "INR", AssetType.EQUITY),
    "icici bank": ("ICICIBANK.NS", "ICICI Bank Limited", "NSE", "INR", AssetType.EQUITY),

    "infosys": ("INFY.NS", "Infosys Limited", "NSE", "INR", AssetType.EQUITY),
    "infy": ("INFY.NS", "Infosys Limited", "NSE", "INR", AssetType.EQUITY),

    "sbi": ("SBIN.NS", "State Bank of India", "NSE", "INR", AssetType.EQUITY),
    "state bank of india": ("SBIN.NS", "State Bank of India", "NSE", "INR", AssetType.EQUITY),
    "state bank": ("SBIN.NS", "State Bank of India", "NSE", "INR", AssetType.EQUITY),

    "itc": ("ITC.NS", "ITC Limited", "NSE", "INR", AssetType.EQUITY),

    "bharti airtel": ("BHARTIARTL.NS", "Bharti Airtel Limited", "NSE", "INR", AssetType.EQUITY),
    "airtel": ("BHARTIARTL.NS", "Bharti Airtel Limited", "NSE", "INR", AssetType.EQUITY),

    "l&t": ("LT.NS", "Larsen & Toubro Limited", "NSE", "INR", AssetType.EQUITY),
    "larsen": ("LT.NS", "Larsen & Toubro Limited", "NSE", "INR", AssetType.EQUITY),
    "larsen and toubro": ("LT.NS", "Larsen & Toubro Limited", "NSE", "INR", AssetType.EQUITY),

    "tata motors": ("TMCV.NS", "Tata Motors Limited", "NSE", "INR", AssetType.EQUITY),
    "tatamotors": ("TMCV.NS", "Tata Motors Limited", "NSE", "INR", AssetType.EQUITY),
    "tata motors cv": ("TMCV.NS", "Tata Motors Limited (Commercial Vehicles)", "NSE", "INR", AssetType.EQUITY),
    "tata motors pv": ("TMPV.NS", "Tata Motors Passenger Vehicles Limited", "NSE", "INR", AssetType.EQUITY),

    "tata steel": ("TATASTEEL.NS", "Tata Steel Limited", "NSE", "INR", AssetType.EQUITY),
    "tata power": ("TATAPOWER.NS", "Tata Power Company Limited", "NSE", "INR", AssetType.EQUITY),
    "tata tech": ("TATATECH.NS", "Tata Technologies Limited", "NSE", "INR", AssetType.EQUITY),
    "tata technologies": ("TATATECH.NS", "Tata Technologies Limited", "NSE", "INR", AssetType.EQUITY),

    "maruti": ("MARUTI.NS", "Maruti Suzuki India Limited", "NSE", "INR", AssetType.EQUITY),
    "maruti suzuki": ("MARUTI.NS", "Maruti Suzuki India Limited", "NSE", "INR", AssetType.EQUITY),

    "mahindra": ("M&M.NS", "Mahindra & Mahindra Limited", "NSE", "INR", AssetType.EQUITY),
    "m&m": ("M&M.NS", "Mahindra & Mahindra Limited", "NSE", "INR", AssetType.EQUITY),

    "bajaj finance": ("BAJFINANCE.NS", "Bajaj Finance Limited", "NSE", "INR", AssetType.EQUITY),
    "bajaj finserv": ("BAJAJFINSV.NS", "Bajaj Finserv Limited", "NSE", "INR", AssetType.EQUITY),
    "bajaj auto": ("BAJAJ-AUTO.NS", "Bajaj Auto Limited", "NSE", "INR", AssetType.EQUITY),

    "adani enterprises": ("ADANIENT.NS", "Adani Enterprises Limited", "NSE", "INR", AssetType.EQUITY),
    "adani ports": ("ADANIPORTS.NS", "Adani Ports and Special Economic Zone", "NSE", "INR", AssetType.EQUITY),
    "adani green": ("ADANIGREEN.NS", "Adani Green Energy Limited", "NSE", "INR", AssetType.EQUITY),
    "adani power": ("ADANIPOWER.NS", "Adani Power Limited", "NSE", "INR", AssetType.EQUITY),
    "adani": ("ADANIENT.NS", "Adani Enterprises Limited", "NSE", "INR", AssetType.EQUITY),

    "zomato": ("ZOMATO.NS", "Zomato Limited", "NSE", "INR", AssetType.EQUITY),
    "swiggy": ("SWIGGY.NS", "Swiggy Limited", "NSE", "INR", AssetType.EQUITY),
    "paytm": ("PAYTM.NS", "One 97 Communications Limited (Paytm)", "NSE", "INR", AssetType.EQUITY),
    "nykaa": ("NYKAA.NS", "FSN E-Commerce Ventures Limited (Nykaa)", "NSE", "INR", AssetType.EQUITY),
    "ola electric": ("OLAELEC.NS", "Ola Electric Mobility Limited", "NSE", "INR", AssetType.EQUITY),

    "irfc": ("IRFC.NS", "Indian Railway Finance Corporation", "NSE", "INR", AssetType.EQUITY),
    "rvnl": ("RVNL.NS", "Rail Vikas Nigam Limited", "NSE", "INR", AssetType.EQUITY),
    "suzlon": ("SUZLON.NS", "Suzlon Energy Limited", "NSE", "INR", AssetType.EQUITY),
    "ireda": ("IREDA.NS", "Indian Renewable Energy Dev Agency", "NSE", "INR", AssetType.EQUITY),
    "bhel": ("BHEL.NS", "Bharat Heavy Electricals Limited", "NSE", "INR", AssetType.EQUITY),
    "hal": ("HAL.NS", "Hindustan Aeronautics Limited", "NSE", "INR", AssetType.EQUITY),
    "bel": ("BEL.NS", "Bharat Electronics Limited", "NSE", "INR", AssetType.EQUITY),

    "wipro": ("WIPRO.NS", "Wipro Limited", "NSE", "INR", AssetType.EQUITY),
    "hcl tech": ("HCLTECH.NS", "HCL Technologies Limited", "NSE", "INR", AssetType.EQUITY),
    "tech mahindra": ("TECHM.NS", "Tech Mahindra Limited", "NSE", "INR", AssetType.EQUITY),

    "asian paints": ("ASIANPAINT.NS", "Asian Paints Limited", "NSE", "INR", AssetType.EQUITY),
    "titan": ("TITAN.NS", "Titan Company Limited", "NSE", "INR", AssetType.EQUITY),
    "ultratech": ("ULTRACEMCO.NS", "UltraTech Cement Limited", "NSE", "INR", AssetType.EQUITY),
    "sun pharma": ("SUNPHARMA.NS", "Sun Pharmaceutical Industries", "NSE", "INR", AssetType.EQUITY),
    "cipla": ("CIPLA.NS", "Cipla Limited", "NSE", "INR", AssetType.EQUITY),

    "mrf": ("MRF.NS", "MRF Limited", "NSE", "INR", AssetType.EQUITY),
    "vedanta": ("VEDL.NS", "Vedanta Limited", "NSE", "INR", AssetType.EQUITY),
    "jsw steel": ("JSWSTEEL.NS", "JSW Steel Limited", "NSE", "INR", AssetType.EQUITY),
    "hindalco": ("HINDALCO.NS", "Hindalco Industries Limited", "NSE", "INR", AssetType.EQUITY),
    "ntpc": ("NTPC.NS", "NTPC Limited", "NSE", "INR", AssetType.EQUITY),
    "power grid": ("POWERGRID.NS", "Power Grid Corporation of India", "NSE", "INR", AssetType.EQUITY),
    "coal india": ("COALINDIA.NS", "Coal India Limited", "NSE", "INR", AssetType.EQUITY),
    "ongc": ("ONGC.NS", "Oil & Natural Gas Corporation", "NSE", "INR", AssetType.EQUITY),

    # ------------------ Global Tech & US Equities ------------------
    "apple": ("AAPL", "Apple Inc.", "NASDAQ", "USD", AssetType.EQUITY),
    "aapl": ("AAPL", "Apple Inc.", "NASDAQ", "USD", AssetType.EQUITY),
    "microsoft": ("MSFT", "Microsoft Corporation", "NASDAQ", "USD", AssetType.EQUITY),
    "msft": ("MSFT", "Microsoft Corporation", "NASDAQ", "USD", AssetType.EQUITY),
    "google": ("GOOGL", "Alphabet Inc.", "NASDAQ", "USD", AssetType.EQUITY),
    "alphabet": ("GOOGL", "Alphabet Inc.", "NASDAQ", "USD", AssetType.EQUITY),
    "amazon": ("AMZN", "Amazon.com Inc.", "NASDAQ", "USD", AssetType.EQUITY),
    "amzn": ("AMZN", "Amazon.com Inc.", "NASDAQ", "USD", AssetType.EQUITY),
    "nvidia": ("NVDA", "NVIDIA Corporation", "NASDAQ", "USD", AssetType.EQUITY),
    "nvda": ("NVDA", "NVIDIA Corporation", "NASDAQ", "USD", AssetType.EQUITY),
    "tesla": ("TSLA", "Tesla Inc.", "NASDAQ", "USD", AssetType.EQUITY),
    "tsla": ("TSLA", "Tesla Inc.", "NASDAQ", "USD", AssetType.EQUITY),
    "meta": ("META", "Meta Platforms Inc.", "NASDAQ", "USD", AssetType.EQUITY),
    "netflix": ("NFLX", "Netflix Inc.", "NASDAQ", "USD", AssetType.EQUITY),

    # ------------------ Global Indices ------------------
    "sp500": ("^GSPC", "S&P 500", "INDEX", "USD", AssetType.INDEX),
    "s&p 500": ("^GSPC", "S&P 500", "INDEX", "USD", AssetType.INDEX),
    "nasdaq": ("^IXIC", "NASDAQ Composite", "INDEX", "USD", AssetType.INDEX),
    "dow jones": ("^DJI", "Dow Jones Industrial Average", "INDEX", "USD", AssetType.INDEX),

    # ------------------ Crypto & Commodities ------------------
    "bitcoin": ("BTC-USD", "Bitcoin", "CRYPTO", "USD", AssetType.CRYPTO),
    "btc": ("BTC-USD", "Bitcoin", "CRYPTO", "USD", AssetType.CRYPTO),
    "ethereum": ("ETH-USD", "Ethereum", "CRYPTO", "USD", AssetType.CRYPTO),
    "eth": ("ETH-USD", "Ethereum", "CRYPTO", "USD", AssetType.CRYPTO),
    "solana": ("SOL-USD", "Solana", "CRYPTO", "USD", AssetType.CRYPTO),
    "sol": ("SOL-USD", "Solana", "CRYPTO", "USD", AssetType.CRYPTO),
    "gold": ("GC=F", "Gold Futures", "COMEX", "USD", AssetType.COMMODITY),
    "silver": ("SI=F", "Silver Futures", "COMEX", "USD", AssetType.COMMODITY),
    "crude oil": ("CL=F", "Crude Oil Futures", "NYMEX", "USD", AssetType.COMMODITY),
}

# Reverse lookup by canonical symbol (e.g. HDFCBANK.NS -> HDFC Bank Limited)
_SYMBOL_INDEX: dict[str, Tuple[str, str, str, str, AssetType]] = {
    entry[0].upper(): entry for entry in EQUITY_REGISTRY.values()
}


class TickerResolver:
    """
    Silicon Valley standard entity parser & fuzzy ticker resolver.
    """

    @staticmethod
    def normalize_text(text: str) -> str:
        """Removes punctuation and extra whitespace for clean dictionary lookup."""
        clean = re.sub(r"[^\w\s\^\-\.]", " ", text.lower())
        return " ".join(clean.split())

    @classmethod
    def resolve_from_query(
        cls,
        query: str,
        allow_live_search: bool = False
    ) -> Optional[Tuple[str, str, str, str, AssetType]]:
        """
        Extracts company/asset entity from user natural language query and resolves to canonical ticker.
        Returns: (symbol, name, exchange, currency, asset_type) or None if no match.
        """
        norm_q = cls.normalize_text(query)

        # 0. Exact canonical symbol lookup (e.g. "HDFCBANK.NS", "^NSEI", "AAPL")
        upper_raw = query.strip().upper()
        if upper_raw in _SYMBOL_INDEX:
            return _SYMBOL_INDEX[upper_raw]

        # 1. Exact match in full query (e.g. "reliance")
        if norm_q in EQUITY_REGISTRY:
            return EQUITY_REGISTRY[norm_q]

        # 2. Check for longer phrases first (e.g. "tata motors" before "tata")
        sorted_keys = sorted(EQUITY_REGISTRY.keys(), key=lambda k: len(k), reverse=True)
        for key in sorted_keys:
            pattern = rf"\b{re.escape(key)}\b"
            if re.search(pattern, norm_q):
                return EQUITY_REGISTRY[key]

        # 3. Direct ticker symbol pattern matching (e.g. RELIANCE.NS, ^NSEI, AAPL, BTC-USD)
        direct_ticker_match = re.search(r"\b([A-Z0-9\^]{2,10}(\.NS|\.BO|-USD)?)\b", query)
        if direct_ticker_match:
            cand = direct_ticker_match.group(1).upper()
            if cand in _SYMBOL_INDEX:
                return _SYMBOL_INDEX[cand]
            if cand.endswith((".NS", ".BO")):
                return (cand, cand, "NSE" if cand.endswith(".NS") else "BSE", "INR", AssetType.EQUITY)
            if cand.startswith("^"):
                return (cand, cand, "INDEX", "INR", AssetType.INDEX)

        # 4. Dynamic Live Search Fallback (Only executed when explicitly allowed during quote fetch)
        if allow_live_search:
            cleaned = re.sub(
                r"\b(share|stock|equity|price|rate|quote|today|target|analysis|value|ka|ki|ke|kya|hai|kitna|aaj|current|live)\b",
                "",
                norm_q,
                flags=re.IGNORECASE
            ).strip()
            if cleaned and len(cleaned) >= 2:
                matches = cls._live_search_quotes(cleaned, limit=1)
                if matches:
                    return matches[0]

        return None

    @staticmethod
    def _live_search_quotes(query: str, limit: int = 6) -> list[tuple[str, str, str, str, AssetType]]:
        """Shared Yahoo Finance search helper normalizing exchange and currency."""
        matches: list[tuple[str, str, str, str, AssetType]] = []
        try:
            import yfinance as yf
            search_res = yf.Search(query)
            for top in (getattr(search_res, "quotes", None) or [])[:limit]:
                sym = top.get("symbol")
                if not sym:
                    continue
                short_name = top.get("shortname") or top.get("longname") or sym
                exch = top.get("exchDisp") or ("NSE" if str(sym).endswith(".NS") else "US")
                curr = "INR" if str(sym).endswith((".NS", ".BO")) else "USD"
                matches.append((sym, short_name, exch, curr, AssetType.EQUITY))
        except Exception:
            pass
        return matches

    @classmethod
    def search_suggestions(cls, query: str, limit: int = 8) -> list[tuple[str, str, str, str, AssetType]]:
        """Returns matching ticker suggestions from local registry first, then live Yahoo search."""
        norm_q = cls.normalize_text(query)
        if not norm_q:
            return []

        results: list[tuple[str, str, str, str, AssetType]] = []
        seen_symbols: set[str] = set()

        for key, item in EQUITY_REGISTRY.items():
            sym, name, *_ = item
            if sym in seen_symbols:
                continue
            if norm_q in key or norm_q in name.lower() or norm_q in sym.lower():
                seen_symbols.add(sym)
                results.append(item)
                if len(results) >= limit:
                    return results

        for item in cls._live_search_quotes(norm_q, limit=limit):
            if item[0] not in seen_symbols:
                seen_symbols.add(item[0])
                results.append(item)
                if len(results) >= limit:
                    break

        return results

    @classmethod
    def resolve_all_from_query(
        cls,
        query: str,
        max_tickers: int = 3,
    ) -> list[tuple[str, str, str, str, AssetType]]:
        """Resolves up to max_tickers distinct equities/indices/assets mentioned in a query."""
        norm_q = cls.normalize_text(query)
        if not norm_q:
            return []

        found: list[tuple[str, str, str, str, AssetType]] = []
        seen_symbols: set[str] = set()
        consumed_spans: list[tuple[int, int]] = []

        def _overlaps(start: int, end: int) -> bool:
            return any(not (end <= s or start >= e) for s, e in consumed_spans)

        for key in sorted(EQUITY_REGISTRY.keys(), key=len, reverse=True):
            for match in re.finditer(rf"\b{re.escape(key)}\b", norm_q):
                if _overlaps(match.start(), match.end()):
                    continue
                entry = EQUITY_REGISTRY[key]
                if entry[0] not in seen_symbols:
                    seen_symbols.add(entry[0])
                    consumed_spans.append((match.start(), match.end()))
                    found.append(entry)
                    if len(found) >= max_tickers:
                        return found

        for match in re.finditer(r"\b([A-Z0-9\^]{2,12}(\.NS|\.BO|-USD)?)\b", query):
            cand = match.group(1).upper()
            if cand in seen_symbols:
                continue
            if cand in _SYMBOL_INDEX:
                entry = _SYMBOL_INDEX[cand]
            elif cand.endswith((".NS", ".BO")):
                entry = (cand, cand, "NSE" if cand.endswith(".NS") else "BSE", "INR", AssetType.EQUITY)
            elif cand.startswith("^"):
                entry = (cand, cand, "INDEX", "INR", AssetType.INDEX)
            else:
                continue
            seen_symbols.add(entry[0])
            found.append(entry)
            if len(found) >= max_tickers:
                return found

        if not found:
            single = cls.resolve_from_query(query, allow_live_search=True)
            if single is not None:
                found.append(single)

        return found


ticker_resolver = TickerResolver()
