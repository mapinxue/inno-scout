from inno_scout.collectors.base import BaseCollector
from inno_scout.collectors.health import HttpHealthCollector
from inno_scout.collectors.security import SecurityPostureCollector

DEFAULT_COLLECTORS: list[BaseCollector] = [
    HttpHealthCollector(),
    SecurityPostureCollector(),
]

__all__ = [
    "BaseCollector",
    "DEFAULT_COLLECTORS",
    "HttpHealthCollector",
    "SecurityPostureCollector",
]
