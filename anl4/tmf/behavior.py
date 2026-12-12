"""TMF630 REST guidelines: pagination, filtering, field selection, errors."""

import json

from fastapi import HTTPException, Response


def _value(item, field):
    if isinstance(item, dict):
        return item.get(field)
    return getattr(item, field, None)


def apply_filter(items, expression: str | None):
    """Support field=value, field!=value, and comma lists (OR) per field."""
    if not expression:
        return items
    result = list(items)
    for clause in (part.strip() for part in expression.split(";")):
        if not clause:
            continue
        operator = "!=" if "!=" in clause else "="
        field, _, raw = clause.partition(operator)
        field = field.strip()
        values = [value.strip().strip("'\"") for value in raw.split(",")]
        if operator == "!=":
            result = [item for item in result if str(_value(item, field)) not in values]
        else:
            result = [item for item in result if str(_value(item, field)) in values]
    return result


def apply_fields(item, fields: str | None):
    """Return only the requested comma-separated fields."""
    if not fields:
        return item
    wanted = {field.strip() for field in fields.split(",") if field.strip()}
    if isinstance(item, dict):
        return {key: value for key, value in item.items() if key in wanted}
    data = item.model_dump(by_alias=True, exclude_none=True)
    return {key: value for key, value in data.items() if key in wanted}


def sort_items(items, expression: str | None):
    if not expression:
        return items
    keys = []
    for key in expression.split(","):
        key = key.strip()
        if key.startswith("-"):
            keys.append((key[1:], True))
        else:
            keys.append((key, False))
    result = list(items)
    for key, reverse in reversed(keys):
        result.sort(key=lambda item: (str(_value(item, key) or "")), reverse=reverse)
    return result


def page(items, offset: int, limit: int):
    return items[offset:offset + limit]


def set_headers(response: Response, total: int, offset: int, limit: int):
    end = min(total, offset + limit) if total else 0
    response.headers["X-Total-Count"] = str(total)
    response.headers["Content-Range"] = f"items {offset}-{max(offset, end - 1)}/{total}"


def error(status: int, code: str, reason: str, message: str):
    raise HTTPException(status, detail=json.dumps(
        {"code": code, "reason": reason, "message": message, "status": str(status)}))