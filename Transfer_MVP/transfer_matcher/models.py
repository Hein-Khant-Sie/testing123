"""Stable contracts shared by data adapters, rules, scores and future AI adapters."""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


class ConfigError(ValueError):
    pass


class InputError(ValueError):
    def __init__(self, code, field="", **params):
        self.code, self.field, self.params = code, field, params
        super().__init__("%s: %s" % (field, code))


@dataclass(frozen=True)
class Source:
    sheet: str
    row: int
    column: str


@dataclass(frozen=True)
class Fact:
    value: Any = None
    state: str = "missing"
    sources: Tuple[Source, ...] = ()
    raw: Any = None


@dataclass(frozen=True)
class DataIssue:
    code: str
    record_id: str
    field: str
    detail: str


@dataclass
class Program:
    program_id: str
    school_id: str
    school_name: str
    major_name: str
    facts: Dict[str, Fact]
    extra: Dict[str, Any] = field(default_factory=dict)

    def fact(self, name):
        return self.facts.get(name, Fact())

    def known(self, name):
        fact = self.fact(name)
        return fact.value if fact.state == "known" else None


@dataclass(frozen=True)
class SchoolLocation:
    name: Optional[str]
    zip_code: Fact


@dataclass
class Dataset:
    programs: List[Program]
    issues: List[DataIssue]
    synthetic: bool
    source_path: str
    source_sha256: str
    school_locations: Dict[str, SchoolLocation] = field(default_factory=dict)

    def catalog(self):
        return {"majors": sorted({p.major_name for p in self.programs}),
                "cities": sorted({p.known("city") for p in self.programs if p.known("city")}),
                "modes": ["in_person", "online", "hybrid"]}


@dataclass
class Check:
    rule_id: str
    status: str
    message: str
    params: Dict[str, Any] = field(default_factory=dict)
    sources: Tuple[Source, ...] = ()


@dataclass
class Score:
    criterion_id: str
    value: Optional[float]
    message: str
    params: Dict[str, Any] = field(default_factory=dict)
    sources: Tuple[Source, ...] = ()


@dataclass
class CostEstimate:
    total: Optional[float]
    components: Dict[str, Optional[float]]
    missing_fields: List[str]
    sources: Tuple[Source, ...]


@dataclass
class Context:
    program: Program
    profile: Dict[str, Any]
    cost: CostEstimate


@dataclass
class Candidate:
    program_id: str
    school_id: str
    school_name: str
    major_name: str
    group: str
    known_fit: Optional[float]
    coverage: float
    lower_bound: Optional[float]
    upper_bound: Optional[float]
    checks: List[Check]
    scores: List[Score]
    cost: CostEstimate
    facts: Dict[str, Fact]


@dataclass
class MatchResult:
    schema_version: str
    synthetic: bool
    source_path: str
    source_sha256: str
    profile: Dict[str, Any]
    normalized_weights: Dict[str, float]
    counts: Dict[str, int]
    candidates: List[Candidate]
    data_issues: List[DataIssue]
