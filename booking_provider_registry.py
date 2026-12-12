"""Central capability registry for booking-code and conversion integrations.

Registry metadata is deliberately separate from execution. A provider is not
eligible for live booking merely because it is registered: it must be enabled,
have credentials, pass its health/quota gate, and support the slip's markets.
No provider is called from this module.
"""
from dataclasses import asdict, dataclass
import os
from typing import FrozenSet, Optional, Tuple


@dataclass(frozen=True)
class ProviderSpec:
    provider_id: str
    display_name: str
    role: str  # booking_engine | conversion
    independence_group: str
    env_enabled: str
    env_credentials: Tuple[str, ...]
    sports: FrozenSet[str]
    notes: str = ""
    enabled_by_default: bool = False

    def configured(self, environ=None) -> bool:
        env = os.environ if environ is None else environ
        enabled = str(env.get(self.env_enabled, "false")).strip().lower() == "true"
        credentials = any(
            part.strip()
            for variable in self.env_credentials
            for part in str(env.get(variable, "")).split(",")
        )
        return enabled and credentials

    def supports(self, sports) -> bool:
        requested = {str(sport).strip().lower() for sport in sports if sport}
        return bool(requested) and requested.issubset(self.sports)


ALL_SPORTS = frozenset({
    "football", "soccer", "basketball", "tennis", "baseball",
    "ice_hockey", "american_football", "cricket", "rugby_league",
    "rugby_union", "handball", "aussie_rules", "lacrosse", "mma", "boxing",
})

PROVIDERS = (
    ProviderSpec(
        provider_id="manage_bet_codes",
        display_name="Manage Bet Codes",
        role="booking_engine",
        independence_group="manage_bet_codes",
        env_enabled="MANAGE_BET_CODES_ENABLED",
        env_credentials=("FANSPORT_MBC_API_KEY", "FANSPORT_MBC_API_KEYS"),
        sports=ALL_SPORTS,
        notes=("Shared API currently used by the FanSport adapter; not an independent "
               "FanSport engine. Sport slugs are adapter-mapped; bookmaker/market "
               "availability must still be checked dynamically."),
    ),
    ProviderSpec(
        provider_id="mybetcode",
        display_name="MyBetCode",
        role="booking_engine",
        independence_group="mybetcode",
        env_enabled="MYBETCODE_ENABLED",
        env_credentials=("MYBETCODE_API_KEY", "MYBETCODE_API_KEYS"),
        sports=frozenset({"football", "soccer", "basketball"}),
        notes="Independent API; current adapter supports football and basketball only.",
    ),
    ProviderSpec(
        provider_id="betpawa_direct_ke",
        display_name="BetPawa Direct Kenya",
        role="booking_engine",
        independence_group="betpawa_direct_ke",
        env_enabled="BETPAWA_DIRECT_BOOKING_ENABLED",
        env_credentials=("BETPAWA_DIRECT_API_KEY",),
        sports=frozenset({"football"}),
        notes="Direct integration remains opt-in and subject to operator permission and verification.",
    ),
    ProviderSpec(
        provider_id="sportybet_direct_ke",
        display_name="SportyBet Direct Kenya",
        role="booking_engine",
        independence_group="sportybet_direct_ke",
        env_enabled="SPORTYBET_DIRECT_BOOKING_ENABLED",
        env_credentials=("SPORTYBET_DIRECT_API_KEY",),
        sports=frozenset({"football", "basketball"}),
        notes="Direct integration remains disabled pending regional/API verification.",
    ),
    ProviderSpec(
        provider_id="argbet_melbet_conversion",
        display_name="ArgBet to Melbet",
        role="conversion",
        independence_group="argbet",
        env_enabled="ARGBET_CONVERSION_ENABLED",
        env_credentials=("ARGBET_API_KEY",),
        sports=frozenset(),
        notes="Conversion only; requires a previously verified source code and is not a booking engine.",
    ),
)


def get_provider(provider_id: str) -> Optional[ProviderSpec]:
    return next((item for item in PROVIDERS if item.provider_id == provider_id), None)


def list_providers(role=None):
    items = PROVIDERS if role is None else tuple(p for p in PROVIDERS if p.role == role)
    result = []
    for item in items:
        value = asdict(item)
        value["sports"] = sorted(item.sports)
        value["env_credentials"] = list(item.env_credentials)
        result.append(value)
    return result


def configured_providers(role="booking_engine", sports=None, environ=None):
    """Return configured candidates only; this does not imply provider health."""
    requested_sports = tuple(sports or ())
    return [
        provider for provider in PROVIDERS
        if provider.role == role
        and provider.configured(environ)
        and (not requested_sports or provider.supports(requested_sports))
    ]


def independent_booking_engine_count():
    return len({
        p.independence_group for p in PROVIDERS if p.role == "booking_engine"
    })
