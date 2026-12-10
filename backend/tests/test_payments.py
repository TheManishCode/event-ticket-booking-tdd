"""The payment seam: no provider, no pretend charge, and the shape a provider plugs into."""

from decimal import Decimal

import pytest

from app.services import payments


@pytest.fixture(autouse=True)
def no_gateway():
    payments.set_gateway(None)
    yield
    payments.set_gateway(None)


def _intent(amount: str = "1250.00") -> payments.PaymentIntent:
    return payments.PaymentIntent(
        idempotency_key="checkout-1",
        amount=Decimal(amount),
        currency=payments.CURRENCY,
        description="Two tickets for Standup Night",
    )


def test_with_no_provider_nothing_is_charged_and_it_says_so(caplog) -> None:
    caplog.set_level("INFO", logger="app.payments")

    result = payments.charge(_intent())

    assert result.status == payments.STATUS_SKIPPED
    assert result.succeeded is False
    assert "payment_skipped" in caplog.text
    assert "amount=1250.00" in caplog.text


def test_a_configured_gateway_is_charged_exactly_what_was_asked_for() -> None:
    gateway = payments.RecordingGateway()
    payments.set_gateway(gateway)

    result = payments.charge(_intent())

    assert result.succeeded is True
    assert result.reference
    assert len(gateway.charges) == 1
    charge = gateway.charges[0]
    assert charge.amount == Decimal("1250.00")
    assert charge.currency == "INR"
    assert charge.idempotency_key == "checkout-1"


def test_a_declined_card_is_not_a_success() -> None:
    payments.set_gateway(payments.RecordingGateway(outcome=payments.STATUS_DECLINED))

    result = payments.charge(_intent())

    assert result.succeeded is False
    assert result.status == payments.STATUS_DECLINED
    assert result.reason


def test_a_refund_with_no_provider_says_it_did_nothing(caplog) -> None:
    caplog.set_level("INFO", logger="app.payments")

    result = payments.refund("ref_123", Decimal("500.00"))

    assert result.reference is None
    assert result.amount == Decimal("500.00")
    assert "refund_skipped" in caplog.text


def test_a_refund_reaches_the_gateway_with_the_reference_it_was_given() -> None:
    gateway = payments.RecordingGateway()
    payments.set_gateway(gateway)

    result = payments.refund("ref_123", Decimal("500.00"))

    assert gateway.refunds == [("ref_123", Decimal("500.00"))]
    assert result.reference


def test_the_default_is_no_gateway() -> None:
    payments.set_gateway(None)

    assert payments.get_gateway() is None
