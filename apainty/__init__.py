"""Offline painting interface. Each Project.run call is one transaction."""

__version__ = "1.0.0"

from .runtime import Project
from .syntax import PaintError

__all__ = ["Project", "PaintError", "__version__"]
