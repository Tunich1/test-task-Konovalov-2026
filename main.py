import logging
import os
from typing import Optional

from flask import Flask

from models import db
from sync import collect_leads_customers

__all__ = ["collect_leads_customers", "create_app"]

logger = logging.getLogger(__name__)


def create_app(database_uri: Optional[str] = None) -> Flask:
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = (
        database_uri
        or os.environ.get("DATABASE_URL")
        or "postgresql+psycopg://postgres:postgres@localhost:5432/postgres"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db.init_app(app)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    application = create_app()
    with application.app_context():
        collect_leads_customers(is_full=True)
