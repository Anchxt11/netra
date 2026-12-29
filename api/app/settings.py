import secrets

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://soc:soc@postgres:5432/soc"

    kafka_bootstrap: str = "redpanda:9092"
    topic_enriched: str = "events.enriched"
    topic_alerts: str = "alerts"
    kafka_group_prefix: str = "serving"

    clickhouse_host: str = "clickhouse"
    clickhouse_port: int = 8123
    clickhouse_user: str = "default"
    clickhouse_password: str = ""
    clickhouse_db: str = "default"
    clickhouse_table: str = "events_enriched"

    jwt_secret: str = ""               # signs the sign-in tokens; empty: a new random one at each start
    jwt_alg: str = "HS256"
    jwt_ttl_minutes: int = 60

    admin_username: str = "admin"
    admin_password: str = "admin12345"
    analyst_username: str = "analyst"
    analyst_password: str = "analyst12345"

    gateway_key: str = ""              # what the gateways show to ask for their fixes; empty: made at the first start
    gateway_key_file: str = "/run/netra/gateway.key"  # and kept here, for a gateway on this machine

    cors_origins: str = "*"            # comma separated
    ws_flush_ms: int = 250             # event batching interval
    ws_max_events_per_push: int = 200  # cap per push; extras are counted in `dropped`
    kpi_interval_seconds: int = 5      # how often the KPI loop reads ClickHouse

    @field_validator("jwt_secret", mode="after")
    @classmethod
    def _never_a_known_secret(cls, v: str) -> str:
        """A default written here would be public, and anyone could sign themselves in as admin with it.
        With a random one, a restart just asks people to sign in again."""
        return v or secrets.token_hex(32)


settings = Settings()
