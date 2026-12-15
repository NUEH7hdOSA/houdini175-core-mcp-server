"""Refusals that say where in the request they are, so a client can fix one field instead of guessing.

InputError.path is the JSON path in the arguments the client sent, such as nodes[0].params.points[1].y.
Python 2.7 (worker) and 3 (parent), no Houdini imports.
"""


class InputError(ValueError):
    """A refused request field: where it is, why, and what is allowed there (detail)."""

    def __init__(self, path, reason, **detail):
        ValueError.__init__(self, '%s: %s' % (path, reason) if path else reason)
        self.path = path
        self.reason = reason
        self.detail = detail


def at(path, error, **detail):
    """error as an InputError under path; a relative InputError (path '' or starting with [ or .) is appended."""
    if isinstance(error, InputError):
        merged = dict(detail)
        merged.update(error.detail)
        sub = error.path
        return InputError(path + sub if sub[:1] in ('', '[', '.') else sub, error.reason, **merged)
    return InputError(path, str(error), **detail)


def shown(value):
    """A short repr of a client value for an error message."""
    text = repr(value)
    return text if len(text) <= 40 else text[:37] + '...'


def error_data(error):
    """JSON-safe data for a JSON-RPC error: path, reason and detail when the refusal has them."""
    if not isinstance(error, InputError):
        return None
    data = {'path': error.path, 'reason': error.reason}
    for key, value in error.detail.items():
        if isinstance(value, (int, float, str, bool)) or value is None:
            data[key] = value
    return data
