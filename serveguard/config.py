"""Gateway settings. Every field can be set by flag or by SERVEGUARD_<NAME> in the environment."""
import dataclasses
from dataclasses import dataclass, field


@dataclass
class Config:
    upstream: str = "http://127.0.0.1:8000"
    # admission
    admission: str = "serveguard.admission:Admission"  # module:Class, see docs/research.md
    max_in_flight: int = 16
    max_queued: int = 32
    queue_timeout: float = 10.0
    max_per_client: int | None = None
    # request limits
    max_tokens_cap: int = 1024
    max_choices: int = 4
    max_body: int = 256 * 1024
    # rate limits, per client
    requests_per_s: float | None = None
    request_burst: float | None = None
    tokens_per_min: int | None = None
    # timeouts, seconds
    connect_timeout: float = 5.0
    first_byte_timeout: float = 30.0  # streaming requests only
    idle_timeout: float = 30.0  # longest silence between streamed chunks
    total_timeout: float = 120.0  # from arrival, including queueing
    # resilience
    max_retries: int = 2
    breaker_window: int = 20
    breaker_min_volume: int = 10
    breaker_ratio: float = 0.5
    breaker_cooldown: float = 5.0
    # shutdown
    drain_delay: float = 5.0  # keep serving while load balancers notice /readyz failing
    drain_timeout: float = 30.0
    # security
    keys: dict = field(default_factory=dict)  # {client: sha256 hex}
    upstream_api_key: str | None = None
    isolate_prefix_cache: bool = True  # send a per-client vLLM cache_salt
    cache_salt_secret: str | None = None  # set it to keep salts stable across restarts


def tunables():
    """Fields that map one-to-one onto flags: name and type."""
    for f in dataclasses.fields(Config):
        if f.name in ("keys", "upstream_api_key", "cache_salt_secret", "isolate_prefix_cache"):
            continue
        kind = f.type if isinstance(f.type, type) else f.type.__args__[0]
        yield f.name, kind, f.default
