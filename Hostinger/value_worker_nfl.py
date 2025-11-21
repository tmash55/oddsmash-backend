#!/usr/bin/env python3
"""
NFL Value Worker — Consumes props:nfl:alt:x and writes simple "value" opportunities.

Definition of value (simple): For each SID's alternate family, for each line and side
(over/under), compute the average decimal odds across all books that offer that exact
line and side. Any book whose decimal odds exceed the average has advantage_pct =
(dec / avg_dec - 1). If advantage_pct > 0, we emit a value row.

Stored keys:
- value:nfl:rows (HASH: {vid: JSON})
- value:nfl:cs   (HASH: {vid: sha1(json)})
- value:nfl:sort:pregame:best (ZSET: score=advantage_pct, member=vid)
- value:nfl:sort:live:best    (ZSET: score=advantage_pct, member=vid)
- value:nfl:v (INT: version; incremented on publish)
- value:nfl:x (STREAM: deltas for replay)
- value:all:v, value:all:x (global versions/stream)

Notes:
- Uses props:nfl:rows:alt:{sid} families written by the ingestor.
- Consumer group: valcg_alt:nfl
"""

import os
import json
import time
import hashlib
from typing import Dict, List, Tuple, Set, Any

import redis
from loguru import logger
from dotenv import load_dotenv


# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------

load_dotenv("/opt/oddsmash/.env", override=False)

UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

SPORT = "nfl"
WORKER_ID = os.getenv("WORKER_ID", f"value_worker_{SPORT}_{os.getpid()}")

def get_redis_client() -> redis.Redis:
    return redis.Redis(
        host=UPSTASH_URL.replace("https://", "").split(":")[0] if UPSTASH_URL else "",
        port=6379,
        password=UPSTASH_TOKEN,
        ssl=True,
        decode_responses=True,
    )

# Input streams/keys
PROPS_ALT_STREAM = f"props:{SPORT}:alt:x"
PROPS_ROWS_ALT_PREFIX = f"props:{SPORT}:rows:alt:"

# Output keys
VALUE_ROWS = f"value:{SPORT}:rows"
VALUE_CS = f"value:{SPORT}:cs"
VALUE_SORT_PRE = f"value:{SPORT}:sort:pregame:best"
VALUE_SORT_LIVE = f"value:{SPORT}:sort:live:best"

VALUE_V = f"value:{SPORT}:v"
VALUE_ALL_V = "value:all:v"
VALUE_STREAM = f"value:{SPORT}:x"
VALUE_ALL_STREAM = "value:all:x"

ALT_CONSUMER_GROUP = f"valcg_alt:{SPORT}"

VALUE_ZSET_TOPK = int(os.getenv("VALUE_ZSET_TOPK", "200"))
EPSILON = 1e-9

logger.add(f"/opt/oddsmash/logs/value_worker_{SPORT}.log", rotation="10 MB", retention="14 days")


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------

def sha1_str(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()

def american_to_decimal(odds_am: int) -> float:
    if odds_am >= 0:
        return 1.0 + odds_am / 100.0
    return 1.0 + 100.0 / float(abs(odds_am))

def round_float(x: float, n: int) -> float:
    try:
        return round(float(x), n)
    except Exception:
        return x

def make_vid(eid: str, ent: str, mkt: str, line: float, side: str, book: str) -> str:
    # stable id for a value row
    return f"{eid}|{ent}|{mkt}|{round_float(line, 1)}|{book}|{side}"


# ----------------------------------------------------------------------------
# Core logic
# ----------------------------------------------------------------------------

def compute_value_rows_from_family(family: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Given an alternate-lines family, compute simple value rows.
    Returns list of dict rows ready to serialize.
    """
    rows: List[Dict[str, Any]] = []

    eid = family.get("eid", "")
    ent = family.get("ent", "")
    mkt = family.get("mkt", "")
    ev_meta = family.get("ev", {})
    is_live = bool(ev_meta.get("live", False))
    scope = "live" if is_live else "pregame"
    ts = int(family.get("ts", int(time.time() * 1000)))

    if not (eid and ent and mkt):
        return rows

    for line_entry in family.get("lines", []):
        ln = line_entry.get("ln")
        if ln is None:
            continue
        books_at_line: Dict[str, Dict[str, Any]] = line_entry.get("books", {})

        for side in ("over", "under"):
            # collect decimal odds across books
            dec_odds: List[Tuple[str, float, int, str, str]] = []  # (book, dec, am, desktop, mobile)
            for book, sides in books_at_line.items():
                if not isinstance(sides, dict):
                    continue
                side_data = sides.get(side)
                if not side_data:
                    continue
                price = side_data.get("price")
                if price is None:
                    continue
                try:
                    am = int(price)
                except Exception:
                    continue
                dec = american_to_decimal(am)
                dec_odds.append((book, dec, am, side_data.get("u", ""), side_data.get("m") or None))

            if len(dec_odds) < 2:
                continue  # need at least 2 books to compare

            avg_dec = sum(d for _, d, _, _, _ in dec_odds) / float(len(dec_odds))
            if avg_dec < EPSILON:
                continue

            for book, dec, am, desk, mob in dec_odds:
                if dec <= avg_dec + 1e-12:
                    continue
                advantage = (dec / avg_dec) - 1.0
                vid = make_vid(eid, ent, mkt, ln, side, book)
                row = {
                    "vid": vid,
                    "sport": SPORT,
                    "eid": eid,
                    "ent": ent,
                    "mkt": mkt,
                    "line": round_float(ln, 1),
                    "side": side,
                    "book": book,
                    "odds": {
                        "am": am,
                        "dec": round_float(dec, 5),
                        "ts": ts,
                    },
                    "avg": {
                        "dec": round_float(avg_dec, 5)
                    },
                    "advantage_pct": round_float(advantage, 6),
                    "links": {
                        "desktop": desk,
                        "mobile": mob,
                    },
                    "meta": {
                        "scope": scope,
                        "last_computed": int(time.time() * 1000),
                    },
                }
                rows.append(row)

    return rows


def write_value_rows(r: redis.Redis, rows: List[Dict[str, Any]]) -> Tuple[Set[str], Set[str]]:
    """
    Write value rows with checksum-based dedupe.
    Returns (added, updated) vids.
    """
    if not rows:
        return set(), set()

    vids = [row["vid"] for row in rows]
    existing_cs = r.hmget(VALUE_CS, vids)

    pipe = r.pipeline(transaction=False)
    added: Set[str] = set()
    updated: Set[str] = set()

    for i, row in enumerate(rows):
        vid = vids[i]
        json_str = json.dumps(row, separators=(",", ":"))
        cs = sha1_str(json_str)
        old_cs = existing_cs[i]
        if old_cs and str(old_cs) == cs:
            continue

        pipe.hset(VALUE_ROWS, vid, json_str)
        pipe.hset(VALUE_CS, vid, cs)

        scope = row.get("meta", {}).get("scope", "pregame")
        score = float(row.get("advantage_pct", 0.0))
        if scope == "live":
            pipe.zadd(VALUE_SORT_LIVE, {vid: score})
            pipe.zremrangebyrank(VALUE_SORT_LIVE, 0, -(VALUE_ZSET_TOPK + 1))
        else:
            pipe.zadd(VALUE_SORT_PRE, {vid: score})
            pipe.zremrangebyrank(VALUE_SORT_PRE, 0, -(VALUE_ZSET_TOPK + 1))

        if old_cs is None:
            added.add(vid)
        else:
            updated.add(vid)

    try:
        pipe.execute()
    except Exception as e:
        logger.error(f"Failed to write value rows: {e}")
        return set(), set()

    return added, updated


def publish_value_deltas(r: redis.Redis, add: Set[str], upd: Set[str]) -> None:
    if not (add or upd):
        return
    try:
        pipe = r.pipeline(transaction=False)
        pipe.incr(VALUE_V)
        pipe.incr(VALUE_ALL_V)
        v_sport, v_all = pipe.execute()

        payload = {
            "v": int(v_sport or 0),
            "sport": SPORT,
            "add": list(add)[:500],
            "upd": list(upd)[:500],
            "del": [],
            "ts": int(time.time() * 1000),
        }
        all_payload = dict(payload)
        all_payload["v"] = int(v_all or 0)

        r.xadd(VALUE_STREAM, {k: json.dumps(v) if isinstance(v, (list, dict)) else str(v) for k, v in payload.items()}, maxlen=20000, approximate=True)
        r.xadd(VALUE_ALL_STREAM, {k: json.dumps(v) if isinstance(v, (list, dict)) else str(v) for k, v in all_payload.items()}, maxlen=50000, approximate=True)
    except Exception as e:
        logger.warning(f"Failed to publish value deltas: {e}")


# ----------------------------------------------------------------------------
# Stream consumer
# ----------------------------------------------------------------------------

def process_sid(r: redis.Redis, sid: str) -> Tuple[Set[str], Set[str]]:
    try:
        alt_json = r.get(f"{PROPS_ROWS_ALT_PREFIX}{sid}")
    except Exception as e:
        logger.error(f"GET alt family failed: {e}")
        return set(), set()
    if not alt_json:
        return set(), set()
    try:
        family = json.loads(alt_json)
    except Exception as e:
        logger.warning(f"Parse alt family failed for SID {sid}: {e}")
        return set(), set()

    rows = compute_value_rows_from_family(family)
    return write_value_rows(r, rows)


def run_stream_consumer(r: redis.Redis) -> None:
    logger.info(f"Starting value stream consumer: group={ALT_CONSUMER_GROUP} worker={WORKER_ID}")
    try:
        r.xgroup_create(PROPS_ALT_STREAM, ALT_CONSUMER_GROUP, id="$", mkstream=True)
        logger.info(f"Created consumer group: {ALT_CONSUMER_GROUP}")
    except redis.exceptions.ResponseError as e:
        if "BUSYGROUP" in str(e):
            logger.info(f"Consumer group {ALT_CONSUMER_GROUP} already exists")
        else:
            logger.error(f"Failed to create consumer group: {e}")
            raise

    logger.info("Entering main loop...")
    while True:
        try:
            entries = r.xreadgroup(
                groupname=ALT_CONSUMER_GROUP,
                consumername=WORKER_ID,
                streams={PROPS_ALT_STREAM: ">"},
                count=256,
                block=500
            )
            if not entries:
                continue

            batch_sids: List[str] = []
            entry_ids: List[str] = []
            for _, stream_entries in entries:
                for entry_id, fields in stream_entries:
                    sid = fields.get("sid") if isinstance(fields, dict) else None
                    if sid:
                        batch_sids.append(sid)
                        entry_ids.append(entry_id)

            added_total: Set[str] = set()
            updated_total: Set[str] = set()
            for sid in batch_sids:
                add, upd = process_sid(r, sid)
                added_total.update(add)
                updated_total.update(upd)

            if added_total or updated_total:
                publish_value_deltas(r, added_total, updated_total)

            for entry_id in entry_ids:
                r.xack(PROPS_ALT_STREAM, ALT_CONSUMER_GROUP, entry_id)
        except KeyboardInterrupt:
            logger.info("Shutting down...")
            break
        except Exception as e:
            logger.error(f"Stream error: {e}")
            time.sleep(1)


def main():
    r = get_redis_client()
    run_stream_consumer(r)


if __name__ == "__main__":
    main()








