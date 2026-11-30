"""Банки Казахстана. На момент разработки (ноябрь 2026) мы не нашли у них публичного
официального API для выгрузки ЛИЧНЫХ операций клиента сторонним приложением. Поэтому адаптеры
честно сообщают «нет официального доступа» и предлагают импорт выписки.

Когда банк откроет официальный доступ (например, через открытые API по согласию клиента),
адаптер наследуется от BankingAdapter, реализует методы по документации банка, а availability
меняется на "available". Остальной FINTRACK менять не нужно.
"""
from integrations.banking.base_adapter import UnavailableAdapter
from integrations.banking.models import ProviderInfo
from integrations.banking.registry import register

NOTE = ("Официального доступа к личным операциям для сторонних приложений у банка нет "
        "(по состоянию на ноябрь 2026). Загрузите выписку CSV или Excel: Настройки → Импорт выписки.")


class KaspiAdapter(UnavailableAdapter):
    info = ProviderInfo(code="kaspi", name="Kaspi Bank", country="KZ", availability="no_official_access", note=NOTE)


class HalykAdapter(UnavailableAdapter):
    info = ProviderInfo(code="halyk", name="Halyk Bank", country="KZ", availability="no_official_access", note=NOTE)


class FreedomAdapter(UnavailableAdapter):
    info = ProviderInfo(code="freedom", name="Freedom Bank", country="KZ", availability="no_official_access", note=NOTE)


for _a in (KaspiAdapter(), HalykAdapter(), FreedomAdapter()):
    register(_a)
