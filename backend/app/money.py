# Import libraries
from decimal import Decimal, InvalidOperation
from flask import abort

# Constants
CENT = Decimal("0.01")
DEVELOPER_PERCENT = Decimal("0.80")


# Raised inside a transaction when the balance is too low
class NotEnoughBalanceError(Exception):
	pass


# Turn a request value into a Decimal between a cent and a maximum
def parse_usd(value, maximum: Decimal, label: str = "amount") -> Decimal:
	try:
		amount = Decimal(str(value).strip())
	except InvalidOperation:
		abort(400, description=f"The {label} is not a valid number.")

	# Check finiteness first because NaN cannot be compared
	if not amount.is_finite() or not CENT <= amount <= maximum or amount != amount.quantize(CENT):
		abort(400, description=f"The {label} must be between {CENT} and {maximum} with at most two decimals.")
	return amount


# Split a price into developer and platform shares without rounding
def split_revenue(price: Decimal) -> tuple[Decimal, Decimal]:
	developer_share = price * DEVELOPER_PERCENT
	return developer_share, price - developer_share
