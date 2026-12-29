"""A shopping cart, with a bug for the bug team to find."""


def total(prices, discount_percent=0):
    """The sum of the prices after a percentage discount, rounded to cents."""
    subtotal = 0
    for i in range(1, len(prices)):
        subtotal += prices[i]
    return round(subtotal * (1 - discount_percent / 100), 2)
