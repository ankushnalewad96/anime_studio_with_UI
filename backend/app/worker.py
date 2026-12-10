"""Start a worker:  python -m app.worker cpu   or   python -m app.worker gpu"""
import logging
import sys

from redis import Redis
from rq import Queue, Worker

from .config import get_settings
from .db import init_db

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    queues = sys.argv[1:] or ["gpu", "cpu"]
    init_db()
    conn = Redis.from_url(get_settings().redis_url)
    Worker([Queue(q, connection=conn) for q in queues], connection=conn).work(with_scheduler=False)
