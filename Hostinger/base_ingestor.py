from __future__ import annotations

import json
import time
from contextlib import contextmanager
import hashlib
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from loguru import logger

# Reuse the same Upstash Redis client factory from player_resolver
# Expected signature: redis_client() -> redis.Redis
from common.player_resolver import redis_client

DEFAULT_TTL_SEC = 3 * 3600  # 3 hours


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def determine_primary_line(lines: Dict[str, Any], has_alternates: bool) -> Optional[str]:
    """
    Supports both shapes:
    NEW:
      lines[line] -> { "point": float|None, "sportsbooks": { book: { side:{...} } } }
    OLD:
      lines[line] -> { book: { side:{...} } }

    Picks the line with the most sportsbook coverage (any side having a price).
    """
    if not lines:
        return None

    counts: Dict[str, int] = {}
    for line_key, entry in lines.items():
        # detect shape
        books = entry.get("sportsbooks") if isinstance(entry, dict) and "sportsbooks" in entry else entry
        if not isinstance(books, dict):
            continue

        c = 0
        for _, sides in books.items():
            if isinstance(sides, dict) and any(
                isinstance(v, dict) and v.get("price") is not None for v in sides.values()
            ):
                c += 1
        counts[line_key] = c

    if counts:
        return max(counts.items(), key=lambda kv: kv[1])[0]

    try:
        return next(iter(lines.keys()))
    except StopIteration:
        return None


class BaseIngestor:
    """
    Vendor-agnostic helpers to persist normalized markets into Redis with unified keys.
    - Game lines use the NEW shape (point + sportsbooks nesting).
    - Player props keep the existing shape (books directly under each line).
    """

    def __init__(self, sport_code: str, vendor_sport_key: str, ttl_sec: int = DEFAULT_TTL_SEC):
        """
        sport_code: short code used in Redis keys (e.g., 'wnba', 'mlb')
        vendor_sport_key: vendor sport id (e.g., 'basketball_wnba', 'baseball_mlb')
        """
        self.sport = sport_code
        self.vendor_sport_key = vendor_sport_key
        self.ttl_sec = ttl_sec
        self.r = redis_client()

    # ---------- Redis key helpers ----------

    def game_key(self, event_id: str, market_key: str) -> str:
        return f"odds:{self.sport}:{event_id}:{market_key.lower()}"

    def prop_key(self, event_id: str, player_id: str | int, market: str) -> str:
        return f"odds:{self.sport}:{event_id}:{player_id}:{market.lower()}"

    def _bump_updated_index(self, pipe, redis_key: str):
        """
        Maintain a per-sport ZSET index of recently updated keys for downstream workers.
        """
        zkey = f"updated:{self.sport}"
        try:
            (pipe or self.r).zadd(zkey, {redis_key: int(time.time())})
        except Exception as e:
            logger.warning(f"Failed zadd {zkey}: {e}")

    @contextmanager
    def pipeline(self):
        """
        Use Redis pipelining to batch writes for a single event.
        """
        pipe = self.r.pipeline(transaction=False)
        try:
            yield pipe
            pipe.execute()
        except Exception as e:
            logger.error(f"pipeline execute failed: {e}")
            raise

    # ---------- Store: GAME LINES (NEW shape) ----------

    def store_game_market(self, payload: Dict[str, Any], *, pipe=None) -> Optional[str]:
        """
        Persist a normalized GAME market document.

        Accepts EITHER:
          OLD shape: lines[line] -> { "<book>": { "over"/"under"/"home"/"away": {...} } }
          NEW shape: lines[line] -> { "point": float|None, "sportsbooks": { "<book>": { sides... } } }

        Writes the NEW shape:
          lines: {
            "<line>": {
              "point": <float|None>,
              "sportsbooks": {
                "<book>": {
                  "is_standard": <bool>,  # true on primary_line, else false
                  "over"/"under"/"home"/"away": { "price": ..., "sid": ..., "link": ..., "last_update": ... }
                }
              }
            }
          }
        """
        required = ["event_id", "market_key", "lines", "home_team", "away_team", "commence_time"]
        for f in required:
            if f not in payload:
                logger.warning(f"store_game_market missing field: {f}")
                return None

        # Defaults
        payload = dict(payload)
        payload.setdefault("sport_key", self.vendor_sport_key)
        payload.setdefault("last_update", now_iso())
        payload.setdefault("has_alternates", False)

        # Ensure primary_line
        if not payload.get("primary_line"):
            payload["primary_line"] = determine_primary_line(payload["lines"], payload["has_alternates"])
        pl = payload.get("primary_line")

        # Normalize to NEW shape + flag is_standard
        normalized_lines: Dict[str, Any] = {}
        for line_key, entry in (payload.get("lines") or {}).items():
            # detect input shape
            if isinstance(entry, dict) and "sportsbooks" in entry:
                books = entry.get("sportsbooks") or {}
                point_val = entry.get("point")
            else:
                # OLD shape
                books = entry if isinstance(entry, dict) else {}
                point_val = None

            # derive numeric point if missing (pk -> None)
            if point_val is None:
                try:
                    point_val = None if line_key == "pk" else float(line_key)
                except Exception:
                    point_val = None

            # flag is_standard on the primary line for each sportsbook
            for book_name, sides in list(books.items()):
                if isinstance(sides, dict):
                    sides.setdefault("is_standard", line_key == pl)

            normalized_lines[line_key] = {
                "point": point_val,
                "sportsbooks": books,
            }

        payload["lines"] = normalized_lines

        # Write-if-changed using canonical JSON digest
        key = self.game_key(payload["event_id"], payload["market_key"])
        hash_key = f"odds:hash:{self.sport}:{payload['event_id']}:{payload['market_key'].lower()}"
        canon = json.dumps(payload, separators=(",", ":"), sort_keys=True)
        digest = hashlib.blake2b(canon.encode("utf-8"), digest_size=16).hexdigest()
        try:
            prev = self.r.get(hash_key)
            if prev == digest:
                # Unchanged — skip write and ZADD
                return None
        except Exception:
            prev = None

        try:
            (pipe or self.r).setex(key, self.ttl_sec, canon)
            (pipe or self.r).setex(hash_key, self.ttl_sec, digest)
            self._bump_updated_index(pipe, key)
            if pipe is None:
                logger.info(f"SET {key} ttl={self.ttl_sec}s (changed)")
            return key
        except Exception as e:
            logger.error(f"Redis error storing game market {key}: {e}")
            return None

    # ---------- Store: PLAYER PROPS (keeps existing shape) ----------

    def store_player_prop(self, payload: Dict[str, Any], *, pipe=None) -> Optional[str]:
        """
        Persist a normalized PLAYER PROP document.

        Expected shape (unchanged):
          lines[line] -> { "<book>": { "over"/"under" or "yes"/"no"/"price": {...} } }
        """
        required = ["event_id", "player_id", "market", "lines", "description"]
        for f in required:
            if f not in payload:
                logger.warning(f"store_player_prop missing field: {f}")
                return None

        payload = dict(payload)
        payload.setdefault("sport_key", self.vendor_sport_key)
        payload.setdefault("last_update", now_iso())
        payload.setdefault("has_alternates", False)

        if not payload.get("primary_line"):
            payload["primary_line"] = determine_primary_line(payload["lines"], payload["has_alternates"])

        key = self.prop_key(payload["event_id"], payload["player_id"], payload["market"])
        hash_key = f"odds:hash:{self.sport}:{payload['event_id']}:{payload['player_id']}:{payload['market'].lower()}"
        canon = json.dumps(payload, separators=(",", ":"), sort_keys=True)
        digest = hashlib.blake2b(canon.encode("utf-8"), digest_size=16).hexdigest()
        try:
            prev = self.r.get(hash_key)
            if prev == digest:
                return None
        except Exception:
            prev = None

        try:
            (pipe or self.r).setex(key, self.ttl_sec, canon)
            (pipe or self.r).setex(hash_key, self.ttl_sec, digest)
            self._bump_updated_index(pipe, key)
            if pipe is None:
                logger.info(f"SET {key} ttl={self.ttl_sec}s (changed)")
            return key
        except Exception as e:
            logger.error(f"Redis error storing player prop {key}: {e}")
            return None