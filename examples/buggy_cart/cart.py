"""A tiny shopping cart with two bugs in it."""


def total(prices, discount_percent=0):
    """Return the total price after a percentage discount."""
    return sum(prices) - discount_percent


def average_price(prices):
    """Return the average price, or 0 for an empty cart."""
    return sum(prices) / len(prices)
