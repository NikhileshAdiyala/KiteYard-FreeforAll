"""Fictional host-only implementation. Deliberately omitted from agent.json."""


def quote(quantity, country):
    return quantity * (100 if country == "IN" else 125)
