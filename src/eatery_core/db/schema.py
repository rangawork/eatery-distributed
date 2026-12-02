from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS menu_items (
    code            TEXT PRIMARY KEY,
    display_name    TEXT NOT NULL,
    category        TEXT NOT NULL,
    unit_price      TEXT NOT NULL,
    is_active       INTEGER NOT NULL DEFAULT 1,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS addons (
    code            TEXT PRIMARY KEY,
    display_name    TEXT NOT NULL,
    unit_price      TEXT NOT NULL,
    is_active       INTEGER NOT NULL DEFAULT 1,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id     TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    points_balance  INTEGER NOT NULL DEFAULT 0 CHECK (points_balance >= 0),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id                TEXT PRIMARY KEY,
    customer_id             TEXT REFERENCES customers(customer_id),
    status                  TEXT NOT NULL CHECK (
                                status IN ('CREATED', 'PAYMENT_PENDING', 'SETTLED', 'PAYMENT_FAILED', 'CANCELLED')
                            ),
    happy_hour              INTEGER NOT NULL DEFAULT 0 CHECK (happy_hour IN (0, 1)),
    subtotal_usd            TEXT NOT NULL,
    discount_rule           TEXT NOT NULL,
    discount_usd            TEXT NOT NULL,
    points_redeemed         INTEGER NOT NULL DEFAULT 0 CHECK (points_redeemed >= 0 AND points_redeemed % 25 = 0),
    loyalty_credit_usd      TEXT NOT NULL DEFAULT '0.00',
    net_payable_usd         TEXT NOT NULL,
    points_earned           INTEGER NOT NULL DEFAULT 0 CHECK (points_earned >= 0),
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_items (
    line_id                 TEXT PRIMARY KEY,
    order_id                TEXT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    item_code               TEXT NOT NULL REFERENCES menu_items(code),
    item_name               TEXT NOT NULL,
    item_unit_price_usd     TEXT NOT NULL,
    quantity                INTEGER NOT NULL CHECK (quantity > 0),
    addons_json             TEXT NOT NULL,
    line_total_usd          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id              TEXT PRIMARY KEY,
    order_id                TEXT NOT NULL REFERENCES orders(order_id),
    idempotency_key         TEXT NOT NULL UNIQUE,
    provider_ref            TEXT,
    amount_usd              TEXT NOT NULL,
    status                  TEXT NOT NULL CHECK (status IN ('PENDING', 'SETTLED', 'FAILED')),
    failure_reason          TEXT,
    created_at              TEXT NOT NULL,
    settled_at              TEXT
);

CREATE TABLE IF NOT EXISTS loyalty_ledger (
    entry_id                TEXT PRIMARY KEY,
    customer_id             TEXT NOT NULL REFERENCES customers(customer_id),
    order_id                TEXT NOT NULL REFERENCES orders(order_id),
    entry_type              TEXT NOT NULL CHECK (entry_type IN ('EARN', 'REDEEM')),
    points_delta            INTEGER NOT NULL,
    amount_ref_usd          TEXT NOT NULL,
    created_at              TEXT NOT NULL,
    UNIQUE (order_id, entry_type)
);

CREATE INDEX IF NOT EXISTS idx_orders_created_at ON orders(created_at);
CREATE INDEX IF NOT EXISTS idx_orders_customer_id ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_payments_order_id ON payments(order_id);
CREATE INDEX IF NOT EXISTS idx_loyalty_customer_id ON loyalty_ledger(customer_id);
"""

SEED_DATA_SQL = """
INSERT OR IGNORE INTO menu_items (code, display_name, category, unit_price, is_active, updated_at) VALUES
    ('cola',            'Classic Cola',          'soft_drink', '1.80', 1, '2026-12-02T08:00:00Z'),
    ('lemon_soda',      'Sparkling Lemon Soda',  'soft_drink', '2.00', 1, '2026-12-02T08:00:00Z'),
    ('espresso',        'Espresso',              'coffee',     '2.50', 1, '2026-12-02T08:00:00Z'),
    ('americano',       'Americano',             'coffee',     '3.00', 1, '2026-12-02T08:00:00Z'),
    ('latte',           'House Latte',           'coffee',     '3.90', 1, '2026-12-02T08:00:00Z'),
    ('butter_biscuits', 'Butter Biscuits Pack',  'biscuit',    '2.20', 1, '2026-12-02T08:00:00Z'),
    ('oat_biscuits',    'Honey Oat Biscuits',    'biscuit',    '2.60', 1, '2026-12-02T08:00:00Z'),
    ('vanilla_cake',    'Vanilla Sponge Slice',  'cake',       '3.75', 1, '2026-12-02T08:00:00Z'),
    ('chocolate_cake',  'Chocolate Cake Slice',  'cake',       '4.25', 1, '2026-12-02T08:00:00Z');

INSERT OR IGNORE INTO addons (code, display_name, unit_price, is_active, updated_at) VALUES
    ('caramel_syrup',   'Caramel Syrup',         '0.50', 1, '2026-12-02T08:00:00Z'),
    ('whipped_cream',   'Whipped Cream',         '0.60', 1, '2026-12-02T08:00:00Z'),
    ('oat_milk',        'Oat Milk Upgrade',      '0.75', 1, '2026-12-02T08:00:00Z'),
    ('extra_shot',      'Extra Espresso Shot',   '1.00', 1, '2026-12-02T08:00:00Z');

INSERT OR IGNORE INTO customers (customer_id, name, points_balance, created_at, updated_at) VALUES
    ('CUST-101', 'Arjun Mehta',    60, '2026-12-01T10:00:00Z', '2026-12-01T10:00:00Z'),
    ('CUST-102', 'Meera Krishnan', 25, '2026-12-01T10:05:00Z', '2026-12-01T10:05:00Z'),
    ('CUST-103', 'Daniel George',  10, '2026-12-01T10:10:00Z', '2026-12-01T10:10:00Z');

INSERT OR IGNORE INTO orders (
    order_id, customer_id, status, happy_hour,
    subtotal_usd, discount_rule, discount_usd,
    points_redeemed, loyalty_credit_usd, net_payable_usd, points_earned,
    created_at, updated_at
) VALUES
    ('ORD-1001', 'CUST-101', 'SETTLED', 0,
     '5.80', 'none', '0.00',
     0, '0.00', '5.80', 5,
     '2026-12-02T09:00:00Z', '2026-12-02T09:00:05Z'),
    ('ORD-1002', 'CUST-102', 'SETTLED', 0,
     '15.55', 'normal_over_10_10_pct', '1.56',
     25, '1.00', '12.99', 12,
     '2026-12-02T09:15:00Z', '2026-12-02T09:15:05Z'),
    ('ORD-1003', 'CUST-103', 'SETTLED', 1,
     '13.55', 'happy_hour_25_pct', '3.39',
     0, '0.00', '10.16', 10,
     '2026-12-02T09:30:00Z', '2026-12-02T09:30:05Z');

INSERT OR IGNORE INTO order_items (
    line_id, order_id, item_code, item_name, item_unit_price_usd, quantity, addons_json, line_total_usd
) VALUES
    ('LINE-1001-1', 'ORD-1001', 'cola',           'Classic Cola',         '1.80', 2, '[]', '3.60'),
    ('LINE-1001-2', 'ORD-1001', 'butter_biscuits','Butter Biscuits Pack', '2.20', 1, '[]', '2.20'),
    ('LINE-1002-1', 'ORD-1002', 'latte',          'House Latte',          '3.90', 2, '[{"code":"oat_milk","name":"Oat Milk Upgrade","unit_price_usd":"0.75"},{"code":"extra_shot","name":"Extra Espresso Shot","unit_price_usd":"1.00"}]', '11.30'),
    ('LINE-1002-2', 'ORD-1002', 'chocolate_cake', 'Chocolate Cake Slice', '4.25', 1, '[]', '4.25'),
    ('LINE-1003-1', 'ORD-1003', 'latte',          'House Latte',          '3.90', 2, '[{"code":"oat_milk","name":"Oat Milk Upgrade","unit_price_usd":"0.75"}]', '9.30'),
    ('LINE-1003-2', 'ORD-1003', 'chocolate_cake', 'Chocolate Cake Slice', '4.25', 1, '[]', '4.25');

INSERT OR IGNORE INTO payments (
    payment_id, order_id, idempotency_key, provider_ref, amount_usd, status, failure_reason, created_at, settled_at
) VALUES
    ('PAY-1001', 'ORD-1001', 'idem-ord-1001', 'mock_gw_1001', '5.80',  'SETTLED', NULL, '2026-12-02T09:00:01Z', '2026-12-02T09:00:05Z'),
    ('PAY-1002', 'ORD-1002', 'idem-ord-1002', 'mock_gw_1002', '12.99', 'SETTLED', NULL, '2026-12-02T09:15:01Z', '2026-12-02T09:15:05Z'),
    ('PAY-1003', 'ORD-1003', 'idem-ord-1003', 'mock_gw_1003', '10.16', 'SETTLED', NULL, '2026-12-02T09:30:01Z', '2026-12-02T09:30:05Z');

INSERT OR IGNORE INTO loyalty_ledger (
    entry_id, customer_id, order_id, entry_type, points_delta, amount_ref_usd, created_at
) VALUES
    ('LED-1001-E', 'CUST-101', 'ORD-1001', 'EARN',    5,   '5.80',  '2026-12-02T09:00:05Z'),
    ('LED-1002-R', 'CUST-102', 'ORD-1002', 'REDEEM', -25,  '1.00',  '2026-12-02T09:15:05Z'),
    ('LED-1002-E', 'CUST-102', 'ORD-1002', 'EARN',    12,  '12.99', '2026-12-02T09:15:05Z'),
    ('LED-1003-E', 'CUST-103', 'ORD-1003', 'EARN',    10,  '10.16', '2026-12-02T09:30:05Z');
"""


def open_connection(db_path: str | Path) -> sqlite3.Connection:
    path_str = str(db_path)
    conn = sqlite3.connect(path_str, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    if path_str != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
    return conn


def initialize_database(db_path: str | Path, seed: bool = True) -> None:
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with open_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        if seed:
            conn.executescript(SEED_DATA_SQL)
        conn.commit()