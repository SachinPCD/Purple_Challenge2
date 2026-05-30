from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

class Settings(BaseSettings):
    # Database and Cache
    DATABASE_URL: str = Field(default="postgresql+asyncpg://apex:apex123@postgres:5432/apexretail")
    REDIS_URL: str = Field(default="redis://redis:6379/0")

    # Environment
    LOG_LEVEL: str = Field(default="INFO")
    ENV: str = Field(default="production")

    # File Paths
    STORE_LAYOUT_PATH: str = Field(default="/data/store_layout.json")
    POS_CSV_PATH: str = Field(default="/data/pos_transactions.csv")
    CLIPS_DIR: str = Field(default="/data/clips")
    EVENTS_OUTPUT_DIR: str = Field(default="/data/events")

    # Business Logic Constants
    REENTRY_BUFFER_SECONDS: int = Field(default=300)
    REID_SIMILARITY_THRESHOLD: float = Field(default=0.82)
    CROSS_CAMERA_SIMILARITY_THRESHOLD: float = Field(default=0.80)
    ZONE_DWELL_EMIT_INTERVAL_MS: int = Field(default=30000)
    QUEUE_ABANDON_WINDOW_SECONDS: int = Field(default=300)
    POS_CORRELATION_WINDOW_SECONDS: int = Field(default=300)

    # Anomaly Engine Limits
    ANOMALY_QUEUE_SPIKE_THRESHOLD: int = Field(default=5)
    ANOMALY_DEAD_ZONE_MINUTES: int = Field(default=30)
    STALE_FEED_THRESHOLD_MINUTES: int = Field(default=10)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()
