"""Invented demo orders: python -m payments.seed"""
import os
from datetime import date, timedelta

import psycopg

from .app import SCHEMA

# id, customer, item, price in cents, days since delivery (None = not delivered)
ORDERS = [
    ("A-1001", "alice", "City bike", 64900, 5),
    ("A-1002", "alice", "Helmet", 8900, 10),
    ("A-1003", "alice", "Bike light", 3500, 45),
    ("A-1004", "alice", "Pannier bag", 7500, None),
    ("B-2001", "bob", "Road bike", 129900, 3),
]


def seed(database_url: str) -> None:
    with psycopg.connect(database_url) as db:
        db.execute(SCHEMA)
        for order_id, user, item, cents, age in ORDERS:
            delivered = None if age is None else date.today() - timedelta(days=age)
            db.execute("INSERT INTO orders VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                       (order_id, user, item, cents, delivered))


if __name__ == "__main__":
    seed(os.environ["DATABASE_URL"])
    print(f"Seeded {len(ORDERS)} invented orders")
