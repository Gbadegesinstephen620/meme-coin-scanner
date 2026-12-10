#!/usr/bin/env python3
"""Collect recent launchpad token announcements into data/launchpad-feed.json.

Sources:
- Crius public REST: Pons + Flap.sh (Robinhood Chain)
- Four.meme public token search REST (BNB Chain)
- Raydium LaunchLab public Mint API (Solana)
- Shrine public Socket.IO new-token stream: Pump.fun + Bonk.fun (Solana)

This is a polling collector, not a trading bot. Missing/failed sources are reported in
source_status; unknown fields are left null rather than guessed.
"""
from __future__ import annotations
import json, os, time
from datetime import datetime, timezone
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "launchpad-feed.json"
TIMEOUT = 18
HEADERS = {"User-Agent": "MemeCoinScanner/9.0 (+GitHub Actions)", "Accept": "application/json"}
rows = []
status = {}

def get_json(url, params=None):
    r = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()

def post_json(url, body):
    h = dict(HEADERS, **{"Content-Type": "application/json"})
    r = requests.post(url, json=body, headers=h, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()

def first(obj, *keys):
    for key in keys:
        val = obj.get(key) if isinstance(obj, dict) else None
        if val not in (None, ""):
            return val
    return None

def normalize(item, launchpad, chain, source, address_keys=("address","mint","token","tokenAddress")):
    address = first(item, *address_keys)
    if not address:
        return None
    created = first(item, "created_ts", "createdAt", "createTime", "launchTime", "timestamp", "created_at")
    try:
        created = int(float(created))
        if created < 10_000_000_000:
            created *= 1000
    except (TypeError, ValueError):
        created = None
    return {
        "name": first(item, "name", "tokenName", "baseTokenName"),
        "symbol": first(item, "symbol", "shortName", "ticker"),
        "address": str(address),
        "chain": chain,
        "launchpad": launchpad,
        "source": source,
        "createdAt": created,
        "priceUsd": first(item, "price_usd", "priceUsd", "price"),
        "liquidityUsd": first(item, "liquidity_usd", "liquidityUsd", "liquidity"),
        "volume24hUsd": first(item, "volume_24h", "volume24h", "v24", "vol24h"),
        "marketCapUsd": first(item, "market_cap_usd", "marketCap", "market_cap", "fdv"),
        "url": first(item, "url", "website"),
        "image": first(item, "image", "logo", "logoUrl", "imgUrl"),
        "rawSource": source,
    }

def add_many(items, pad, chain, source, address_keys=("address","mint","token","tokenAddress")):
    count = 0
    for item in items if isinstance(items, list) else []:
        row = normalize(item, pad, chain, source, address_keys=address_keys)
        if row:
            rows.append(row); count += 1
    return count

def collect_crius(pad):
    url = "https://api.crius.sh/v1/robinhood/tokens"
    data = get_json(url, {"list":"new", "launchpad":pad, "limit":100})
    n = add_many(data.get("data", []), "pons" if pad=="pons" else "flap", "robinhood", "crius")
    status[pad] = {"ok": True, "count": n, "provider": "Crius"}

def collect_fourmeme():
    data = post_json("https://four.meme/meme-api/v1/public/token/search", {
        "type":"NEW", "listType":"NOR", "pageIndex":1, "pageSize":50,
        "status":"ALL", "sort":"DESC"
    })
    payload = data.get("data", {})
    items = payload if isinstance(payload, list) else first(payload, "list", "rows", "tokens", "data") or []
    n = add_many(items, "fourmeme", "bsc", "four.meme")
    status["fourmeme"] = {"ok": True, "count": n, "provider": "Four.meme public API"}

def collect_raydium():
    # Public LaunchLab Mint API; if its response schema changes, the source is marked failed.
    data = get_json("https://launch-mint-v1.raydium.io/main/get/list",
                    {"sort":"createdAt", "size":50, "page":1})
    payload = data.get("data", {})
    items = payload if isinstance(payload, list) else first(payload, "rows", "list", "items") or []
    n = add_many(items, "raydium_launchlab", "solana", "Raydium LaunchLab API",
                 address_keys=("mint","address","tokenAddress"))
    status["raydium_launchlab"] = {"ok": True, "count": n, "provider": "Raydium LaunchLab Mint API"}

def collect_solana_stream():
    """Collect free keyless launch events from Shrine's documented stream."""
    pads = {
        "PUMPFUN": "pumpfun",
        "BONK": "bonk",
        "STONKFUN": "raydium_launchlab",
    }
    captured = []
    try:
        import socketio
        client = socketio.Client(reconnection=False, logger=False, engineio_logger=False)

        @client.on("new_token")
        def on_new_token(item):
            if isinstance(item, dict):
                captured.append(item)

        client.connect("https://sol.shrine.trade",
                       transports=["websocket", "polling"], wait_timeout=15)
        client.emit("subscribe_new_tokens", {"protocols": list(pads.keys())})
        time.sleep(28)
        client.disconnect()

        counts = {pad: 0 for pad in pads.values()}
        for item in captured:
            protocol = str(first(item, "protocol") or "").upper()
            pad = pads.get(protocol)
            if not pad:
                continue
            row = normalize(
                item, pad, "solana", "Shrine free new_token stream",
                address_keys=("mint", "address", "token", "tokenAddress")
            )
            if row:
                rows.append(row)
                counts[pad] += 1

        for pad, count in counts.items():
            status[pad] = {
                "ok": True, "count": count,
                "provider": "Shrine free keyless stream",
                "note": "Zero events during this polling window does not prove the source is unavailable."
            }
    except Exception as exc:
        for pad in pads.values():
            status[pad] = {
                "ok": False, "count": 0,
                "provider": "Shrine free keyless stream",
                "error": str(exc)[:220]
            }

def main():
    for pad in ("pons", "flap"):
        try: collect_crius(pad)
        except Exception as exc: status[pad] = {"ok":False,"count":0,"error":str(exc)[:220]}
    try: collect_fourmeme()
    except Exception as exc: status["fourmeme"] = {"ok":False,"count":0,"error":str(exc)[:220]}
    collect_solana_stream()

    # De-duplicate by chain + mint; keep the first (most launchpad-specific) attribution.
    unique = {}
    for row in rows:
        key = row["chain"] + ":" + row["address"].lower()
        if key not in unique:
            unique[key] = row
    result = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "refreshIntervalMinutes": 5,
        "count": len(unique),
        "sources": status,
        "tokens": sorted(unique.values(), key=lambda x: x.get("createdAt") or 0, reverse=True)
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"count":result["count"],"sources":status}, indent=2))

if __name__ == "__main__":
    main()
