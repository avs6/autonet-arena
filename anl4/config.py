"""The one place configuration is read.

Process-level settings come from a few ANL4_* environment variables, read once here.
Operator settings (model provider, autonomy defaults) live in a JSON file under the
runtime directory and are edited through the API.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

ROOT = Path(__file__).resolve().parents[1]


class Limits(BaseModel):
    """Resource budget for one laptop. The generator enforces these."""
    max_crans: int = 6
    max_gnbs: int = 12
    max_ues: int = 120
    max_ues_per_gnb: int = 60


class ProcessConfig(BaseModel):
    stack: str = "anl4-lab"
    runtime_dir: Path = ROOT / ".anl4-runtime" / "v4"
    topologies_dir: Path = ROOT / "topologies"
    lan_subnet: str | None = "192.168.1.0/24"  # besides loopback, who may reach the console; None for nobody
    telemetry_interval_s: float = 2.0
    limits: Limits = Field(default_factory=Limits)


def _load_process() -> ProcessConfig:
    values: dict = {}
    if os.environ.get("ANL4_STACK"):
        values["stack"] = os.environ["ANL4_STACK"]
    if os.environ.get("ANL4_RUNTIME_DIR"):
        values["runtime_dir"] = Path(os.environ["ANL4_RUNTIME_DIR"])
    if os.environ.get("ANL4_LAN_SUBNET"):
        values["lan_subnet"] = os.environ["ANL4_LAN_SUBNET"]
    return ProcessConfig(**values)


CONFIG = _load_process()


class ModelSettings(BaseModel):
    provider: Literal["ollama", "openrouter", "openai"] = "ollama"
    endpoint: str | None = None
    model: str = "huihui_ai/qwen3.5-abliterated:9b"
    temperature: float = Field(default=0, ge=0, le=1)
    api_key: str | None = None  # stored locally, never returned by the API

    @property
    def base_url(self) -> str:
        if self.provider == "openrouter":
            return "https://openrouter.ai/api/v1"
        return (self.endpoint or "http://127.0.0.1:11434").rstrip("/")


class AlertSettings(BaseModel):
    """Where to say that a fix waits for approval."""
    kind: Literal["off", "slack", "teams"] = "off"
    url: str | None = None  # the incoming webhook: a secret, stored locally and never returned by the API
    console_url: str | None = None  # how people reach this console, for the link in the message

    @field_validator("url", "console_url")
    @classmethod
    def absolute(cls, value: str | None) -> str | None:
        value = (value or "").strip().rstrip("/") or None
        if value and not (urlsplit(value).scheme in {"http", "https"} and urlsplit(value).hostname):
            raise ValueError("must be an absolute http or https address")
        return value


class OperatorSettings(BaseModel):
    model: ModelSettings = Field(default_factory=ModelSettings)
    autonomy_level: int = Field(default=3, ge=3, le=4)
    two_person: bool = False
    harnesses_on_open: list[str] = Field(default_factory=lambda: ["rules"])
    lab_mode: bool = True
    # Show wall: run storylines on their own after this many idle minutes. 0 is off.
    attract_idle_min: int = Field(default=0, ge=0, le=240)
    alerts: AlertSettings = Field(default_factory=AlertSettings)


def settings_path() -> Path:
    return CONFIG.runtime_dir / "settings.json"


def load_settings() -> OperatorSettings:
    path = settings_path()
    if path.exists():
        return OperatorSettings.model_validate_json(path.read_text(encoding="utf-8"))
    return OperatorSettings()


def save_settings(settings: OperatorSettings) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(settings.model_dump(mode="json"), indent=2), encoding="utf-8")
    pending.replace(path)
