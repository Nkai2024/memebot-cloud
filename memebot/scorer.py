"""Profile gates (market data) + safety gates + 0-100 score, following the Web3 Millionaire playbook."""


def _between(v, rng):
    lo, hi = rng
    return v is not None and lo <= v <= hi


def market_gate(s, prof, allowed_dexes):
    """Cheap checks using DexScreener data only. Returns list of failure reasons ([] = pass)."""
    fails = []
    if s["dex"] not in allowed_dexes:
        fails.append(f"dex {s['dex']} not allowed")
    if not _between(s["age_min"], prof["age_minutes"]):
        fails.append("age")
    if not _between(s["mcap"], prof["market_cap"]):
        fails.append("market cap")
    if s["liquidity"] < prof.get("liquidity_min", 0):
        fails.append("liquidity low")
    if prof.get("liquidity_max") and s["liquidity"] > prof["liquidity_max"]:
        fails.append("liquidity too high (already played out)")
    if s["vol_h24"] < prof.get("volume_h24_min", 0):
        fails.append("24h volume")
    if s["vol_m5"] < prof.get("volume_m5_min", 0):
        fails.append("5m volume")
    rmax = prof.get("vol_ratio_h1_m5_max")
    if rmax is not None and (s["vol_ratio"] is None or s["vol_ratio"] >= rmax):
        fails.append("1h/5m volume ratio")
    if s["txns_h24"] < prof.get("txns_h24_min", 0):
        fails.append("24h txns")
    if prof.get("require_dex_paid") and not s["dex_paid"]:
        fails.append("DEX not paid")
    if s["n_socials"] < prof.get("require_socials", 0):
        fails.append("no socials")
    fails += momentum_gate(s, prof.get("momentum") or {})
    return fails


def _ratio(buys, sells):
    return buys / sells if sells else (99.0 if buys else None)


def momentum_gate(s, m):
    """v2: only buy coins that are still rising with more buyers than sellers.
    Every rule is optional; a missing number fails (we never assume the coin is fine)."""
    fails = []
    for field, key in (("change_m5", "min_change_m5"), ("change_h1", "min_change_h1"),
                       ("change_h6", "min_change_h6"), ("change_h24", "min_change_h24")):
        if m.get(key) is not None and (s.get(field) is None or s[field] < m[key]):
            fails.append(f"{field} {s.get(field)} < {m[key]}")
    if m.get("max_change_h24") is not None and (s.get("change_h24") is None
                                               or s["change_h24"] > m["max_change_h24"]):
        fails.append(f"change_h24 {s.get('change_h24')} > {m['max_change_h24']} (already ran)")
    for win in ("m5", "h1", "h24"):
        key = f"min_buy_sell_ratio_{win}"
        if m.get(key) is not None:
            r = _ratio(s.get(f"buys_{win}", 0), s.get(f"sells_{win}", 0))
            if r is None or r < m[key]:
                fails.append(f"buy/sell {win} {r if r is None else round(r, 2)} < {m[key]}")
        key = f"max_buy_sell_ratio_{win}"
        if m.get(key) is not None:
            r = _ratio(s.get(f"buys_{win}", 0), s.get(f"sells_{win}", 0))
            if r is None or r > m[key]:
                fails.append(f"buy/sell {win} {r if r is None else round(r, 2)} > {m[key]} (one-sided buying)")
    return fails


def anti_rug_gate(sf, rules):
    """v5: rug warning signs found in 559 v3+v4 paper trades (profile setting "anti_rug").
    Coins where no wallet held at least ~1.6% rugged about 3x as often: the supply looked
    'too evenly spread', which is typical of a dev splitting tokens over many wallets."""
    fails = []
    if not rules:
        return fails
    lo = rules.get("min_top1_pct")
    if lo is not None and (sf.get("top1") is None or sf["top1"] < lo):
        fails.append(f"largest holder {sf.get('top1')}% < {lo}% (supply looks split over many wallets)")
    lo = rules.get("min_top10_pct")
    if lo is not None and (sf.get("top10") is None or sf["top10"] < lo):
        fails.append(f"top10 {sf.get('top10')}% < {lo}%")
    return fails


def safety_gate(sf, rules):
    """Hard safety gates. Unknown values fail (we never assume safe)."""
    if not sf.get("ok"):
        return [sf.get("error", "safety data unavailable")]
    fails = []
    if sf["honeypot"]:
        fails.append("honeypot")
    if not sf["mint_revoked"]:
        fails.append("mint authority not revoked")
    if not sf["freeze_revoked"]:
        fails.append("freeze authority not revoked")
    if sf["lp_locked_pct"] is None or sf["lp_locked_pct"] < rules["lp_locked_min_pct"]:
        fails.append(f"LP locked {sf['lp_locked_pct']}%")
    if sf["top10"] is None or sf["top10"] > rules["top10_max_pct"]:
        fails.append(f"top10 {sf['top10']}")
    if sf["top5"] is not None and sf["top5"] > rules["top5_max_pct"]:
        fails.append(f"top5 {sf['top5']:.1f}%")
    if sf["top1"] is not None and sf["top1"] > rules["single_wallet_max_pct"]:
        fails.append(f"single wallet {sf['top1']:.1f}%")
    if sf["insiders"] is not None and sf["insiders"] > rules["insiders_max_pct"]:
        fails.append(f"insiders {sf['insiders']:.1f}%")
    if sf["creator_pct"] is not None and sf["creator_pct"] > rules["creator_max_pct"]:
        fails.append(f"creator holds {sf['creator_pct']:.1f}%")
    if sf["buy_tax"] > rules["max_buy_tax_pct"] or sf["sell_tax"] > rules["max_sell_tax_pct"]:
        fails.append("tax too high")
    if sf["holder_data_hidden"]:
        fails.append("holder data hidden (all zeros)")
    if rules.get("fail_on_rugcheck_danger") and sf["danger"]:
        fails.append("danger: " + ", ".join(sf["danger"][:3]))
    return fails


def score(s, sf, prof):
    """0-100 quality score for coins that already passed every hard gate."""
    pts = 0.0
    # Momentum (30)
    r = s["vol_ratio"]
    if r is not None:
        pts += 15 if r < 2 else 10 if r < 4 else 5 if r < 8 else 0
    pts += min(s["vol_h24"] / max(s["mcap"], 1), 1.0) * 10
    pts += 5 if s["vol_m5"] >= 20000 else 2 if s["vol_m5"] >= 5000 else 0
    # Holder distribution (25)
    t10 = sf["top10"] or 100
    pts += 15 if t10 <= 15 else 10 if t10 <= 22 else 5
    t1 = sf["top1"] or 100
    pts += 10 if t1 <= 3 else 6 if t1 <= 5 else 0
    # Paid / boosted / socials (15)
    pts += 6 if s["dex_paid"] else 0
    pts += min(s["n_socials"], 3) * 2
    pts += 3 if s["boosts"] else 0
    # Safety margin (20)
    pts += 8 if (sf["lp_locked_pct"] or 0) >= 99 else 0
    ins = sf["insiders"]
    pts += 6 if ins is None or ins <= 3 else 3 if ins <= 7 else 0
    pts += 6 if not sf["warn"] else 3 if len(sf["warn"]) <= 1 else 0
    # Freshness (10)
    lo, hi = prof["age_minutes"]
    if s["age_min"] is not None and hi > lo:
        pts += 10 * (1 - (s["age_min"] - lo) / (hi - lo))
    return round(max(0, min(100, pts)))
