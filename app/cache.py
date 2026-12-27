"""Redis cache helpers for content-hash invoice deduplication."""

import hashlib
import logging

from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Invoice


logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 7 * 24 * 60 * 60


def compute_file_hash(pdf_bytes: bytes) -> str:
    """Return the SHA-256 content hash used as the idempotency key."""

    return hashlib.sha256(pdf_bytes).hexdigest()


def cache_key(file_hash: str) -> str:
    """Build the namespaced Redis key for one file hash."""

    return f"invoice:hash:{file_hash}"


def create_redis_client() -> Redis:
    """Create a synchronous Redis client for cache operations."""

    return Redis.from_url(settings.redis_url, decode_responses=True)


def get_cached_invoice_id(redis_client: Redis, file_hash: str) -> int | None:
    """Read a cached invoice ID, treating malformed values as cache misses."""

    try:
        value = redis_client.get(cache_key(file_hash))
    except RedisError as exc:
        logger.warning("Redis cache read failed: %s", exc)
        return None

    if value is None:
        return None

    try:
        return int(value)
    except (TypeError, ValueError):
        logger.warning("Ignoring malformed Redis invoice ID for hash %s", file_hash)
        try:
            redis_client.delete(cache_key(file_hash))
        except RedisError:
            pass
        return None


def cache_invoice_id(
    redis_client: Redis,
    file_hash: str,
    invoice_id: int,
    ttl_seconds: int = CACHE_TTL_SECONDS,
) -> bool:
    """Cache an invoice ID with an expiry and report whether Redis accepted it."""

    try:
        return bool(
            redis_client.set(
                cache_key(file_hash),
                str(invoice_id),
                ex=ttl_seconds,
            )
        )
    except RedisError as exc:
        logger.warning("Redis cache write failed: %s", exc)
        return False


def cache_persisted_invoice(file_hash: str, invoice_id: int) -> bool:
    """Write a post-persistence cache entry without failing the business transaction."""

    try:
        client = create_redis_client()
    except RedisError as exc:
        logger.warning("Redis client creation failed: %s", exc)
        return False

    try:
        return cache_invoice_id(client, file_hash, invoice_id)
    finally:
        client.close()


def find_invoice_id_by_hash(
    redis_client: Redis,
    session: Session,
    file_hash: str,
) -> int | None:
    """Use Redis first, then PostgreSQL when the cache is cold.

    PostgreSQL remains authoritative on a cache miss. A database hit is repopulated into
    Redis so a later identical upload takes the fast path.
    """

    cached_id = get_cached_invoice_id(redis_client, file_hash)
    if cached_id is not None:
        return cached_id

    invoice_id = session.scalar(
        select(Invoice.id).where(Invoice.file_hash == file_hash)
    )
    if invoice_id is not None:
        cache_invoice_id(redis_client, file_hash, int(invoice_id))
        return int(invoice_id)

    return None
