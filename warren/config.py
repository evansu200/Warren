"""Configuration: config.yaml (assumptions) + .env (secrets). Secrets are never logged or displayed."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"


class Weights(BaseModel):
    business_quality: float = 35
    financial_strength: float = 25
    capital_allocation: float = 15
    valuation: float = 25

    def normalized(self) -> dict[str, float]:
        raw = self.model_dump()
        total = sum(max(v, 0) for v in raw.values()) or 1.0
        return {k: max(v, 0) / total for k, v in raw.items()}


class Scenario(BaseModel):
    growth_multiplier: float = 0.75
    growth_floor: float = 0.0
    growth_cap: float = 0.10
    fixed_growth: float = 0.05
    discount_rate: float = 0.10
    terminal_growth: float = 0.025


class AggressiveThresholds(BaseModel):
    growth_above: float = 0.12
    terminal_value_share_above: float = 0.75
    min_discount_terminal_spread: float = 0.06
    min_history_years: int = 7


class DCFConfig(BaseModel):
    base_earnings: Literal["avg3", "latest"] = "avg3"
    growth_mode: Literal["historical", "fixed"] = "historical"
    high_growth_years: int = 5
    fade_years: int = 5
    treasury_spread_floor: float = 0.04
    scenarios: dict[str, Scenario] = Field(
        default_factory=lambda: {
            "bear": Scenario(growth_multiplier=0.5, growth_cap=0.06, fixed_growth=0.02, discount_rate=0.11, terminal_growth=0.02),
            "base": Scenario(),
            "bull": Scenario(growth_multiplier=1.0, growth_cap=0.15, fixed_growth=0.08, discount_rate=0.09, terminal_growth=0.03),
        }
    )
    aggressive: AggressiveThresholds = Field(default_factory=AggressiveThresholds)


class Filters(BaseModel):
    min_years_of_data: int = 5
    max_negative_fcf_recent: int = 2
    max_debt_to_equity: float = 3.0
    debt_to_equity_needs_nd_ebitda_above: float = 2.5
    max_net_debt_to_ebitda: float = 4.0
    min_avg_dollar_volume: float = 5_000_000
    min_market_cap: float = 1_000_000_000
    exclude_financials: bool = True
    financial_sic_ranges: list[list[int]] = Field(default_factory=lambda: [[6000, 6411], [6798, 6798]])


class CacheTTL(BaseModel):
    fundamentals_days: float = 7
    prices_days: float = 1
    macro_days: float = 1
    news_hours: float = 12
    filings_text_days: float = 30


class RateLimits(BaseModel):
    edgar_requests_per_second: float = 8
    yahoo_delay_seconds: float = 1.5
    finnhub_per_minute: int = 55
    fmp_daily_budget: int = 250
    alphavantage_daily_budget: int = 25
    fetch_batch_size: int = 60


class Settings(BaseModel):
    universe: str = "default50"
    top: int = 10
    data_dir: str = "data"
    reports_dir: str = "reports"
    llm_provider: Literal["none", "ollama", "gemini"] = "none"
    ollama_model: str = "llama3.1:8b"
    gemini_model: str = "gemini-2.5-flash"
    chat_provider: Literal["auto", "none", "ollama", "gemini"] = "auto"
    chat_max_tool_steps: int = 6
    live_quote_seconds: float = 60
    weights: Weights = Field(default_factory=Weights)
    missing_metric_points: float = 25
    qualitative_max_adjustment: float = 10
    dcf: DCFConfig = Field(default_factory=DCFConfig)
    filters: Filters = Field(default_factory=Filters)
    cache: CacheTTL = Field(default_factory=CacheTTL)
    rate_limits: RateLimits = Field(default_factory=RateLimits)
    crosscheck_tolerance: float = 0.10
    use_system_cert_store: bool = True

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def reports_path(self) -> Path:
        p = Path(self.reports_dir)
        return p if p.is_absolute() else PROJECT_ROOT / p


class Secrets(BaseModel):
    """Loaded from environment / .env. Use `status()` for display; never print values."""

    sec_email: str | None = None
    fred_key: str | None = None
    finnhub_key: str | None = None
    fmp_key: str | None = None
    alphavantage_key: str | None = None
    gemini_key: str | None = None
    ollama_host: str = "http://localhost:11434"

    def status(self) -> dict[str, bool]:
        return {
            "SEC_USER_AGENT_EMAIL": bool(self.sec_email),
            "FRED_API_KEY": bool(self.fred_key),
            "FINNHUB_API_KEY": bool(self.finnhub_key),
            "FMP_API_KEY": bool(self.fmp_key),
            "ALPHAVANTAGE_API_KEY": bool(self.alphavantage_key),
            "GEMINI_API_KEY": bool(self.gemini_key),
        }

    def __repr__(self) -> str:  # never leak keys into logs/tracebacks
        return f"Secrets({self.status()})"

    __str__ = __repr__


def load_settings(path: str | Path | None = None) -> Settings:
    cfg_path = Path(path) if path else DEFAULT_CONFIG_PATH
    data: dict = {}
    if cfg_path.exists():
        with open(cfg_path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    return Settings.model_validate(data)


def load_secrets() -> Secrets:
    load_dotenv(PROJECT_ROOT / ".env", override=False)

    def env(name: str) -> str | None:
        v = os.getenv(name, "").strip()
        return v or None

    return Secrets(
        sec_email=env("SEC_USER_AGENT_EMAIL"),
        fred_key=env("FRED_API_KEY"),
        finnhub_key=env("FINNHUB_API_KEY"),
        fmp_key=env("FMP_API_KEY"),
        alphavantage_key=env("ALPHAVANTAGE_API_KEY"),
        gemini_key=env("GEMINI_API_KEY"),
        ollama_host=env("OLLAMA_HOST") or "http://localhost:11434",
    )
