import json

def alone(value):
    """The document without its second adult, whose accounts and debts go too."""
    if isinstance(value, dict):
        if "joint" in value:
            return "p1"
        kept = {key: alone(item) for key, item in value.items()}
        for heir in ("beneficiary", "successor_holder"):
            if kept.get(heir) == "p2":
                kept[heir] = None
        return kept
    if isinstance(value, list):
        kept = [alone(item) for item in value]
        return [item for item in kept if 'p2"' not in json.dumps(item)]
    return value
