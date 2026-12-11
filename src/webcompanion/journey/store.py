"""Moved to webcompanion.canvas.store (1.5.0): every canvas reads its comments with it, not only a journey's."""
import sys

from webcompanion.canvas import store as _store

sys.modules[__name__] = _store
