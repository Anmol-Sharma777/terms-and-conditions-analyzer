"""Vercel serverless entry point for the Flask application."""
import sys
from pathlib import Path

# Make the repository root importable when Vercel loads this function.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import app  # noqa: E402

# Vercel detects the Flask WSGI application exposed as "app".
