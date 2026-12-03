"""Apply manual corrections to fund profiles."""

from src.schemas import FundProfile


def _convert(field: str, value: str) -> object:
    """CSV text to the FundProfile field type."""
    value = value.strip()
    if field == "is_evergreen":
        return value.lower() == "true"
    if field == "series_number":
        return int(value) if value else None
    return value


def apply_corrections(
    profiles: list[FundProfile], corrections: list[dict]
) -> list[FundProfile]:
    """Return new profiles with corrections (fund_key, field, value) applied."""
    by_key = {p.fund_key: p for p in profiles}
    changes: dict[str, dict] = {}
    for row in corrections:
        key, field = row["fund_key"].strip(), row["field"].strip()
        if key not in by_key:
            raise ValueError(f"unknown fund_key in corrections: {key!r}")
        if field not in FundProfile.model_fields or field == "fund_key":
            raise ValueError(f"unknown or non-correctable field in corrections: {field!r}")
        fund_changes = changes.setdefault(key, {})
        if field in fund_changes:
            raise ValueError(f"duplicate correction: {key!r} {field!r}")
        fund_changes[field] = _convert(field, row["value"])

    return [
        FundProfile(**{**p.model_dump(), **changes[p.fund_key]}) if p.fund_key in changes else p
        for p in profiles
    ]


def corrected_fields(original: FundProfile, corrected: FundProfile) -> list[str]:
    """Names of the fields whose value differs, sorted."""
    before, after = original.model_dump(), corrected.model_dump()
    return sorted(f for f in before if before[f] != after[f])
