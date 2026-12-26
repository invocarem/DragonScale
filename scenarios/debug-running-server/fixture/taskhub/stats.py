"""Summary statistics for comma-separated numeric query parameters."""

from taskhub.errors import BadRequest


def parse_values(raw):
    return [float(part) for part in raw]


def summarize(raw):
    values = parse_values(raw)
    total = sum(values)
    return {"count": len(values), "sum": total, "mean": total / len(values)}
