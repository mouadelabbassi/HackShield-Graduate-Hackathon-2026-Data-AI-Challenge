from dataclasses import dataclass

from ..models import Issue


@dataclass(frozen=True)
class Observation:
    locator: str
    method: str
    attributes: dict[str, object]
    confidence: float


@dataclass(frozen=True)
class SpecialistOutput:
    observations: tuple[Observation, ...] = ()
    issues: tuple[Issue, ...] = ()
