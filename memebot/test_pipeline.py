"""Offline tests: the whole pipeline with fake API responses (no internet needed).
Run:  python -m pytest -q   (or)   python tests/test_pipeline.py"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from memebot import main as M, sources, safety, scorer, state as st, chart, telegram  # noqa: E402

NOW_MS = int(time.time() * 1000)
SOL_TOKEN = "GoodToken1111111111111111111111111111111pump"
BAD_TOKEN = "BadToken22222222222222222222222222222222pump"
BSC_TOKEN = "0x1111111111111111111111111111111111111111"


def pair(chain, token, sym, age_min, mcap, liq, v5, v1, v24, dex, paid=True):
    return {
        "chainId": chain, "dexId": dex, "url": f"https://dexscreener.com/{chain}/{token}",
        "pairAddress": "POOL_" + token[:6],
        "baseToken": {"address": token, "symbol": sym, "name": sym + " coin"},
        "priceUsd": str(mcap / 1e9), "marketCap": mcap, "fdv": mcap,
        "liquidity": {"usd": liq}, "volume": {"m5": v5, "h1": v1, "h24": v24},
        "txns": {"h24": {"buys": 400, "sells": 300}, "h1": {"buys": 120, "sells": 80},
                 "m5": {"buys": 20, "sells": 12}},
        "priceChange": {"m5": 3, "h1": 15, "h6": 30, "h24": 40},
        "pairCreatedAt": NOW_MS - age_min * 60_000,
        "info": ({"imageUrl": "x", "websites": [{"url": "https://site"}],
                  "socials": [{"type": "twitter", "url": "https://x.com/c"}]} if paid else {}),
    }


GOOD_RC = {
    "mintAuthority": None, "freezeAuthority": None, "creator": "DEV",
    "markets": [{"pubkey": "POOL_GoodTo", "liquidityA": "VAULT_A",
                 "lp": {"lpLockedPct": 100}}],
    "topHolders": [{"address": "VAULT_A", "owner": "POOL_GoodTo", "pct": 18.0, "insider": False}]
    + [{"address": f"H{i}", "owner": f"O{i}", "pct": 2.0 - i * 0.1, "insider": i == 3} for i in range(12)],
    "risks": [{"name": "Low amount of holders", "level": "warn"}],
    "score_normalised": 5,
}
BAD_RC = dict(GOOD_RC, mintAuthority="SomeAuthority",
              topHolders=[{"address": "W", "owner": "W", "pct": 25.0, "insider": True}])
GOPLUS_OK = {"result": {BSC_TOKEN: {
    "is_honeypot": "0", "cannot_sell_all": "0", "is_open_source": "1", "is_mintable": "0",
    "buy_tax": "0.01", "sell_tax": "0.02", "owner_address": "0x000000000000000000000000000000000000dead",
    "creator_percent": "0.01",
    "lp_holders": [{"address": "0x000000000000000000000000000000000000dead", "percent": "0.999", "is_locked": 0}],
    "holders": [{"address": "pool_0x1111", "percent": "0.3", "is_locked": 0}]
    + [{"address": f"0xh{i}", "percent": str(0.02), "is_locked": 0} for i in range(10)],
}}}

SENT = []


def fake_get_json(url, params=None, **kw):
    if "geckoterminal" in url and url.endswith("new_pools") and "/solana/" in url:
        return {"data": [{"relationships": {"base_token": {"data": {"id": f"solana_{SOL_TOKEN}"}}}},
                         {"relationships": {"base_token": {"data": {"id": f"solana_{BAD_TOKEN}"}}}}]}
    if "geckoterminal" in url and url.endswith("new_pools") and "/bsc/" in url:
        return {"data": [{"relationships": {"base_token": {"data": {"id": f"bsc_{BSC_TOKEN}"}}}}]}
    if "geckoterminal" in url and "ohlcv" in url:
        # newest first: price fell from high 1.0e-4 back to 6e-5 (0.62 retracement area)
        rows = [[0, 6e-5, 6.1e-5, 5.9e-5, 6e-5, 1]] + [[0, 0, 1.0e-4, 5e-5, 0, 1]] * 10 + [[0, 0, 2e-5, 1e-5, 0, 1]]
        return {"data": {"attributes": {"ohlcv_list": rows}}}
    if "geckoterminal" in url:
        return {"data": []}
    if "dexscreener.com/tokens/v1/solana" in url:
        return [pair("solana", SOL_TOKEN, "GOOD", 45, 150_000, 40_000, 25_000, 60_000, 200_000, "pumpswap"),
                pair("solana", BAD_TOKEN, "BAD", 30, 120_000, 30_000, 20_000, 50_000, 150_000, "pumpswap")]
    if "dexscreener.com/tokens/v1/bsc" in url:
        p = pair("bsc", BSC_TOKEN, "BNBMEME", 50, 300_000, 60_000, 30_000, 90_000, 300_000, "pancakeswap")
        p["pairAddress"] = "pool_0x1111"
        return [p]
    if "dexscreener" in url:
        return []
    if "rugcheck" in url and SOL_TOKEN in url:
        return GOOD_RC
    if "rugcheck" in url and BAD_TOKEN in url:
        return BAD_RC
    if "gopluslabs" in url:
        return GOPLUS_OK
    return None


def setup_module(_=None):
    for mod in (sources, safety, chart):
        mod.get_json = fake_get_json
    telegram.send = lambda text: SENT.append(text) or True
    st.PATH = "/tmp/memebot_test_state.json"
    if os.path.exists(st.PATH):
        os.remove(st.PATH)


def test_full_run():
    setup_module()
    cfg = M.load_config()
    n = M.run(cfg)
    alerts = [s for s in SENT if "score" in s]
    assert n == 2, n                               # GOOD (sol) + BNBMEME (bsc); BAD rejected
    assert any("$GOOD" in a for a in alerts)
    assert any("$BNBMEME" in a for a in alerts)
    assert not any("$BAD<" in a or "$BAD " in a for a in alerts)
    assert any("MemeBot cloud is live" in s for s in SENT)   # first-run message
    assert "Entry zone" in alerts[0]
    # second run: no duplicates
    SENT.clear()
    assert M.run(cfg) == 0


def test_solana_holder_math_excludes_pool():
    setup_module()
    sf = safety.solana_safety(SOL_TOKEN, "POOL_GoodTo")
    assert sf["lp_locked_pct"] == 100
    assert sf["top1"] < 5                           # 18% pool vault excluded
    assert 10 < sf["top10"] < 30
    assert sf["mint_revoked"] and sf["freeze_revoked"]


def test_bad_token_fails_gates():
    setup_module()
    cfg = M.load_config()
    sf = safety.solana_safety(BAD_TOKEN)
    fails = scorer.safety_gate(sf, cfg["safety"])
    assert any("mint" in f for f in fails)
    assert any("single wallet" in f for f in fails)


# ------------------------------------------------------------------ v2 tests
from memebot import paper, loop  # noqa: E402


def test_fading_coin_blocked_by_momentum():
    cfg = M.load_config()
    prof = cfg["profiles"]["migrated"]
    p = pair("solana", SOL_TOKEN, "FADE", 30, 150_000, 40_000, 25_000, 60_000, 200_000, "pumpswap")
    p["priceChange"] = {"m5": -20, "h1": -35, "h6": 10, "h24": 10}
    p["txns"]["h1"] = {"buys": 50, "sells": 120}
    s = sources.snapshot_from_pair("solana", p)
    fails = scorer.market_gate(s, prof, {"pumpswap"})
    assert any("change_h1" in f for f in fails) and any("buy/sell h1" in f for f in fails)
    # same coin, still rising -> passes
    s2 = sources.snapshot_from_pair("solana", pair("solana", SOL_TOKEN, "UP", 30, 150_000, 40_000,
                                                   25_000, 60_000, 200_000, "pumpswap"))
    assert scorer.market_gate(s2, prof, {"pumpswap"}) == []


def _paper_setup(prices):
    cfg = M.load_config()
    sources.market_data = lambda chain, toks: {t: "P" for t in toks}
    sources.snapshot_from_pair = lambda chain, p: {"mcap": prices["mcap"], "liquidity": 50_000}
    return cfg


def test_paper_breakeven_and_zone_peak():
    real_md, real_snap = sources.market_data, sources.snapshot_from_pair
    try:
        prices = {"mcap": 100_000}
        cfg = _paper_setup(prices)
        cfg["paper"] = dict(cfg["paper"], take_profits=[[100, 70], [400, 50], [900, 100]],  # v2 exits
                            zone_enabled=True)
        state = {}
        s = {"chain": "solana", "token": "T1", "symbol": "T1", "mcap": 100_000}
        prof = {"chart_timeframe": "minute"}
        zone = {"zone_top_mcap": 70_000, "zone_bottom_mcap": 55_000, "in_zone": False}
        paper.on_alert(state, s, zone, "migrated", prof, cfg, features={"score": 80})
        book = state["paper"]
        assert book["version"] == cfg["paper"]["version"]
        z = [p for p in book["positions"].values() if p["strategy"] == "ZONE"][0]
        prices["mcap"] = 60_000                  # ZONE fills
        paper.update(state, cfg)
        assert z["status"] == "open" and z["peak_mcap"] == 60_000   # peak starts at the fill now
        prices["mcap"] = 160_000                  # INSTANT +60%, not yet 2x
        paper.update(state, cfg)
        prices["mcap"] = 99_000                   # back below INSTANT entry -> breakeven stop
        ev = paper.update(state, cfg)
        assert any("breakeven" in e for e in ev), ev
        inst = [c for c in book["closed"] if c["strategy"] == "INSTANT"][0]
        assert inst["pnl_pct"] > -10 and inst["features"]["score"] == 80
    finally:
        sources.market_data, sources.snapshot_from_pair = real_md, real_snap


def test_swing_stop_is_30pct_and_v1_archived():
    real_md, real_snap = sources.market_data, sources.snapshot_from_pair
    try:
        prices = {"mcap": 1_000_000}
        cfg = _paper_setup(prices)
        state = {"paper": {"positions": {}, "closed": [{"pnl": -5, "pnl_pct": -50, "size": 10, "symbol": "OLD",
                                                        "reason": "stop loss -50%", "strategy": "INSTANT",
                                                        "profile": "migrated", "close_ts": 1}],
                           "last_summary_day": ""}}
        paper.on_alert(state, {"chain": "solana", "token": "T2", "symbol": "T2", "mcap": 1_000_000},
                       None, "swing_survivor", {"chart_timeframe": "hour"}, cfg)
        assert state["paper_archive"]["v1"]["stats"]["n"] == 1
        assert state["paper"]["closed"] == []
        prices["mcap"] = 690_000
        ev = paper.update(state, cfg)
        assert any("stop loss -30%" in e for e in ev), ev
        rep = paper.summary(state, cfg, force=True)
        assert "Baseline v1" in rep and "swing_survivor" in rep
    finally:
        sources.market_data, sources.snapshot_from_pair = real_md, real_snap


def test_loop_scans_every_5min_checks_every_minute():
    calls = {"scan": 0, "check": 0}
    real_run, real_check = M.run, M.check_positions
    M.run = lambda cfg, dry_run=False: calls.__setitem__("scan", calls["scan"] + 1)
    M.check_positions = lambda cfg, dry_run=False: calls.__setitem__("check", calls["check"] + 1)
    t = [0.0]
    try:
        loop.run_loop(minutes=30, dry_run=True, sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0])
    finally:
        M.run, M.check_positions = real_run, real_check
    assert calls["scan"] == 6, calls          # 30 min / 5 min
    assert 20 <= calls["check"] <= 24, calls  # the other minutes


def test_recover_merges_lost_trades():
    from memebot import recover
    cur = {"paper": {"version": "v2", "started_ts": 300, "closed": [{"id": "c", "close_ts": 3}],
                     "positions": {"o3": {"status": "open"}}},
           "paper_archive": {"v1": {"closed": []}}, "alerts": {"sol:C": {"last_ts": 3}}}
    old1 = {"paper": {"version": "v2", "started_ts": 200, "closed": [{"id": "b", "close_ts": 2}],
                      "positions": {"o2": {"status": "open"}, "z": {"status": "pending"}}},
            "alerts": {"sol:B": {"last_ts": 2}}}
    old0 = {"paper": {"version": "v2", "started_ts": 100, "closed": [{"id": "a", "close_ts": 1}, {"id": "b", "close_ts": 2}],
                      "positions": {"o1": {"status": "open"}}},
            "paper_archive": {"v1": {"closed": [{"id": "x"}] * 5, "stats": {"n": 5}}}}
    v1old = {"paper": {"version": "v1", "closed": [{"id": "old"}]}}
    rep = recover.merge(cur, [old1, old0, v1old], "v2")
    assert [c["id"] for c in cur["paper"]["closed"]] == ["a", "b", "c"]
    assert rep == {"added_closed": 2, "lost_open": 2, "started_ts": 100}
    assert len(cur["paper_archive"]["v1"]["closed"]) == 5
    assert set(cur["alerts"]) == {"sol:B", "sol:C"}


def test_damaged_state_file_falls_back_to_git(tmp_path, monkeypatch):
    good = {"runs": 7, "paper": {"version": "v2"}}
    monkeypatch.setattr(st, "PATH", str(tmp_path / "seen.json"))
    (tmp_path / "seen.json").write_text('{"runs": 1, "broken": ')
    monkeypatch.setattr(st, "last_good_from_git", lambda *a, **k: good)
    assert st.load() == good
    assert st.load() == good  # and the repaired copy was written back


def test_v3_tp1_at_1_3x_trough_and_fresh_book():
    real_md, real_snap = sources.market_data, sources.snapshot_from_pair
    try:
        prices = {"mcap": 100_000}
        cfg = _paper_setup(prices)
        assert not cfg["profiles"]["swing_survivor"]["enabled"]
        assert cfg["profiles"]["migrated"]["require_socials"] == 2
        # an existing v2 book gets archived; the fresh v3 book is marked so recovery is skipped
        state = {"paper": {"version": "v2", "positions": {}, "last_summary_day": "",
                           "closed": [{"pnl": 2, "pnl_pct": 20, "size": 10, "symbol": "A", "reason": "x",
                                       "strategy": "INSTANT", "profile": "migrated", "close_ts": 1}]}}
        paper.on_alert(state, {"chain": "solana", "token": "T3", "symbol": "T3", "mcap": 100_000},
                       None, "migrated", {"chart_timeframe": "minute"}, cfg)
        assert state["paper_archive"]["v2"]["stats"]["n"] == 1
        assert state["recovery"][cfg["paper"]["version"]]["skipped"] == "fresh book"
        pos = next(iter(state["paper"]["positions"].values()))
        prices["mcap"] = 80_000
        paper.update(state, cfg)
        assert pos["trough_mcap"] == 80_000
        prices["mcap"] = 131_000                     # +31% -> TP1 sells 70%
        ev = paper.update(state, cfg)
        assert any("TP1" in e for e in ev), ev
        prices["mcap"] = 99_000                      # rest stopped at entry
        ev = paper.update(state, cfg)
        c = state["paper"]["closed"][0]
        assert c["reason"] == "moon bag stopped at entry" and c["pnl"] > 0, c
        assert c["trough_mcap"] == 80_000 and c["peak_mcap"] == 131_000
        assert paper.MAX_CLOSED == 3000
    finally:
        sources.market_data, sources.snapshot_from_pair = real_md, real_snap


def test_recovery_skipped_on_version_switch(tmp_path, monkeypatch):
    monkeypatch.setattr(st, "PATH", str(tmp_path / "seen.json"))
    st.save({"runs": 5, "paper": {"version": "v2", "positions": {}, "closed": []}, "recovery": {"v2": {}}})
    walked = []
    from memebot import recover
    monkeypatch.setattr(recover, "run_once", lambda *a, **k: walked.append(1))
    loop.recover_lost_trades()
    ver = M.load_config()["paper"]["version"]
    assert not walked and st.load()["recovery"][ver]["skipped"] == "new version"


def test_v4_zone_off_and_survivor_profile():
    cfg = M.load_config()
    assert cfg["paper"]["zone_enabled"] is False
    surv = cfg["profiles"]["survivor"]
    assert surv["enabled"] and surv["chart_timeframe"] == "hour"
    # zone off: an alert opens only the INSTANT position, even when a zone exists
    state = {}
    zone = {"zone_top_mcap": 70_000, "zone_bottom_mcap": 55_000, "in_zone": True}
    ev = paper.on_alert(state, {"chain": "solana", "token": "T4", "symbol": "T4", "mcap": 100_000},
                        zone, "migrated", {"chart_timeframe": "minute"}, cfg)
    assert [p["strategy"] for p in state["paper"]["positions"].values()] == ["INSTANT"], ev
    # a 3-day-old coin that is still trading and not dumping passes the survivor gates
    p = pair("solana", SOL_TOKEN, "OLDIE", 3 * 1440, 600_000, 90_000, 5_000, 40_000, 400_000, "raydium")
    p["priceChange"] = {"m5": 1, "h1": 2, "h6": 10, "h24": 25}
    p["txns"]["h24"] = {"buys": 900, "sells": 700}
    s = sources.snapshot_from_pair("solana", p)
    assert scorer.market_gate(s, surv, {"raydium"}) == []
    # same coin, but it doubled in the last day -> skipped (already ran)
    p["priceChange"]["h24"] = 200
    s = sources.snapshot_from_pair("solana", p)
    assert any("already ran" in f for f in scorer.market_gate(s, surv, {"raydium"}))
    # a fresh 30-minute coin is not a survivor
    s = sources.snapshot_from_pair("solana", pair("solana", SOL_TOKEN, "NEW", 30, 600_000, 90_000,
                                                  5_000, 40_000, 400_000, "raydium"))
    assert "age" in scorer.market_gate(s, surv, {"raydium"})


def test_v5_anti_rug_filters():
    cfg = M.load_config()
    assert cfg["paper"]["version"] == "v5"
    mig = cfg["profiles"]["migrated"]
    # one-sided buying in the last hour (2.5x more buys than sells) is skipped
    p = pair("solana", SOL_TOKEN, "HYPE", 30, 150_000, 40_000, 25_000, 60_000, 200_000, "pumpswap")
    p["txns"]["h1"] = {"buys": 250, "sells": 100}
    fails = scorer.market_gate(sources.snapshot_from_pair("solana", p), mig, {"pumpswap"})
    assert any("one-sided" in f for f in fails), fails
    # holders 'too evenly spread' (largest wallet under 1.6%) is skipped; 2.4% passes
    assert scorer.anti_rug_gate({"top1": 1.2, "top10": 9}, mig["anti_rug"])
    assert scorer.anti_rug_gate({"top1": 2.4, "top10": 15}, mig["anti_rug"]) == []
    assert scorer.anti_rug_gate({"top1": None}, mig["anti_rug"])          # unknown fails
    assert scorer.anti_rug_gate({"top1": 0.5}, None) == []                # profile without rules


if __name__ == "__main__":
    test_full_run()
    test_solana_holder_math_excludes_pool()
    test_bad_token_fails_gates()
    test_fading_coin_blocked_by_momentum()
    test_paper_breakeven_and_zone_peak()
    test_swing_stop_is_30pct_and_v1_archived()
    test_loop_scans_every_5min_checks_every_minute()
    print("ALL TESTS PASSED")
    print("\n".join(SENT[:3]))
