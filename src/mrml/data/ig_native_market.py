"""Endpoint-specific, diagnostic-only IG market observations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from mrml.broker.evidence import Scope
from mrml.data.ig_execution_market import (
    IGExecutionMarket,
    NativeField,
    _boolean,
    _bounded_native_decimal,
    _currency,
    _field,
    _rows,
    _token,
    parse_market_fields,
)

MarketVersion = Literal[2, 4]
QuoteProgress = Literal["advanced", "repeated", "regressed"]
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class IGReadTiming:
    started_at: datetime
    received_at: datetime
    started_tick: float
    received_tick: float

    @property
    def elapsed_seconds(self) -> float:
        return self.received_tick - self.started_tick


@dataclass(frozen=True)
class IGQuoteTimestamp:
    native_milliseconds: int
    utc: datetime
    apparent_age: timedelta

    @property
    def future_at_receipt(self) -> bool:
        return self.apparent_age < timedelta(0)

    def progress_since(self, previous: IGQuoteTimestamp) -> QuoteProgress:
        """Compare successive timestamps from the same broker quote series."""
        if self.utc == previous.utc:
            return "repeated"
        return "advanced" if self.utc > previous.utc else "regressed"


@dataclass(frozen=True)
class IGNativeCurrency:
    code: NativeField[str]
    base_exchange_rate: NativeField[Decimal]
    exchange_rate: NativeField[Decimal]
    is_default: NativeField[bool]
    symbol: NativeField[str]


@dataclass(frozen=True, repr=False)
class IGNativeAccountScope:
    scope: Scope
    currency: str


@dataclass(frozen=True)
class IGCurrencyObservation:
    account_scope: IGNativeAccountScope
    received_at: datetime
    currencies: NativeField[tuple[IGNativeCurrency, ...]]


@dataclass(frozen=True)
class IGPriceLevel:
    bid: Decimal
    ask: Decimal


@dataclass(frozen=True)
class IGCurrencyLadder:
    currency: str
    bid_sizes: tuple[Decimal, ...]
    ask_sizes: tuple[Decimal, ...]


@dataclass(frozen=True)
class IGMarketV4Quote:
    timestamp: IGQuoteTimestamp
    price_ladder: tuple[IGPriceLevel, ...]
    currency_ladders: tuple[IGCurrencyLadder, ...]


@dataclass(frozen=True)
class IGNativeMarket:
    version: MarketVersion
    timing: IGReadTiming
    epic: str
    instrument_name: str
    instrument_type: str
    size_unit: NativeField[str]
    contract_size: NativeField[Decimal]
    lot_size: NativeField[Decimal]
    currencies: IGCurrencyObservation
    market_status: NativeField[str]
    delay: NativeField[Decimal]
    scaling_factor: NativeField[Decimal]
    decimal_places_factor: NativeField[Decimal]
    v2_details: IGExecutionMarket | None
    v4_quote: IGMarketV4Quote | None

    @property
    def account_scope(self) -> IGNativeAccountScope:
        return self.currencies.account_scope

    @property
    def top_prices(self) -> IGPriceLevel | None:
        if self.v4_quote is not None:
            return self.v4_quote.price_ladder[0]
        if self.v2_details is not None:
            bid = self.v2_details.native_bid.value
            offer = self.v2_details.native_offer.value
            if bid is not None and offer is not None:
                return IGPriceLevel(bid, offer)
        return None

    def compare_top_prices(
        self, other: IGNativeMarket
    ) -> Literal["matched", "differed", "unavailable"]:
        """Compare raw prices for the same EPIC, independently of account scope."""
        first, second = self.top_prices, other.top_prices
        if self.epic != other.epic or first is None or second is None:
            return "unavailable"
        return "matched" if first == second else "differed"


def _timestamp(value: object, received_at: datetime) -> IGQuoteTimestamp:
    # The supported observed wire contract is a 13-digit JSON integer in ms.
    # This explicit era excludes seconds, micros, strings and fractional numbers.
    if type(value) is not int or not 10**12 <= value < 10**13:
        raise ValueError("Unsupported IG v4 quote timestamp")
    updated_at = _EPOCH + timedelta(milliseconds=value)
    return IGQuoteTimestamp(value, updated_at, received_at - updated_at)


def _ladder_rows(value: Any) -> list[Any]:
    if not isinstance(value, list) or not 1 <= len(value) <= 100:
        raise ValueError("Invalid IG v4 ladder length")
    return value


def parse_native_market(
    epic: str,
    version: MarketVersion,
    timing: IGReadTiming,
    account_scope: IGNativeAccountScope,
    payload: dict[str, Any],
    decimal: Callable[[Any], Decimal],
) -> IGNativeMarket:
    """Parse market observations after the client verifies market identity."""
    instrument = payload["instrument"]
    snapshot = payload["snapshot"]

    def number(value: Any) -> Decimal:
        return _bounded_native_decimal(decimal(value))

    def positive(value: Any) -> Decimal:
        parsed = number(value)
        if not parsed:
            raise ValueError("Expected a positive value")
        return parsed

    def sized_currency(item: dict[str, Any]) -> IGNativeCurrency:
        def symbol(value: Any) -> str:
            if not isinstance(value, str) or not 1 <= len(value) <= 8:
                raise ValueError("Invalid currency symbol")
            if not value.isprintable():
                raise ValueError("Invalid currency symbol")
            return value

        return IGNativeCurrency(
            _field(item, "code", _currency),
            _field(item, "baseExchangeRate", positive),
            _field(item, "exchangeRate", number),
            _field(item, "isDefault", _boolean),
            _field(item, "symbol", symbol),
        )

    currencies = _rows(instrument, "currencies", sized_currency)
    if currencies.value:
        codes = [item.code.value for item in currencies.value if item.code.value]
        defaults = sum(item.is_default.value is True for item in currencies.value)
        if len(set(codes)) != len(codes) or defaults > 1:
            currencies = NativeField("ambiguous", currencies.value)

    quote = None
    if version == 4:
        timestamp = _timestamp(snapshot.get("updateTimestampUTC"), timing.received_at)
        prices: list[IGPriceLevel] = []
        for item in _ladder_rows(snapshot.get("priceLadder")):
            if not isinstance(item, dict):
                raise ValueError("Invalid IG v4 price level")
            bid, ask = positive(item.get("bid")), positive(item.get("ask"))
            if bid > ask or (prices and (bid > prices[-1].bid or ask < prices[-1].ask)):
                raise ValueError("Inconsistent IG v4 price ladder")
            prices.append(IGPriceLevel(bid, ask))

        ladders = []
        seen = set()
        for item in _ladder_rows(snapshot.get("currencyLadders")):
            if not isinstance(item, dict):
                raise ValueError("Invalid IG v4 currency ladder")
            currency = _currency(item.get("currency"))
            bids = tuple(map(number, _ladder_rows(item.get("bidSizes"))))
            asks = tuple(map(number, _ladder_rows(item.get("askSizes"))))
            if currency in seen or len(bids) != len(prices) or len(asks) != len(prices):
                raise ValueError("Inconsistent IG v4 currency ladder")
            seen.add(currency)
            ladders.append(IGCurrencyLadder(currency, bids, asks))
        quote = IGMarketV4Quote(timestamp, tuple(prices), tuple(ladders))

    return IGNativeMarket(
        version=version,
        timing=timing,
        epic=epic,
        instrument_name=instrument["name"],
        instrument_type=instrument["type"],
        size_unit=_field(instrument, "unit", _token),
        contract_size=_field(instrument, "contractSize", positive),
        lot_size=_field(instrument, "lotSize", positive),
        currencies=IGCurrencyObservation(account_scope, timing.received_at, currencies),
        market_status=_field(snapshot, "marketStatus", _token),
        delay=_field(snapshot, "delayTime", number),
        scaling_factor=_field(snapshot, "scalingFactor", number),
        decimal_places_factor=_field(snapshot, "decimalPlacesFactor", number),
        v2_details=parse_market_fields(epic, payload, decimal)
        if version == 2
        else None,
        v4_quote=quote,
    )
