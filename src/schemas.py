from datetime import date
from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, model_validator

Strategy: TypeAlias = Literal["buyout", "growth", "venture", "credit", "other"]
VehicleType: TypeAlias = Literal["direct", "fund_of_funds", "secondaries", "co_investment"]
Region: TypeAlias = Literal[
    "north_america", "europe", "asia", "latin_america", "global", "other"
]
Confidence: TypeAlias = Literal["high", "medium", "low"]
MatchType: TypeAlias = Literal["same", "parallel_vehicle"]


class PositionRow(BaseModel):
    fund_name: str = Field(
        min_length=1,
        description="Fund name exactly as printed, without the leading asterisk or trailing "
        "footnote markers.",
    )
    vintage: int = Field(ge=1980, description="Vintage year of the fund.")
    commitment_musd: float = Field(
        ge=0, description="Oregon's capital commitment to the fund, in millions of USD."
    )
    contributed_musd: float = Field(
        ge=0,
        description="Total capital contributed by Oregon to date, in millions of USD.",
    )
    distributed_musd: float = Field(
        ge=0,
        description="Total capital distributed to Oregon to date, in millions of USD.",
    )
    nav_musd: float = Field(
        description="Fair market value of Oregon's remaining interest, in millions of USD. Can be "
        "negative: amounts in parentheses like ($3.5) mean -3.5."
    )
    tvpi_reported: float | None = Field(
        None,
        description="Total value multiple as printed (1.78x -> 1.78). Null if NM, n.m. or blank.",
    )
    irr_reported_pct: float | None = Field(
        None,
        description="IRR in percent as printed (29.0% -> 29.0). Can be negative. Null if NM, n.m. "
        "or blank.",
    )
    sold_secondary: bool = Field(
        False,
        description="True if the row starts with an asterisk (fund sold in the secondary market).",
    )


class Position(PositionRow):
    """One LP's position in one fund, as of one report. Same record for every source."""

    lp: Literal["OPERF", "WSIB"] = "OPERF"
    vintage: int | None = Field(None, ge=1980, description="Null for WSIB, which prints none.")
    initial_investment_date: date | None = Field(None, description="WSIB only; not a vintage.")
    section: str | None = Field(None, description="Strategy heading of the report (WSIB).")
    unfunded_musd: float | None = None
    note: str | None = Field(None, description="What the numeric fields cannot express.")
    as_of: date = Field(description="Report date from the 'As of' header.")
    source_file: str = Field(min_length=1, description="Source PDF file name.")
    source_page: int = Field(
        ge=1, description="Page number in the source PDF, starting at 1."
    )

    @model_validator(mode="after")
    def vintage_not_after_report(self):
        if self.vintage is None:
            if self.lp == "OPERF":
                raise ValueError("an OPERF position needs a vintage")
            return self
        if self.vintage > self.as_of.year + 1:
            raise ValueError(
                f"vintage {self.vintage} is too far after the report date {self.as_of}"
            )
        return self


class PrintedTotal(BaseModel):
    """A total printed in a report, to check the sum of the extracted rows."""

    section: str | None = Field(None, description="Null for the whole portfolio.")
    commitment_musd: float
    contributed_musd: float
    distributed_musd: float
    nav_musd: float
    unfunded_musd: float | None = None


class ExtractedPage(BaseModel):
    """All fund rows extracted from one report page."""

    positions: list[PositionRow] = Field(
        default_factory=list,
        description="Fund rows in the order they appear on the page.",
    )


def _require_every_field(schema: dict) -> None:
    schema["required"] = list(schema["properties"])


class Mandate(BaseModel):
    """A buyer's search criteria, parsed from a natural-language request."""

    # For the API only: an optional field is expensive in a structured output, and 17 of them
    # are refused ("Schema is too complex"). The defaults below still load older runs.
    model_config = ConfigDict(json_schema_extra=_require_every_field)

    vintage_min: int | None = Field(
        None, description="Earliest vintage year to consider."
    )
    vintage_max: int | None = Field(
        None, description="Latest vintage year to consider."
    )
    age_min_years: int | None = Field(
        None, ge=0, description="Minimum fund age in years (report year minus vintage)."
    )
    age_max_years: int | None = Field(
        None, ge=0, description="Maximum fund age in years (report year minus vintage)."
    )
    nav_min_musd: float | None = Field(
        None, ge=0, description="Minimum NAV of the position, in millions of USD."
    )
    nav_max_musd: float | None = Field(
        None, ge=0, description="Maximum NAV of the position, in millions of USD."
    )
    tvpi_min: float | None = Field(
        None, ge=0, description="Minimum TVPI (multiple of the capital paid in), e.g. 1.5."
    )
    tvpi_max: float | None = Field(
        None, ge=0, description="Maximum TVPI (multiple of the capital paid in), e.g. 2.0."
    )
    strategies: list[Strategy] = Field(
        default_factory=list,
        description="Fund strategies to consider. Empty means no filter.",
    )
    vehicle_types: list[VehicleType] = Field(
        default_factory=list, description="Fund vehicle types to consider. Empty means no filter."
    )
    regions: list[Region] = Field(
        default_factory=list,
        description="Fund regions to consider. Empty means no filter.",
    )
    exclude_strategies: list[Strategy] = Field(
        default_factory=list, description="Fund strategies the buyer rules out."
    )
    exclude_vehicle_types: list[VehicleType] = Field(
        default_factory=list, description="Fund vehicle types the buyer rules out."
    )
    exclude_regions: list[Region] = Field(
        default_factory=list, description="Fund regions the buyer rules out."
    )
    include_managers: list[str] = Field(
        default_factory=list,
        description="Managers to consider, in the buyer's words. Empty means no filter.",
    )
    exclude_managers: list[str] = Field(
        default_factory=list, description="Managers the buyer rules out, in the buyer's words."
    )
    include_funds: list[str] = Field(
        default_factory=list,
        description="Particular funds to consider, in the buyer's words. Added to the funds of "
        "include_managers. Empty means no filter.",
    )
    unsupported_criteria: list[str] = Field(
        default_factory=list,
        description="Criteria from the request that cannot be applied with the available data.",
    )

    @model_validator(mode="after")
    def check_ranges(self):
        if (
            self.vintage_min is not None
            and self.vintage_max is not None
            and self.vintage_min > self.vintage_max
        ):
            raise ValueError("vintage_min is greater than vintage_max")
        if (
            self.age_min_years is not None
            and self.age_max_years is not None
            and self.age_min_years > self.age_max_years
        ):
            raise ValueError("age_min_years is greater than age_max_years")
        if (
            self.nav_min_musd is not None
            and self.nav_max_musd is not None
            and self.nav_min_musd > self.nav_max_musd
        ):
            raise ValueError("nav_min_musd is greater than nav_max_musd")
        if (
            self.tvpi_min is not None
            and self.tvpi_max is not None
            and self.tvpi_min > self.tvpi_max
        ):
            raise ValueError("tvpi_min is greater than tvpi_max")
        return self

    @model_validator(mode="after")
    def check_exclusions(self):
        for field in ("strategies", "vehicle_types", "regions"):
            both = set(getattr(self, field)) & set(getattr(self, f"exclude_{field}"))
            if both:
                raise ValueError(f"{field} both included and excluded: {sorted(both)}")
        return self


class ReportPage(BaseModel):
    """One page of a source PDF, with its extracted text."""

    source_file: str = Field(
        min_length=1, description="Source PDF file name (no directory)."
    )
    page_number: int = Field(
        ge=1, description="Page number in the source PDF, starting at 1."
    )
    as_of: date | None = Field(
        None, description="Report date from the 'As of' header. Null if not found."
    )
    text: str = Field(
        description="Extracted page text. Empty string if the page has no text."
    )

class FundProfile(BaseModel):
    """Classification of one fund, read from its name by Claude."""

    fund_key: str = Field(min_length=1, description="Normalized fund key, copied from the input.")
    manager: str = Field(min_length=1, description="Management firm, e.g. 'Advent International'.")
    series: str = Field(
        min_length=1,
        description="Fund family of the same manager, without the fund number or legal suffixes, "
        "e.g. 'Advent International GPE' for 'Advent International GPE X'.",
    )
    series_number: int | None = Field(
        None,
        description="Position in the series from a Roman or Arabic numeral (X -> 10). "
        "Null if the fund is named by a year (e.g. 'USV 2019') or has no number.",
    )
    strategy: Strategy = Field(description="What the fund ultimately invests in.")
    vehicle_type: VehicleType = Field(
        description="How the fund invests: directly in companies, in other funds, "
        "in existing fund interests (secondaries), or alongside a main fund (co-investment)."
    )
    region: Region = Field(description="Main investment region of the fund.")
    is_evergreen: bool = Field(
        description="True only for open-ended vehicles with no fixed term that raise new capital "
        "into the same vehicle instead of launching successor funds. Most funds: false."
    )
    confidence: Confidence = Field(
        description="How sure the classification is. Use 'low' when the name gives little "
        "information."
    )


class ClassifiedFunds(BaseModel):
    """All funds classified in one batch."""

    funds: list[FundProfile] = Field(default_factory=list)


class FundMatch(BaseModel):
    """The OPERF fund another LP's fund corresponds to, chosen by Claude among candidates."""

    fund_name: str = Field(min_length=1, description="Fund name, copied from the input.")
    fund_key: str | None = Field(
        None, description="fund_key of the matching candidate, copied exactly. Null if none.")
    match_type: MatchType | None = Field(None, description="Null when fund_key is null.")
    confidence: Confidence
    reason: str = Field(description="One short sentence.")

    @model_validator(mode="after")
    def type_goes_with_key(self):
        if (self.fund_key is None) != (self.match_type is None):
            raise ValueError("fund_key and match_type must be both set or both null")
        return self


class FundMatches(BaseModel):
    """All funds matched in one call."""

    matches: list[FundMatch] = Field(default_factory=list)


class FundScore(BaseModel):
    """Rule-based sale score of one fund at one report date."""

    fund_key: str
    fund_name: str
    vintage: int
    nav_musd: float
    age_signal: float = Field(ge=0, le=1)
    non_reup_signal: float = Field(ge=0, le=1)
    allocation_pressure: float = Field(ge=0, le=1)
    score: float = Field(ge=0, le=1)
    reasons: list[str] = Field(default_factory=list, description="Built by code, not by the LLM.")
