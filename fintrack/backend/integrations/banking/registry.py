"""Реестр провайдеров. Новый банк = новый класс в providers/ + register()."""
from integrations.banking.base_adapter import BankingAdapter
from integrations.banking.models import ProviderInfo

_REGISTRY: dict[str, BankingAdapter] = {}


def register(adapter: BankingAdapter) -> BankingAdapter:
    code = adapter.info.code
    if code in _REGISTRY and type(_REGISTRY[code]) is not type(adapter):
        raise ValueError(f"provider {code} already registered")
    _REGISTRY[code] = adapter
    return adapter


def unregister(code: str) -> None:
    _REGISTRY.pop(code, None)


def get(code: str) -> BankingAdapter:
    try:
        return _REGISTRY[code]
    except KeyError:
        raise KeyError(f"unknown banking provider: {code}") from None


def providers() -> list[ProviderInfo]:
    return sorted((a.info for a in _REGISTRY.values()), key=lambda i: (i.availability != "available", i.name))
