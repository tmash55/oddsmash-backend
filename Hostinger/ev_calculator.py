from __future__ import annotations

from typing import Dict, List, Optional, Tuple, Any


def american_to_prob(o: int) -> float:
    return (100.0 / (o + 100.0)) if o > 0 else (-o / (-o + 100.0))


def am_to_dec(o: int) -> float:
    return (1 + o / 100.0) if o > 0 else (1 + 100.0 / abs(o))


def prob_to_am(p: float | None) -> Optional[int]:
    if p is None or p <= 0 or p >= 1:
        return None
    return round(-100 * (p / (1 - p))) if p > 0.5 else round(100 * ((1 - p) / p))


def _power_mean(vals: List[float], alpha: float) -> float:
    if not vals:
        return 0.0
    if alpha == 1.0:
        return sum(vals) / len(vals)
    total = sum(v ** alpha for v in vals) / len(vals)
    return total ** (1.0 / alpha)


def _remove_vig_power_mean(over_probs: List[float], under_probs: List[float], alpha: float) -> Tuple[float, float]:
    over_pm = _power_mean(over_probs, alpha)
    under_pm = _power_mean(under_probs, alpha)

    # Normalize so sides sum to 1
    s = over_pm + under_pm
    if s <= 0:
        return 0.5, 0.5
    over_fair = over_pm / s
    under_fair = under_pm / s

    # Clamp to avoid edge explosions
    over_fair = max(0.01, min(0.99, over_fair))
    under_fair = max(0.01, min(0.99, under_fair))
    # Re-normalize after clamp
    s2 = over_fair + under_fair
    return over_fair / s2, under_fair / s2


def _best_price_for_side(line_books: Dict[str, Dict[str, Any]], side: str) -> Tuple[Optional[str], Optional[int]]:
    """Return (best_book, best_price) for given side within a single line cohort.
    Best is higher American odds (less negative is better for favorites).
    """
    best_book: Optional[str] = None
    best_price: Optional[int] = None
    for book, sides in line_books.items():
        entry = sides.get(side)
        if not entry:
            continue
        price = entry.get("price")
        if not isinstance(price, int):
            continue
        if best_price is None or price > best_price:
            best_price = price
            best_book = book
    return best_book, best_price


def compute_ev_for_line(line_books: Dict[str, Dict[str, Any]], alpha: float = 1.3) -> Dict[str, Dict[str, Any]]:
    """Compute fair odds and EV% for both sides on a single line cohort.

    line_books shape:
      {book: {"over": {price:int}, "under": {price:int}}}

    Returns: {"over": {fair_odds, ev_pct, best_book, best_odds}, "under": {...}}
    Missing sides are skipped.
    """
    # Collect books that have both sides so we can remove vig sensibly
    over_probs: List[float] = []
    under_probs: List[float] = []
    for sides in line_books.values():
        if "over" in sides and "under" in sides:
            o_price = sides["over"].get("price")
            u_price = sides["under"].get("price")
            if isinstance(o_price, int) and isinstance(u_price, int) and o_price != 0 and u_price != 0:
                over_probs.append(american_to_prob(o_price))
                under_probs.append(american_to_prob(u_price))

    # Require enough books per side
    if len(over_probs) < 3 or len(under_probs) < 3:
        return {}

    fair_over_p, fair_under_p = _remove_vig_power_mean(over_probs, under_probs, alpha)
    fair_over_odds = prob_to_am(fair_over_p)
    fair_under_odds = prob_to_am(fair_under_p)

    out: Dict[str, Dict[str, Any]] = {}

    for side, fair_p, fair_odds in (("over", fair_over_p, fair_over_odds), ("under", fair_under_p, fair_under_odds)):
        best_book, best_price = _best_price_for_side(line_books, side)
        if best_book is None or best_price is None:
            continue

        # Decimal payout for staking 1 unit
        d = am_to_dec(best_price)
        profit = d - 1.0
        ev = fair_p * profit - (1.0 - fair_p)

        out[side] = {
            "best_book": best_book,
            "best_odds": best_price,
            "fair_odds": fair_odds,
            "ev_pct": ev * 100.0,
        }

    return out


