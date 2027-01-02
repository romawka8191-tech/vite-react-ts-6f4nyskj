from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.models import Bookmaker, TaxProfile
from app.db.session import Base
from app.schemas.arbitrage import CreateTaxProfileRequest
from app.services.arbitrage_settings import create_tax_profile

AS_OF = datetime(2026, 8, 24, 18, 0, tzinfo=UTC)


def _request(bookmaker_id: int) -> CreateTaxProfileRequest:
    return CreateTaxProfileRequest(
        bookmaker_id=bookmaker_id,
        name="Greek licensed sports-betting winnings tax",
        jurisdiction="Greece",
        currency="EUR",
        tax_basis="per_bet_progressive",
        winnings_tax_bands=[
            {"up_to": "100", "rate": "0"},
            {"up_to": "200", "rate": "0.025"},
            {"up_to": "500", "rate": "0.05"},
            {"up_to": None, "rate": "0.075"},
        ],
        effective_from=datetime(2022, 9, 1, tzinfo=UTC),
        verified_at=AS_OF,
        source_url="https://www.aade.gr/example",
        source_label="AADE codified law",
    )


def test_tax_profile_service_round_trips_progressive_bands() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        bookmaker = Bookmaker(slug="book", name="Book", is_demo=False)
        session.add(bookmaker)
        session.flush()

        view = create_tax_profile(session, _request(bookmaker.id))
        stored = session.scalar(select(TaxProfile))

        assert stored is not None
        assert stored.winnings_tax_bands[1] == {"up_to": "200", "rate": "0.025"}
        assert view.winnings_tax_bands[3].up_to is None
        assert view.winnings_tax_bands[3].rate == Decimal("0.075")


def test_tax_profile_rejects_conflicting_or_unordered_schedules() -> None:
    with pytest.raises(ValidationError, match="mutually exclusive"):
        _request(1).model_copy(
            update={"winnings_tax_rate": Decimal("0.1")},
        ).model_validate(_request(1).model_dump() | {"winnings_tax_rate": "0.1"})

    payload = _request(1).model_dump()
    payload["winnings_tax_bands"] = [
        {"up_to": Decimal("200"), "rate": Decimal("0.025")},
        {"up_to": Decimal("100"), "rate": Decimal("0")},
    ]
    with pytest.raises(ValidationError, match="strictly increasing"):
        CreateTaxProfileRequest.model_validate(payload)

    payload["winnings_tax_bands"] = [
        {"up_to": Decimal("100"), "rate": Decimal("0")},
    ]
    with pytest.raises(ValidationError, match="must be unbounded"):
        CreateTaxProfileRequest.model_validate(payload)
