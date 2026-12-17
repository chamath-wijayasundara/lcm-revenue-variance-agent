import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL

from .db import Store

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def make_store(url=None, files=None):
    if url is None:
        url = os.getenv("DATABASE_URL")
    if url is None and os.getenv("MYSQL_HOST"):
        url = URL.create("mysql+pymysql", username=os.getenv("MYSQL_USER", "revenue_app"),
                         password=os.environ["MYSQL_PASSWORD"], host=os.environ["MYSQL_HOST"],
                         port=int(os.getenv("MYSQL_PORT", "3306")), database="revenue_variance")
    if url is None:
        (ROOT / ".local").mkdir(exist_ok=True)
        url = f"sqlite:///{ROOT / '.local/workbench.db'}"
    return Store(url, files or os.getenv("PRIVATE_FILES", ROOT / ".local/files"))
