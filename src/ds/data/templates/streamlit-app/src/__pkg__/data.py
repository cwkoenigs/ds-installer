"""Summarize input records without a running web app."""


def totals(records):
    result = {}
    for warehouse, units in records:
        result[warehouse] = result.get(warehouse, 0) + units
    return result
