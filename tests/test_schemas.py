import pytest
from anthropic import transform_schema
from pydantic import ValidationError

from src.schemas import FundProfile, Mandate
from tests.helpers import make_position as _position

# Position


def test_position_advent_gpe_x_is_valid():
    p = _position()
    assert p.fund_name == "Advent International GPE X"
    assert p.tvpi_reported == 1.78
    assert p.irr_reported_pct == 29.0
    assert p.sold_secondary is False


def test_position_new_fund_with_null_tvpi_and_irr_is_valid():
    p = _position(
        fund_name="Advent International GPE XI SCSp",
        vintage=2025,
        commitment_musd=250.0,
        contributed_musd=0.0,
        distributed_musd=0.0,
        nav_musd=0.0,
        tvpi_reported=None,
        irr_reported_pct=None,
    )
    assert p.tvpi_reported is None
    assert p.irr_reported_pct is None


def test_position_contributed_above_commitment_is_valid():
    p = _position(
        fund_name="The Baring Asia Private Equity Fund VI, L.P.",
        vintage=2015,
        commitment_musd=130.0,
        contributed_musd=147.1,
        distributed_musd=246.1,
        nav_musd=0.0,
        tvpi_reported=1.67,
        irr_reported_pct=15.6,
        sold_secondary=True,
    )
    assert p.contributed_musd > p.commitment_musd
    assert p.sold_secondary is True


def test_position_negative_nav_is_valid():
    # Q2 2026 p.1: "2001 BDCM Opportunity Fund $50.0 $115.2 $167.8 ($3.5) 1.43x 19.8%"
    p = _position(
        fund_name="BDCM Opportunity Fund",
        vintage=2001,
        commitment_musd=50.0,
        contributed_musd=115.2,
        distributed_musd=167.8,
        nav_musd=-3.5,
        tvpi_reported=1.43,
        irr_reported_pct=19.8,
        sold_secondary=False,
    )
    assert p.nav_musd == -3.5
    assert p.sold_secondary is False


def test_position_negative_commitment_raises():
    with pytest.raises(ValidationError):
        _position(commitment_musd=-1.0)


def test_position_vintage_after_report_date_raises():
    with pytest.raises(ValidationError):
        _position(vintage=2030)


# Mandate


def test_mandate_empty_is_valid():
    m = Mandate()
    assert m.strategies == []
    assert m.regions == []
    assert m.unsupported_criteria == []


def test_mandate_vintage_min_above_max_raises():
    with pytest.raises(ValidationError):
        Mandate(vintage_min=2020, vintage_max=2015)


def test_mandate_unknown_strategy_raises():
    with pytest.raises(ValidationError):
        Mandate(strategies=["real_estate"])


def test_mandate_nav_min_above_zero_max_raises():
    with pytest.raises(ValidationError):
        Mandate(nav_min_musd=5, nav_max_musd=0)


def test_position_vintage_one_year_after_report_is_valid():
    p = _position(vintage=2027)
    assert p.vintage == 2027

def test_fund_profile_unknown_vehicle_type_raises():
    with pytest.raises(ValidationError):
        FundProfile(
            fund_key="coller international partners vi",
            manager="Coller Capital",
            series="Coller International Partners",
            series_number=6,
            strategy="buyout",
            vehicle_type="hedge_fund",
            region="global",
            is_evergreen=False,
            confidence="high",
        )


def test_fund_profile_without_series_number_is_valid():
    profile = FundProfile(
        fund_key="usv 2019",
        manager="Union Square Ventures",
        series="Union Square Ventures",
        strategy="venture",
        vehicle_type="direct",
        region="north_america",
        is_evergreen=False,
        confidence="high",
    )
    assert profile.series_number is None


def test_mandate_age_min_above_max_raises():
    with pytest.raises(ValidationError):
        Mandate(age_min_years=10, age_max_years=5)


def test_mandate_negative_age_raises():
    with pytest.raises(ValidationError):
        Mandate(age_min_years=-1)


@pytest.mark.parametrize(("field", "value"), [
    ("strategies", "venture"), ("vehicle_types", "direct"), ("regions", "asia"),
])
def test_mandate_value_both_included_and_excluded_raises(field, value):
    with pytest.raises(ValidationError, match=f"{field} both included and excluded"):
        Mandate(**{field: [value], f"exclude_{field}": [value]})


def test_mandate_different_values_included_and_excluded_is_valid():
    m = Mandate(strategies=["buyout"], exclude_strategies=["credit"])
    assert (m.strategies, m.exclude_strategies) == (["buyout"], ["credit"])


def test_only_operf_positions_need_a_vintage():
    with pytest.raises(ValidationError, match="needs a vintage"):
        _position(vintage=None)
    assert _position(lp="WSIB", vintage=None).vintage is None


def test_mandate_schema_sent_to_the_api_has_no_optional_field():
    # An optional field doubles part of the compiled schema: the API refused 17 of them.
    schema = transform_schema(Mandate)
    assert schema["required"] == list(Mandate.model_fields)
    assert str(schema).count("anyOf") <= 16  # documented limit
    assert Mandate() == Mandate.model_validate({})  # older runs lack the newer fields
