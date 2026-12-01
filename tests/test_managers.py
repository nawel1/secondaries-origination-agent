from src.managers import fund_key


def test_fund_key_unicode_dash_matches_ascii_dash():
    assert fund_key("HarbourVest Partners VI ‐ Partnership Fund") == fund_key(
        "HarbourVest Partners VI - Partnership Fund"
    )


def test_fund_key_ignores_case():
    assert fund_key("Encap Energy Capital Fund X") == fund_key(
        "EnCap Energy Capital Fund X"
    )
