"""Daily ITA Matrix airplane ticket price tracker."""

__version__ = "0.1.0"

from .itamatrix import ParsedRoute, is_route_expired, parse_itamatrix_url

__all__ = [
    "__version__",
    "ParsedRoute",
    "parse_itamatrix_url",
    "is_route_expired",
]
