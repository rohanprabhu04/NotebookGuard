"""NotebookGuard Flask application package (Owner: Member 2)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from flask import Flask


def create_app() -> "Flask":
    """Application factory stub. Owned by Member 2."""
    from flask import Flask

    app = Flask(__name__)
    return app
