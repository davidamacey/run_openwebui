"""Gateway settings read once from the environment."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

LEGACY_DEFAULT_PROFILE = "one-card"


def _secret_file(path: str) -> str:
    """The line in a mounted secret file, or "" when none is set up or it cannot be read."""
    if not path:
        return ""
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError as err:
        log.warning("cannot read %s: %s", path, err.__class__.__name__)
        return ""


@dataclass(frozen=True)
class Settings:
    api_key: str
    swap_url: str
    registry_path: Path
    schema_path: Path
    generated_dir: Path
    data_dir: Path
    profile: str
    service_token: str = ""  # OpenSpeakers
    sound_token: str = ""  # OpenSoundRoom
    audio_engine: str = ""  # HEARTH_AUDIO_ENGINE
    engine_key: str = ""  # Hearth's own key for the shared audio engine
    ntfy_url: str = ""
    ntfy_token: str = ""
    alert_click_url: str = ""
    alert_interval_s: float = 60.0
    probe_timeout_s: float = 2.0
    status_cache_s: float = 2.0
    connection_timeout_s: float = 3.0
    connection_slow_s: float = 2.0
    connections_cache_s: float = 15.0
    video_connect_timeout_s: float = 10.0
    video_read_timeout_s: float = 1800.0
    queue_bound: int = 4
    retry_after_s: int = 60
    max_records: int = 64
    max_files: int = 20
    file_ttl_s: int = 3600

    @property
    def service_tokens(self) -> dict[str, str]:
        """Bearer tokens by the name a registry entry gives in `token_env`."""
        return {
            "OPENSPEAKERS_API_TOKEN": self.service_token,
            "OPENSOUNDROOM_API_TOKEN": self.sound_token,
            "HEARTH_ENGINE_KEY": self.engine_key,
        }

    @property
    def videos_dir(self) -> Path:
        return self.data_dir / "videos"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = dict(os.environ) if env is None else env
        key = env.get("HEARTH_API_KEY", "")
        if not key:
            raise RuntimeError("HEARTH_API_KEY is not set")
        return cls(
            api_key=key,
            swap_url=env.get("HEARTH_SWAP_URL", "http://hearth-swap:8080").rstrip("/"),
            registry_path=Path(env.get("HEARTH_REGISTRY", "/etc/hearth/registry.yaml")),
            schema_path=Path(
                env.get("HEARTH_REGISTRY_SCHEMA", "/etc/hearth/registry.schema.json")
            ),
            generated_dir=Path(env.get("HEARTH_GENERATED", "/etc/hearth/generated")),
            data_dir=Path(env.get("HEARTH_GATEWAY_DATA", "/data")),
            profile=env.get("HEARTH_PROFILE") or LEGACY_DEFAULT_PROFILE,
            service_token=env.get("OPENSPEAKERS_API_TOKEN", ""),
            sound_token=env.get("OPENSOUNDROOM_API_TOKEN", ""),
            audio_engine=env.get("HEARTH_AUDIO_ENGINE", ""),
            engine_key=_secret_file(env.get("HEARTH_ENGINE_KEY_FILE", "")),
            ntfy_url=env.get("HEARTH_NTFY_URL", ""),
            ntfy_token=env.get("HEARTH_NTFY_TOKEN", ""),
            alert_click_url=env.get("HEARTH_PUBLIC_URL", ""),
        )
