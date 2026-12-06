import runpy
from pathlib import Path

from aegentra import Inspection, Knowledge, OperationKey
from aegentra.sandbox import RefundLedger

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "refund_scopes.py"
demonstrate = runpy.run_path(str(EXAMPLE))["demonstrate"]


async def test_scope_choices_block_alternate_routes_but_not_independent_effects(
    tmp_path: Path,
) -> None:
    assert await demonstrate(tmp_path) == {
        "initial": 1,
        "alternate_route": 1,
        "independent_partial_serialized": 1,
        "distinct_order": 2,
        "different_tenant": 3,
        "different_account": 4,
        "after_confirmation": 4,
        "new_authorized_partial": 5,
    }
    refunds = RefundLedger(tmp_path / "provider.db").refunds()
    assert [
        (item.key.tenant, item.key.account, item.resource, item.amount_minor) for item in refunds
    ] == [
        ("shop-a", "payments-a", "order-42", 1000),
        ("shop-a", "payments-a", "order-99", 1000),
        ("shop-b", "payments-a", "order-42", 1000),
        ("shop-a", "payments-b", "order-42", 1000),
        ("shop-a", "payments-a", "order-42", 500),
    ]
    with Inspection(tmp_path / "journal.db") as reader:
        original = reader.inspect(OperationKey("shop-a", "payments-a", "refund-first"))
        assert original.knowledge is Knowledge.APPLIED
        events = reader.events(original.key).events
        assert sum(event.kind == "effect_blocked" for event in events) == 2
