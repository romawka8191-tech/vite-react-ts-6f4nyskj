from decimal import Decimal

import pytest

from app.quant.arbitrage import (
    ArbitrageQuote,
    StakeConstraint,
    TaxBand,
    TaxTerms,
    optimize_rounded_stakes,
)
from app.quant.betting_costs import (
    cost_adjusted_expected_value,
    minimum_decimal_odds_for_positive_net_ev,
)

D = Decimal

GREEK_BANDS = (
    TaxBand(up_to=D("100"), rate=D("0")),
    TaxBand(up_to=D("200"), rate=D("0.025")),
    TaxBand(up_to=D("500"), rate=D("0.05")),
    TaxBand(up_to=None, rate=D("0.075")),
)


def test_progressive_per_ticket_tax_applies_each_band() -> None:
    result = cost_adjusted_expected_value(
        probability=D("1"),
        decimal_odds=D("7"),
        stake=D("100"),
        tax=TaxTerms(winnings_tax_bands=GREEK_BANDS),
        constraint=StakeConstraint(
            minimum_stake=D("1"),
            maximum_stake=D("1000"),
            stake_increment=D("0.01"),
        ),
    )

    assert result.net_payout_on_win == D("675")
    assert result.expected_net_profit == D("575")


def test_progressive_tax_break_even_threshold_matches_expected_value() -> None:
    tax = TaxTerms(winnings_tax_bands=GREEK_BANDS)
    threshold = minimum_decimal_odds_for_positive_net_ev(
        probability=D("0.2"),
        stake=D("100"),
        tax=tax,
    )
    result = cost_adjusted_expected_value(
        probability=D("0.2"),
        decimal_odds=threshold,
        stake=D("100"),
        tax=tax,
        constraint=StakeConstraint(
            minimum_stake=D("1"),
            maximum_stake=D("100"),
            stake_increment=D("0.01"),
        ),
    )

    assert result.expected_net_profit == pytest.approx(D("0"), abs=D("1e-24"))


def test_progressive_tax_allocation_uses_exact_bracket_deductions() -> None:
    bands = (
        TaxBand(up_to=D("10"), rate=D("0")),
        TaxBand(up_to=None, rate=D("0.50")),
    )
    constraint = StakeConstraint(
        minimum_stake=D("0"),
        maximum_stake=None,
        stake_increment=D("0.01"),
    )
    quotes = [
        ArbitrageQuote(
            selection_code="YES",
            decimal_odds=D("2.20"),
            tax=TaxTerms(winnings_tax_bands=bands),
            constraint=constraint,
        ),
        ArbitrageQuote(
            selection_code="NO",
            decimal_odds=D("2.20"),
            tax=TaxTerms(winnings_tax_bands=bands),
            constraint=constraint,
        ),
    ]

    allocation = optimize_rounded_stakes(quotes, budget=D("100"))

    assert allocation.total_cash_outlay <= D("100")
    assert all(leg.win_deductions > D("0") for leg in allocation.legs)
    assert allocation.minimum_net_payout == min(leg.net_payout for leg in allocation.legs)
