from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    Field,
    SecretStr,
    StringConstraints,
    computed_field,
    field_validator,
    model_validator,
)
from typing_extensions import TypedDict

CURRENCIES = {
    "gb": "GBP",
    "be": "EUR",
    "ch": "CHF",
    "us": "USD",
    "ca": "CAD",
    "in": "INR",
    "de": "EUR",
    "fr": "EUR",
    "au": "AUD",
    "at": "EUR",
    "nl": "EUR",
    "br": "BRL",
    "it": "EUR",
    "nz": "NZD",
    "pl": "PLN",
    "sg": "SGD",
    "za": "ZAR",
    "mx": "MXN",
    "es": "EUR",
}
Confidence = Literal["High", "Medium", "Low"]
JobTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class LiveCredentials(BaseModel):
    """Short-lived provider credentials held outside the graph's checkpoint state."""

    google_api_key: SecretStr = Field(min_length=1, max_length=512)
    adzuna_app_id: SecretStr = Field(min_length=1, max_length=128)
    adzuna_app_key: SecretStr = Field(min_length=1, max_length=512)


class Clarity(BaseModel):
    role: str = ""
    location: str = ""
    country: str = ""
    questions: list[str] = Field(default_factory=list, max_length=3)


class Search(BaseModel):
    country: str
    query: str = Field(min_length=1, max_length=120)
    location: str = Field(min_length=1, max_length=150)
    page: int = Field(default=1, ge=1, le=10)
    results_per_page: int = Field(default=50, ge=1, le=50)
    max_days_old: int = Field(default=30, ge=1, le=90)
    schedule: Literal["full_time", "part_time"] | None = None
    contract: Literal["permanent", "contract"] | None = None

    @field_validator("country")
    @classmethod
    def supported(cls, v):
        if v not in CURRENCIES:
            raise ValueError("Unsupported country")
        return v


class Plan(BaseModel):
    reporting_currency: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    title: JobTitle
    variants: list[JobTitle] = Field(max_length=8)
    location: str = Field(min_length=1, max_length=150)
    country: str
    days: int = Field(ge=1, le=90)
    target: int = Field(ge=1, le=300)
    mandatory: list[str]
    rationale: str
    assumptions: list[str]
    seniority: str = ""
    arrangement: str = ""
    schedule: Literal["full_time", "part_time"] | None = None
    contract: Literal["permanent", "contract"] | None = None
    _country = field_validator("country")(Search.supported.__func__)


class Posting(BaseModel):
    id: str
    source: str
    inferred_id: bool = False
    title: str
    employer: str | None = None
    location: str | None = None
    description: str = ""
    url: str | None = None
    published: datetime | None = None
    retrieved: datetime
    low: float | None = None
    high: float | None = None
    currency: str | None = None
    period: str | None = None
    predicted: bool | None = None
    employment: str | None = None


class Finding(BaseModel):
    id: str
    relevant: bool
    required: list[str]
    preferred: list[str]
    seniority: str | None = None
    compensation_quote: str | None = None


class Batch(BaseModel):
    findings: list[Finding]


class Editorial(BaseModel):
    lead_skill: str | None = None
    suggested_title: str


class Insight(BaseModel):
    category: str
    finding: str
    confidence: Confidence
    support: int
    denominator: int
    ids: list[str]
    caveat: str

    @computed_field
    @property
    def percentage(self) -> float | None:
        return round(100 * self.support / self.denominator, 1) if self.denominator else None


class DemandStats(TypedDict):
    raw: int
    unique: int
    duplicates: int
    excluded: int
    unprocessed: int
    relevant: int
    analyzed: int
    employers: int
    top_employers: dict[str, int]
    recency: dict[str, int]
    missing_date: int
    missing_employer: int


class CompensationStats(TypedDict):
    currency: str
    period: Literal["annual"]
    disclosed: int
    disclosed_ids: list[str]
    disclosure_pct: float | None
    usable: int
    median: float | None
    p25: float | None
    p75: float | None
    band: list[float] | None


class Recommendation(TypedDict):
    title: str
    salary_band: list[float] | None
    skills: list[str]
    rationale: str


class MarketBrief(BaseModel):
    run_id: str
    generated: datetime
    request: str
    summary: str
    demand: DemandStats
    compensation: CompensationStats
    skills: list[Insight]
    insights: list[Insight]
    recommendations: Recommendation
    outlook_confidence: Confidence = "Low"
    outlook: Literal["Favourable", "Competitive", "Hard to fill"]
    reason: str
    evidence: dict[str, dict]
    notes: dict
    limitations: list[str]

    @model_validator(mode="after")
    def validate_refs(self):
        if self.demand["relevant"] != len(self.evidence) or self.demand["analyzed"] != len(
            self.evidence
        ):
            raise ValueError("Demand counts disagree with evidence")
        disclosed = self.compensation["disclosed_ids"]
        if (
            len(set(disclosed)) != self.compensation["disclosed"]
            or set(disclosed) - self.evidence.keys()
        ):
            raise ValueError("Disclosure count disagrees with evidence")
        if self.recommendations["salary_band"] != self.compensation["band"]:
            raise ValueError("Recommended band disagrees with compensation evidence")
        for i in self.skills + self.insights:
            if (
                len(set(i.ids)) != i.support
                or len(i.ids) != i.support
                or i.support > i.denominator
                or set(i.ids) - self.evidence.keys()
            ):
                raise ValueError("Inconsistent evidence references")
        return self
