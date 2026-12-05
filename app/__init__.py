"""Mini-program subscription grant service (membership space platform)."""

__all__ = ["create_app"]


def create_app():
    from .main import create_app as _factory

    return _factory()

