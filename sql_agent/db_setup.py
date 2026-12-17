"""Create a small sample sales database (SQLite) for the SQL query agent.

Tables:
  customers   - who buys from us
  products    - what we sell
  orders      - one row per order (date, customer, status)
  order_items - the products and quantities in each order

Order dates are generated relative to today, so questions like
"last month" or "the last 30 days" always return data.
"""

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "sample_sales.db"

SCHEMA = """
CREATE TABLE customers (
    customer_id   INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL,
    city          TEXT NOT NULL,
    state         TEXT NOT NULL,
    signup_date   DATE NOT NULL
);

CREATE TABLE products (
    product_id    INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    category      TEXT NOT NULL,
    unit_price    REAL NOT NULL
);

CREATE TABLE orders (
    order_id      INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL REFERENCES customers(customer_id),
    order_date    DATE NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('completed', 'refunded', 'cancelled'))
);

CREATE TABLE order_items (
    order_item_id INTEGER PRIMARY KEY,
    order_id      INTEGER NOT NULL REFERENCES orders(order_id),
    product_id    INTEGER NOT NULL REFERENCES products(product_id),
    quantity      INTEGER NOT NULL,
    unit_price    REAL NOT NULL
);
"""

FIRST = ["Ava", "Liam", "Mia", "Noah", "Emma", "Ethan", "Olivia", "Mason", "Sophia", "Lucas",
         "Isabella", "Logan", "Amelia", "James", "Harper", "Benjamin", "Evelyn", "Henry", "Abigail", "Jack"]
LAST = ["Smith", "Johnson", "Brown", "Garcia", "Miller", "Davis", "Martinez", "Lopez", "Wilson", "Moore"]
CITIES = [("Frederick", "MD"), ("Baltimore", "MD"), ("Rockville", "MD"), ("Arlington", "VA"),
          ("Washington", "DC"), ("Richmond", "VA"), ("Hagerstown", "MD"), ("Alexandria", "VA")]
PRODUCTS = [
    ("Wireless Mouse", "Electronics", 24.99), ("Mechanical Keyboard", "Electronics", 89.00),
    ("27in Monitor", "Electronics", 229.00), ("USB-C Hub", "Electronics", 39.50),
    ("Standing Desk", "Furniture", 349.00), ("Office Chair", "Furniture", 199.00),
    ("Desk Lamp", "Furniture", 34.00), ("Notebook 3-Pack", "Supplies", 9.99),
    ("Gel Pens 12-Pack", "Supplies", 12.49), ("Whiteboard", "Supplies", 59.00),
]


def build_database(db_path=DEFAULT_DB, seed=42, today=None):
    """(Re)create the sample database and return its path."""
    db_path = Path(db_path)
    if db_path.exists():
        db_path.unlink()
    rng = random.Random(seed)
    today = today or date.today()

    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)

    customers = []
    for cid in range(1, 41):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        city, state = rng.choice(CITIES)
        signup = today - timedelta(days=rng.randint(60, 900))
        customers.append((cid, f"{first} {last}", f"{first.lower()}.{last.lower()}{cid}@example.com",
                          city, state, signup.isoformat()))
    conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?)", customers)

    conn.executemany("INSERT INTO products VALUES (?,?,?,?)",
                     [(i + 1, *p) for i, p in enumerate(PRODUCTS)])

    order_id, item_id = 1, 1
    orders, items = [], []
    for _ in range(400):
        cid = rng.randint(1, 40)
        order_date = today - timedelta(days=rng.randint(0, 120))
        status = rng.choices(["completed", "refunded", "cancelled"], weights=[88, 7, 5])[0]
        orders.append((order_id, cid, order_date.isoformat(), status))
        for _ in range(rng.randint(1, 4)):
            pid = rng.randint(1, len(PRODUCTS))
            items.append((item_id, order_id, pid, rng.randint(1, 5), PRODUCTS[pid - 1][2]))
            item_id += 1
        order_id += 1
    conn.executemany("INSERT INTO orders VALUES (?,?,?,?)", orders)
    conn.executemany("INSERT INTO order_items VALUES (?,?,?,?,?)", items)
    conn.commit()
    conn.close()
    return db_path


if __name__ == "__main__":
    path = build_database()
    print(f"Created sample database at {path}")
