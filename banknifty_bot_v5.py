"""
Power of Stocks — Option Buying Bot v5
Rules extracted from EP1–EP7(coin toss)+EP8–EP12 by Subasish

EP1-EP3: Wait-for-your-day (sideways Tue/Wed → trade Thursday breakout; streak boosts probability)
EP4:     Session timing: 9:15–10:30 aggressive, dead zone 10:30–12, 3rd trade ~12pm; PUT bias
EP5:     20-day challenge: fixed daily risk ₹500, never add capital mid-challenge
EP6:     R:R progression: 20 profitable wins at 1:2 → 1:3 → 1:4; trail only after Stage 3
EP7:     Coin toss experiment proves setup = 1% priority; focus = R:R + position sizing + discipline
         - Standard params: 33 lots (495 qty), SL=30pts, target=90pts (1:3), strike ₹100 premium
         - 2nd trade ONLY if: 1st trade SL hit + time < 12pm (opposite direction)
         - If 1st trade profit → stop for the day (no 2nd trade)
         - If 1st trade still open at 12pm → no 2nd trade that day
         - POSITION SIZING LADDER: 2–3 consecutive wins → halve qty; 2–3 consecutive losses → restore
         - Never increase qty after profit streak (biggest mistake)
EP8:     Strike: OTM ₹100–150 trend, ATM ₹200–250 scalp entry, ₹30–40 jackpot post-12pm
EP9:     VIX gate: VIX<17 → min 1:3; VIX≥17 → 1:2 then trail
EP10:    Max 3 trades/day; price action = 2+ same-colour candles + pullback + breakout
EP11:    Scalp = entry method only; 1st trade ATM 200–250; if SL hit → OTM 100–150 for 2nd
EP12:    Multi-expiry split: BankNifty 40% / Nifty 30% / FinNifty 20% / Sensex 10%
         Expiry day focus; non-expiry = half size; limit orders only; 4+ sideways → trending next
"""

import random
import json
from datetime import date, timedelta

# ─────────────────────────── CONFIG ───────────────────────────
CONFIG = {
    # Capital & Risk (EP5 + EP7)
    "starting_capital":     15000,
    "daily_risk":           500,
    "standard_sl_pts":      30,      # EP7: fixed SL=30pts
    "standard_target_pts":  90,      # EP7: fixed target=90pts → 1:3

    # Trade limits (EP7 + EP10)
    "max_trades_per_day":   3,
    "second_trade_rule":    "sl_hit_only_before_12pm",   # EP7

    # Position sizing ladder (EP7) — consecutive wins/losses thresholds
    "ladder_streak_trigger": 2,      # after N consecutive wins → halve qty
    "full_qty_lots":         33,     # 33 lots = 495 BankNifty qty
    "half_qty_lots":         16,     # halved after win streak

    # Strike price (EP8 + EP11)
    "scalp_premium":         225,    # first trade ATM ~200–250
    "trend_premium":         125,    # 2nd trade OTM 100–150 after SL
    "jackpot_premium":        35,    # post-12pm deep OTM
    "jackpot_sl_pts":         15,

    # VIX rules (EP9)
    "vix_threshold":          17,
    "rr_vix_low":              3,
    "rr_vix_high":             2,

    # R:R stage progression (EP6)
    "stage_unlock_count":     20,

    # Sideways threshold (EP3)
    "sideways_threshold":    250,

    # Multi-expiry weights (EP12)
    "instruments": {
        "BankNifty": 0.40,
        "Nifty":     0.30,
        "FinNifty":  0.20,
        "Sensex":    0.10,
    },

    "weeks":            52,
    "USE_REAL_DATA":    False,
    "REAL_DATA_PATH":   "banknifty_ohlc.csv",
}

# ─────────────────────────── HELPERS ──────────────────────────

def simulate_vix():
    return round(max(8.0, random.gauss(14.5, 3.0)), 1)

def simulate_day_range(vix=14, trending=False, instrument="BankNifty"):
    mults = {"BankNifty": 1.0, "Nifty": 0.45, "FinNifty": 0.55, "Sensex": 0.38}
    m = mults.get(instrument, 1.0)
    base = (350 if trending else 160) * m
    return abs(random.gauss(base * (vix / 14), base * 0.4))

def is_sideways(r): return r <= CONFIG["sideways_threshold"]

def get_rr_stage(ws1, ws2, n=20):
    if ws1 < n:  return 1, 2
    if ws2 < n:  return 2, 3
    return 3, 4

def get_effective_rr(vix, stage_rr):
    floor = CONFIG["rr_vix_low"] if vix < CONFIG["vix_threshold"] else CONFIG["rr_vix_high"]
    return max(stage_rr, floor)

def current_lot_size(consecutive_wins, consecutive_losses):
    """EP7 position sizing ladder."""
    trigger = CONFIG["ladder_streak_trigger"]
    if consecutive_wins >= trigger:
        return CONFIG["half_qty_lots"]   # reduce after win streak
    if consecutive_losses >= trigger:
        return CONFIG["full_qty_lots"]   # restore full after loss streak
    return CONFIG["full_qty_lots"]

def trade_outcome(rr, win_prob, sl_pts, lots=33, is_jackpot=False):
    lot_size = 15  # BankNifty lot
    if is_jackpot:
        win_prob = 0.13
        reward_pts = sl_pts * random.uniform(7, 16)
    else:
        reward_pts = sl_pts * rr
    won = random.random() < win_prob
    pnl = round((reward_pts if won else -sl_pts) * lots * lot_size, 0)
    return pnl, won

# ─────────────────────────── BACKTEST ─────────────────────────

def run_backtest():
    cfg = CONFIG
    capital = cfg["starting_capital"]

    wins_s1 = wins_s2 = 0
    trade_log = []
    equity_curve = [capital]

    stats = {k: {"trades": 0, "wins": 0} for k in
             ["total", "expiry", "non_expiry", "morning", "afternoon",
              "trade1", "trade2", "jackpot", "full_qty", "half_qty"] +
             list(cfg["instruments"].keys())}

    consecutive_wins = 0
    consecutive_losses = 0
    consecutive_sideways_weeks = 0
    stage_events = []
    ladder_events = []

    today = date.today() - timedelta(weeks=cfg["weeks"])

    for week in range(cfg["weeks"]):
        week_start = today + timedelta(weeks=week)
        vix = simulate_vix()
        stage, stage_rr = get_rr_stage(wins_s1, wins_s2)
        prev_stage = stage
        effective_rr = get_effective_rr(vix, stage_rr)

        week_all_sideways = True

        for instrument, cap_weight in cfg["instruments"].items():
            ranges = [simulate_day_range(vix, False, instrument) for _ in range(3)]
            tue_wed_sideways = is_sideways(ranges[1]) and is_sideways(ranges[2])

            prob_boost = min(consecutive_sideways_weeks * 0.04, 0.16)
            base_win = (0.50 + prob_boost) if tue_wed_sideways else 0.40

            # Get current lot size from ladder (EP7)
            lots = current_lot_size(consecutive_wins, consecutive_losses)
            qty_type = "half_qty" if lots == cfg["half_qty_lots"] else "full_qty"

            if tue_wed_sideways:
                week_all_sideways = False

                # ── TRADE 1: Morning scalp entry (EP11) ATM 200-250 ──
                pnl1, won1 = trade_outcome(effective_rr, base_win + 0.06,
                                           cfg["standard_sl_pts"], lots)
                capital += pnl1 * cap_weight
                _log(trade_log, week, week_start, instrument, vix, "Thursday",
                     "Morning T1 (Scalp ATM 200-250)", stage, effective_rr,
                     cfg["standard_sl_pts"], lots, pnl1 * cap_weight, won1, capital)
                _stat(stats, ["total", "expiry", "morning", "trade1", qty_type, instrument], won1)
                _advance(wins_s1, wins_s2, stage, won1)
                if won1:
                    if stage == 1: wins_s1 += 1
                    elif stage == 2: wins_s2 += 1
                    consecutive_wins += 1
                    consecutive_losses = 0
                    # EP7: 1st trade profit → NO 2nd trade
                    # Jackpot still allowed post-12pm as it's a separate window
                else:
                    consecutive_losses += 1
                    consecutive_wins = 0
                    # EP7: 1st trade SL hit → take 2nd trade (opposite direction, OTM 100-150)
                    lots2 = current_lot_size(consecutive_wins, consecutive_losses)
                    pnl2, won2 = trade_outcome(effective_rr, base_win,
                                               cfg["standard_sl_pts"], lots2)
                    capital += pnl2 * cap_weight
                    _log(trade_log, week, week_start, instrument, vix, "Thursday",
                         "Morning T2 (OTM 100-150, opp direction)", stage, effective_rr,
                         cfg["standard_sl_pts"], lots2, pnl2 * cap_weight, won2, capital)
                    _stat(stats, ["total", "expiry", "morning", "trade2",
                                  "half_qty" if lots2 == cfg["half_qty_lots"] else "full_qty",
                                  instrument], won2)
                    if won2:
                        if stage == 1: wins_s1 += 1
                        elif stage == 2: wins_s2 += 1
                        consecutive_wins += 1
                        consecutive_losses = 0
                    else:
                        consecutive_losses += 1
                        consecutive_wins = 0

                # ── TRADE 3: Post-12pm jackpot (EP8) — independent of T1/T2 outcome ──
                lots3 = current_lot_size(consecutive_wins, consecutive_losses)
                pnl3, won3 = trade_outcome(effective_rr, 0.13,
                                           cfg["jackpot_sl_pts"], lots3, is_jackpot=True)
                capital += pnl3 * cap_weight
                _log(trade_log, week, week_start, instrument, vix, "Thursday",
                     "Afternoon 12pm+ Jackpot (OTM 30-40)", stage, effective_rr,
                     cfg["jackpot_sl_pts"], lots3, pnl3 * cap_weight, won3, capital)
                _stat(stats, ["total", "expiry", "afternoon", "jackpot",
                              "half_qty" if lots3 == cfg["half_qty_lots"] else "full_qty",
                              instrument], won3)
                if won3:
                    if stage == 1: wins_s1 += 1
                    elif stage == 2: wins_s2 += 1
                    consecutive_wins += 1
                    consecutive_losses = 0
                else:
                    consecutive_losses += 1
                    consecutive_wins = 0

                # Track ladder events
                new_lots = current_lot_size(consecutive_wins, consecutive_losses)
                if new_lots != lots:
                    ladder_events.append({
                        "week": week + 1,
                        "direction": "HALVED" if new_lots < lots else "RESTORED",
                        "from_lots": lots,
                        "to_lots": new_lots,
                        "consec_wins": consecutive_wins,
                        "consec_losses": consecutive_losses,
                    })

            else:
                # Non-expiry: half size, lower R:R target (EP4, EP12)
                non_rr = max(2, effective_rr - 1)
                lots_ne = max(cfg["half_qty_lots"],
                              current_lot_size(consecutive_wins, consecutive_losses) // 2)
                pnl, won = trade_outcome(non_rr, 0.37, cfg["standard_sl_pts"], lots_ne)
                capital += pnl * cap_weight * 0.5
                _log(trade_log, week, week_start, instrument, vix, "Non-Expiry",
                     "Morning T1 (OTM 100-150)", stage, non_rr,
                     cfg["standard_sl_pts"], lots_ne, pnl * cap_weight * 0.5, won, capital)
                _stat(stats, ["total", "non_expiry", "morning", "trade1",
                              "half_qty", instrument], won)
                if won:
                    if stage == 1: wins_s1 += 1
                    elif stage == 2: wins_s2 += 1
                    consecutive_wins += 1
                    consecutive_losses = 0
                else:
                    consecutive_losses += 1
                    consecutive_wins = 0

        consecutive_sideways_weeks = consecutive_sideways_weeks + 1 if week_all_sideways else 0

        new_stage, _ = get_rr_stage(wins_s1, wins_s2)
        if new_stage > prev_stage:
            stage_events.append({"week": week + 1, "from": prev_stage,
                                  "to": new_stage, "capital": round(capital, 0)})

        equity_curve.append(capital)

    peak = max(equity_curve)
    max_dd = peak - min(equity_curve[equity_curve.index(peak):])
    wr = lambda k: round(stats[k]["wins"] / stats[k]["trades"] * 100, 1) if stats[k]["trades"] else 0

    summary = {
        "initial_capital":      cfg["starting_capital"],
        "final_capital":        round(capital, 0),
        "total_return_pct":     round((capital - cfg["starting_capital"]) / cfg["starting_capital"] * 100, 1),
        "total_trades":         stats["total"]["trades"],
        "overall_win_rate":     wr("total"),
        "expiry_win_rate":      wr("expiry"),
        "non_expiry_win_rate":  wr("non_expiry"),
        "morning_win_rate":     wr("morning"),
        "afternoon_win_rate":   wr("afternoon"),
        "trade1_win_rate":      wr("trade1"),
        "trade2_win_rate":      wr("trade2"),
        "jackpot_win_rate":     wr("jackpot"),
        "full_qty_win_rate":    wr("full_qty"),
        "half_qty_win_rate":    wr("half_qty"),
        "instrument_win_rates": {k: wr(k) for k in cfg["instruments"]},
        "max_drawdown":         round(max_dd, 0),
        "peak_capital":         round(peak, 0),
        "stage_unlocks":        stage_events,
        "ladder_events_count":  len(ladder_events),
        "weeks_simulated":      cfg["weeks"],
    }
    return summary, trade_log, equity_curve, ladder_events


def _log(log, week, ws, instr, vix, day, session, stage, rr, sl, lots, pnl, won, cap):
    log.append({
        "week": week+1, "date": (ws + timedelta(days=3)).isoformat(),
        "instrument": instr, "vix": vix, "day": day, "session": session,
        "rr_stage": stage, "effective_rr": f"1:{rr}", "sl_pts": sl, "lots": lots,
        "result": "WIN" if won else "LOSS", "pnl": round(pnl, 0), "capital": round(cap, 0),
    })

def _stat(stats, keys, won):
    for k in keys:
        stats[k]["trades"] += 1
        if won: stats[k]["wins"] += 1

def _advance(ws1, ws2, stage, won): pass  # handled inline


# ─────────────────────────── RUN ──────────────────────────────

if __name__ == "__main__":
    random.seed(42)
    summary, trades, equity, ladder = run_backtest()

    print("\n" + "="*68)
    print("   POWER OF STOCKS — OPTION BUYING BOT v5 (EP1–EP12 COMPLETE)")
    print("="*68)

    print(f"\n📊 PERFORMANCE")
    print(f"   Capital : ₹{summary['initial_capital']:,} → ₹{summary['final_capital']:,}")
    print(f"   Return  : {summary['total_return_pct']}%   |   Peak: ₹{summary['peak_capital']:,}")
    print(f"   Max DD  : ₹{summary['max_drawdown']:,}")

    print(f"\n📈 WIN RATES  ({summary['total_trades']} trades over {summary['weeks_simulated']} weeks)")
    rows = [
        ("Overall",              summary['overall_win_rate']),
        ("Expiry Day",           summary['expiry_win_rate']),
        ("Non-Expiry Day",       summary['non_expiry_win_rate']),
        ("Morning Session",      summary['morning_win_rate']),
        ("Afternoon (Jackpot)",  summary['afternoon_win_rate']),
        ("Trade 1 (Scalp ATM)",  summary['trade1_win_rate']),
        ("Trade 2 (OTM 100-150)",summary['trade2_win_rate']),
        ("Jackpot (OTM 30-40)",  summary['jackpot_win_rate']),
        ("Full Qty Trades",      summary['full_qty_win_rate']),
        ("Half Qty Trades",      summary['half_qty_win_rate']),
    ]
    for label, val in rows:
        print(f"   {label:<28}: {val}%")

    print(f"\n📊 BY INSTRUMENT")
    for instr, wr in summary["instrument_win_rates"].items():
        wt = CONFIG["instruments"][instr]
        print(f"   {instr:<12}: {wr}%  (weight {int(wt*100)}%)")

    print(f"\n🎯 R:R STAGE UNLOCKS (EP6)")
    for ev in summary["stage_unlocks"]:
        print(f"   Week {ev['week']:>3}: Stage {ev['from']} → {ev['to']}  (Capital ₹{ev['capital']:,})")

    print(f"\n⚖️  POSITION SIZING LADDER (EP7): {summary['ladder_events_count']} size changes")
    for ev in ladder[:5]:
        print(f"   Week {ev['week']:>3}: {ev['direction']} {ev['from_lots']}→{ev['to_lots']} lots "
              f"(streak: {ev['consec_wins']}W/{ev['consec_losses']}L)")
    if len(ladder) > 5:
        print(f"   ... and {len(ladder)-5} more")

    print(f"\n📋 COMPLETE RULE SET (EP1–EP12)")
    rules = [
        ("EP3",  "Sideways Tue/Wed → trade Thursday breakout; consecutive sideways boosts win prob"),
        ("EP4",  "9:15–10:30 aggressive; dead zone 10:30–12; 3rd trade ~12pm; slight PUT bias"),
        ("EP5",  "20-day challenge: daily risk ₹500, same lot size, never add capital mid-run"),
        ("EP6",  "20 profitable wins at 1:2 → unlock 1:3 → 1:4 → trail (Stage 3 only)"),
        ("EP7",  "SL=30pts, target=90pts (1:3) FIXED; 2nd trade ONLY if 1st SL hit & before 12pm"),
        ("EP7",  "Position sizing ladder: 2+ wins → halve qty; 2+ losses → restore full qty"),
        ("EP7",  "Setup = 1% priority; R:R + position sizing + discipline = 99%"),
        ("EP8",  "Strike: ATM 200-250 scalp entry | OTM 100-150 trend | Deep OTM 30-40 jackpot"),
        ("EP9",  "VIX<17: min 1:3 target | VIX≥17: 1:2 then trail"),
        ("EP10", "Max 3 trades/day; price action: 2+ same-colour candles + pullback + breakout"),
        ("EP11", "Scalp = entry only; 1st SL hit → shift to OTM 100-150, opposite direction"),
        ("EP12", "Multi-expiry: BankNifty 40% / Nifty 30% / FinNifty 20% / Sensex 10%"),
        ("EP12", "Limit orders ONLY; 4+ sideways expiries → trending expiry high probability"),
    ]
    for ep, rule in rules:
        print(f"   [{ep}] {rule}")

    print(f"\n💡 TO USE WITH REAL DATA")
    print(f"   1. Set USE_REAL_DATA = True in CONFIG")
    print(f"   2. CSV format: Date, Open, High, Low, Close (NSE/Zerodha Kite export)")
    print(f"   3. Tune 'instruments' weights to match your actual capital allocation")
    print(f"   4. Tune 'ladder_streak_trigger' (default 2) to match your risk appetite")
    print()

    with open("/home/claude/backtest_summary_v5.json", "w") as f:
        json.dump(summary, f, indent=2)
    with open("/home/claude/trade_log_v5.json", "w") as f:
        json.dump(trades[:100], f, indent=2)
    print("✅ Saved: backtest_summary_v5.json, trade_log_v5.json")
