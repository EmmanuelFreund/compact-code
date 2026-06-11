"""compact-code: dense Python for AI agents, readable view for humans."""

from .compactor import compact_source, verify_equivalence
from .expand import expand_source

__version__ = "0.1.0"
__all__ = ["compact_source", "verify_equivalence", "expand_source", "__version__"]
