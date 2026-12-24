import jalonia
from jalonia import tracechain


def test_tracechain_imports() -> None:
    assert tracechain.__doc__ is not None


def test_jalonia_is_a_namespace_package() -> None:
    # No jalonia/__init__.py (D90): the namespace is shared by every brick.
    assert jalonia.__file__ is None
