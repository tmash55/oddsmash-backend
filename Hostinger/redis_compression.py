"""
Redis data compression utilities.
Compresses JSON data before storing to reduce bandwidth by 60-70%.
"""

import json
import gzip
import base64
from typing import Any, Dict, Optional

def compress_json(data: Dict[str, Any]) -> str:
    """
    Compress JSON data with gzip.
    Returns base64-encoded compressed string.
    
    Typical compression ratios:
    - Props rows: 70-80% smaller
    - EV rows: 60-70% smaller
    """
    json_str = json.dumps(data, separators=(",", ":"))
    compressed = gzip.compress(json_str.encode('utf-8'), compresslevel=6)
    return base64.b64encode(compressed).decode('ascii')

def decompress_json(compressed_str: str) -> Dict[str, Any]:
    """
    Decompress gzip JSON data.
    """
    try:
        compressed = base64.b64decode(compressed_str.encode('ascii'))
        decompressed = gzip.decompress(compressed)
        return json.loads(decompressed.decode('utf-8'))
    except Exception:
        # Fallback: try parsing as uncompressed (for migration)
        return json.loads(compressed_str)

# Example usage in ingestor:
def store_compressed_row(pipe, key: str, data: Dict[str, Any], ttl: Optional[int] = None):
    """Store data with compression."""
    compressed = compress_json(data)
    if ttl:
        pipe.setex(key, ttl, compressed)
    else:
        pipe.set(key, compressed)

def get_compressed_row(redis_client, key: str) -> Optional[Dict[str, Any]]:
    """Retrieve and decompress data."""
    compressed = redis_client.get(key)
    if not compressed:
        return None
    return decompress_json(compressed)

# Batch operations with compression
def store_compressed_hash(pipe, hash_key: str, field: str, data: Dict[str, Any]):
    """Store hash field with compression."""
    compressed = compress_json(data)
    pipe.hset(hash_key, field, compressed)

def get_compressed_hash(redis_client, hash_key: str, field: str) -> Optional[Dict[str, Any]]:
    """Retrieve and decompress hash field."""
    compressed = redis_client.hget(hash_key, field)
    if not compressed:
        return None
    return decompress_json(compressed)

