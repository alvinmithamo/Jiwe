from collections.abc import Sequence

from django.db import transaction

from .models import LedgerAccount, LedgerEntry, LedgerTransaction


def post_ledger_transaction(
    *,
    idempotency_key: str,
    description: str,
    expected_total_units: int,
    postings: Sequence[tuple[LedgerAccount, int, str]],
    order=None,
    payment_attempt=None,
    payout=None,
) -> LedgerTransaction:
    if not postings:
        raise ValueError("A ledger transaction needs at least one entry.")
    if any(amount == 0 for _, amount, _ in postings):
        raise ValueError("Ledger entry amounts cannot be zero.")
    if sum(amount for _, amount, _ in postings) != expected_total_units:
        raise ValueError("Ledger postings must equal the transaction total.")
    if len({account.currency for account, _, _ in postings}) != 1:
        raise ValueError("All ledger accounts in a transaction must use one currency.")

    with transaction.atomic():
        ledger_transaction, created = LedgerTransaction.objects.get_or_create(
            idempotency_key=idempotency_key,
            defaults={
                "description": description,
                "total_amount_units": expected_total_units,
            },
        )
        if created:
            LedgerEntry.objects.bulk_create(
                [
                    LedgerEntry(
                        transaction=ledger_transaction,
                        account=account,
                        amount_units=amount,
                        memo=memo,
                        order=order,
                        payment_attempt=payment_attempt,
                        payout=payout,
                    )
                    for account, amount, memo in postings
                ]
            )
        else:
            existing_postings = sorted(
                ledger_transaction.entries.values_list(
                    "account_id",
                    "amount_units",
                    "memo",
                )
            )
            requested_postings = sorted(
                (account.pk, amount, memo)
                for account, amount, memo in postings
            )
            if (
                ledger_transaction.description != description
                or ledger_transaction.total_amount_units != expected_total_units
                or existing_postings != requested_postings
            ):
                raise ValueError(
                    "Ledger idempotency key was reused for different postings."
                )

    return ledger_transaction
