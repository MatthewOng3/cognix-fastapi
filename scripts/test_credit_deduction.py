import argparse
from decimal import Decimal
import sys
from pathlib import Path


def main() -> int:
    # Ensure repo root is on sys.path so `import app...` works when run as a script.
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    parser = argparse.ArgumentParser(description="Test CreditManagement.deduct_credits without a full build run.")
    parser.add_argument("--user-id", required=True, help="Supabase user_id to charge")
    parser.add_argument("--amount", required=True, help="Amount to deduct (e.g. 0.25)")
    parser.add_argument("--offset", default="0", help="Extra offset to deduct (e.g. 0.3)")
    parser.add_argument("--transaction-type", default="OPENROUTER_CREDIT", help="Transaction type label")
    parser.add_argument("--description", default="Manual credit deduction test", help="Transaction description")
    parser.add_argument("--dry-run", action="store_true", help="Only read balance and compute result; do not write")
    args = parser.parse_args()

    amount = Decimal(str(args.amount))
    offset = float(args.offset)

    # Import inside main so argparse --help is instant even if env is missing deps.
    from app.credits.credit_management import CreditManagement

    cm = CreditManagement(args.user_id)

    balance_before = cm.get_user_balance(args.user_id)
    balance_after = balance_before - amount - Decimal(str(offset))
    print(f"balance_before={balance_before}")
    print(f"balance_after={balance_after}")

    if args.dry_run:
        print("dry_run=true (no writes performed)")
        return 0

    res = cm.deduct_credits(
        amount=amount,
        transaction_type=args.transaction_type,
        description=args.description,
        offset=offset,
        metadata={"source": "scripts/test_credit_deduction.py"},
    )
    print("deduct_credits_result=", res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

