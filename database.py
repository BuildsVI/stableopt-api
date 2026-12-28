"""
StableOpt Database Layer
SQLite3-based storage for all platform data
"""
import sqlite3
import json
import os
import uuid
from datetime import datetime, timezone
from contextlib import contextmanager

DATABASE_PATH = os.environ.get('STABLEOPT_DB', 'stableopt.db')


def get_db():
    """Get database connection"""
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def get_db_context():
    """Context manager for database connections"""
    conn = get_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """Initialize database schema"""
    with get_db_context() as conn:
        conn.executescript(SCHEMA_SQL)
        _seed_protocols(conn)
        _seed_risk_factors(conn)


SCHEMA_SQL = """
-- ============================================
-- PROTOCOLS: DeFi protocols we monitor/integrate
-- ============================================
CREATE TABLE IF NOT EXISTS protocols (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    chain TEXT NOT NULL,
    protocol_type TEXT NOT NULL DEFAULT 'Lending',  -- Lending, Vault, Leveraged
    supply_apy REAL NOT NULL DEFAULT 0.0,
    incentive_apy REAL NOT NULL DEFAULT 0.0,
    total_apy REAL NOT NULL DEFAULT 0.0,
    risk_score INTEGER NOT NULL DEFAULT 0,  -- 0-100, higher = safer
    tvl REAL NOT NULL DEFAULT 0.0,
    liquidity REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'Planned',  -- Live, Planned
    contract_address TEXT,
    last_updated TEXT NOT NULL DEFAULT (datetime('now')),
    
    -- Risk factor details (stored as JSON)
    risk_factors TEXT DEFAULT '{}',
    
    UNIQUE(name, chain)
);

-- ============================================
-- VAULTS: User vaults for yield optimization
-- ============================================
CREATE TABLE IF NOT EXISTS vaults (
    id TEXT PRIMARY KEY,
    user_address TEXT,  -- wallet address (nullable for demo)
    asset TEXT NOT NULL DEFAULT 'USDC',
    chain TEXT NOT NULL DEFAULT 'Base',
    risk_profile TEXT NOT NULL DEFAULT 'Balanced',  -- Conservative, Balanced, Aggressive
    min_risk_score INTEGER NOT NULL DEFAULT 70,
    max_protocol_exposure REAL NOT NULL DEFAULT 0.50,
    liquidity_buffer REAL NOT NULL DEFAULT 0.05,
    deposit_amount REAL NOT NULL DEFAULT 0.0,
    current_value REAL NOT NULL DEFAULT 0.0,
    shares_minted REAL NOT NULL DEFAULT 0.0,
    net_apy REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'Active',  -- Active, Paused, Closed
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    
    -- Protocol allowlist (JSON array of protocol IDs, empty = all allowed)
    protocol_allowlist TEXT DEFAULT '[]',
    
    -- Notification preferences
    telegram_alerts INTEGER NOT NULL DEFAULT 1,
    email_alerts INTEGER NOT NULL DEFAULT 0,
    push_alerts INTEGER NOT NULL DEFAULT 1
);

-- ============================================
-- ALLOCATIONS: Current protocol allocations per vault
-- ============================================
CREATE TABLE IF NOT EXISTS allocations (
    id TEXT PRIMARY KEY,
    vault_id TEXT NOT NULL,
    protocol_id TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 0.0,  -- Percentage weight (0.0 - 1.0)
    amount REAL NOT NULL DEFAULT 0.0,  -- USD amount allocated
    current_apy REAL NOT NULL DEFAULT 0.0,
    risk_score INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'Active',  -- Active, Pending, Withdrawn
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    
    FOREIGN KEY (vault_id) REFERENCES vaults(id),
    FOREIGN KEY (protocol_id) REFERENCES protocols(id)
);

-- ============================================
-- REBALANCE HISTORY: Record of all rebalancing events
-- ============================================
CREATE TABLE IF NOT EXISTS rebalances (
    id TEXT PRIMARY KEY,
    vault_id TEXT NOT NULL,
    from_protocol_id TEXT,
    to_protocol_id TEXT,
    amount REAL NOT NULL DEFAULT 0.0,
    from_apy REAL,
    to_apy REAL,
    apy_improvement REAL,
    reason TEXT,
    gas_cost_usd REAL DEFAULT 0.0,
    tx_hash TEXT,
    status TEXT NOT NULL DEFAULT 'Completed',  -- Pending, Completed, Failed
    executed_at TEXT NOT NULL DEFAULT (datetime('now')),
    
    FOREIGN KEY (vault_id) REFERENCES vaults(id)
);

-- ============================================
-- ACTIVITY FEED: All events for audit trail
-- ============================================
CREATE TABLE IF NOT EXISTS activities (
    id TEXT PRIMARY KEY,
    vault_id TEXT,
    activity_type TEXT NOT NULL,  -- rebalance, deposit, withdraw, risk_alert, apy_change, engine_event
    title TEXT NOT NULL,
    description TEXT,
    severity TEXT DEFAULT 'info',  -- info, warning, critical
    metadata TEXT DEFAULT '{}',  -- JSON additional data
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    
    FOREIGN KEY (vault_id) REFERENCES vaults(id)
);

-- ============================================
-- ENGINE STATE: Optimizer engine status tracking
-- ============================================
CREATE TABLE IF NOT EXISTS engine_state (
    id TEXT PRIMARY KEY DEFAULT 'singleton',
    status TEXT NOT NULL DEFAULT 'Monitoring',  -- Monitoring, Scanning, Optimizing, Executing, Paused
    last_run TEXT,
    next_evaluation TEXT,
    total_evaluations INTEGER NOT NULL DEFAULT 0,
    total_rebalances INTEGER NOT NULL DEFAULT 0,
    strategies_evaluated INTEGER NOT NULL DEFAULT 0,
    uptime_seconds INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ============================================
-- RISK SCORING FACTORS: Configurable risk model
-- ============================================
CREATE TABLE IF NOT EXISTS risk_factors (
    id TEXT PRIMARY KEY,
    protocol_id TEXT NOT NULL,
    factor_name TEXT NOT NULL,
    factor_value REAL NOT NULL DEFAULT 0.0,
    weight REAL NOT NULL DEFAULT 0.0,
    last_evaluated TEXT NOT NULL DEFAULT (datetime('now')),
    
    FOREIGN KEY (protocol_id) REFERENCES protocols(id),
    UNIQUE(protocol_id, factor_name)
);

-- ============================================
-- PERFORMANCE SNAPSHOTS: Historical performance data
-- ============================================
CREATE TABLE IF NOT EXISTS performance_snapshots (
    id TEXT PRIMARY KEY,
    vault_id TEXT NOT NULL,
    date TEXT NOT NULL,
    apy REAL NOT NULL DEFAULT 0.0,
    total_value REAL NOT NULL DEFAULT 0.0,
    daily_yield REAL NOT NULL DEFAULT 0.0,
    risk_score REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    
    FOREIGN KEY (vault_id) REFERENCES vaults(id),
    UNIQUE(vault_id, date)
);

-- ============================================
-- PRICE FEEDS: Stablecoin price tracking for depeg detection
-- ============================================
CREATE TABLE IF NOT EXISTS price_feeds (
    id TEXT PRIMARY KEY,
    asset TEXT NOT NULL,
    price REAL NOT NULL DEFAULT 1.0,
    source TEXT DEFAULT 'oracle',
    deviation_from_peg REAL NOT NULL DEFAULT 0.0,
    timestamp TEXT NOT NULL DEFAULT (datetime('now')),
    
    UNIQUE(asset, timestamp)
);

-- Indices for performance
CREATE INDEX IF NOT EXISTS idx_allocations_vault ON allocations(vault_id);
CREATE INDEX IF NOT EXISTS idx_activities_vault ON activities(vault_id);
CREATE INDEX IF NOT EXISTS idx_activities_created ON activities(created_at);
CREATE INDEX IF NOT EXISTS idx_rebalances_vault ON rebalances(vault_id);
CREATE INDEX IF NOT EXISTS idx_performance_vault_date ON performance_snapshots(vault_id, date);
CREATE INDEX IF NOT EXISTS idx_protocols_chain ON protocols(chain);
CREATE INDEX IF NOT EXISTS idx_protocols_status ON protocols(status);

-- ============================================
-- USERS: Authentication & profile
-- ============================================
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE,
    password_hash TEXT,
    wallet_address TEXT UNIQUE,
    telegram_chat_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ============================================
-- AUTH NONCES: For Sign-In with Ethereum
-- ============================================
CREATE TABLE IF NOT EXISTS auth_nonces (
    wallet_address TEXT PRIMARY KEY,
    nonce TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ============================================
-- NOTIFICATIONS: Push & alert storage
-- ============================================
CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    vault_id TEXT,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT,
    channel TEXT DEFAULT 'push',
    status TEXT DEFAULT 'pending',
    read INTEGER DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    
    FOREIGN KEY (vault_id) REFERENCES vaults(id)
);

CREATE INDEX IF NOT EXISTS idx_notifications_vault ON notifications(vault_id);
CREATE INDEX IF NOT EXISTS idx_users_wallet ON users(wallet_address);
"""


def _seed_protocols(conn):
    """Seed protocol data matching the UI screenshots"""
    protocols = [
        # (id, name, chain, type, supply_apy, incentive_apy, total_apy, risk_score, tvl, liquidity, status)
        ('aave-v3-base', 'Aave V3', 'Base', 'Lending', 4.2, 1.1, 5.3, 92, 2_100_000_000, 2_100_000_000, 'Live'),
        ('moonwell-base', 'Moonwell', 'Base', 'Lending', 5.8, 2.3, 8.1, 85, 340_000_000, 340_000_000, 'Live'),
        ('compound-v3-eth', 'Compound V3', 'Ethereum', 'Lending', 3.9, 0.8, 4.7, 94, 1_800_000_000, 1_800_000_000, 'Live'),
        ('morpho-base', 'Morpho', 'Base', 'Lending', 6.1, 1.5, 7.6, 80, 850_000_000, 850_000_000, 'Live'),
        ('spark-eth', 'Spark', 'Ethereum', 'Lending', 5.0, 1.2, 6.2, 89, 1_400_000_000, 1_400_000_000, 'Live'),
        ('seamless-base', 'Seamless', 'Base', 'Lending', 7.2, 3.1, 10.3, 72, 120_000_000, 120_000_000, 'Planned'),
        ('euler-v2-arb', 'Euler V2', 'Arbitrum', 'Lending', 5.5, 1.8, 7.3, 78, 410_000_000, 410_000_000, 'Planned'),
        ('yearn-v3-eth', 'Yearn V3', 'Ethereum', 'Vault', 4.8, 0.5, 5.3, 88, 620_000_000, 620_000_000, 'Planned'),
        ('aave-v3-eth', 'Aave V3', 'Ethereum', 'Lending', 3.5, 0.5, 4.0, 95, 8_500_000_000, 8_500_000_000, 'Live'),
    ]
    
    existing = conn.execute("SELECT COUNT(*) FROM protocols").fetchone()[0]
    if existing > 0:
        return
    
    for p in protocols:
        risk_factors = json.dumps({
            'protocol_maturity': min(100, p[7] + 5),
            'tvl_stability': min(100, p[7] + 3),
            'audit_status': min(100, p[7] - 2) if p[7] > 10 else p[7],
            'oracle_reliability': min(100, p[7] + 1),
            'governance_risk': min(100, p[7] - 1) if p[7] > 5 else p[7],
            'incident_history': min(100, p[7] + 2),
        })
        
        conn.execute(
            """INSERT INTO protocols (id, name, chain, protocol_type, supply_apy, incentive_apy, 
               total_apy, risk_score, tvl, liquidity, status, risk_factors)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (*p, risk_factors)
        )


def _seed_risk_factors(conn):
    """Seed risk factor data for each protocol"""
    existing = conn.execute("SELECT COUNT(*) FROM risk_factors").fetchone()[0]
    if existing > 0:
        return
    
    protocols = conn.execute("SELECT id, risk_score, risk_factors FROM protocols").fetchall()
    
    factor_names = [
        'protocol_maturity', 'tvl_stability', 'audit_status',
        'oracle_reliability', 'governance_risk', 'incident_history'
    ]
    
    weights = {
        'protocol_maturity': 0.20,
        'tvl_stability': 0.20,
        'audit_status': 0.15,
        'oracle_reliability': 0.15,
        'governance_risk': 0.15,
        'incident_history': 0.15,
    }
    
    for protocol in protocols:
        risk_data = json.loads(protocol['risk_factors'])
        for factor in factor_names:
            factor_id = f"{protocol['id']}-{factor}"
            value = risk_data.get(factor, protocol['risk_score'])
            conn.execute(
                """INSERT INTO risk_factors (id, protocol_id, factor_name, factor_value, weight)
                   VALUES (?, ?, ?, ?, ?)""",
                (factor_id, protocol['id'], factor, value, weights[factor])
            )
    
    # Seed engine state
    existing_engine = conn.execute("SELECT COUNT(*) FROM engine_state").fetchone()[0]
    if existing_engine == 0:
        conn.execute(
            """INSERT INTO engine_state (id, status, last_run, next_evaluation, 
               total_evaluations, total_rebalances, strategies_evaluated)
               VALUES ('singleton', 'Monitoring', datetime('now'), datetime('now', '+45 seconds'), 
               1247, 642000, 1200)"""
        )


def generate_id():
    """Generate a unique ID"""
    return str(uuid.uuid4())


if __name__ == '__main__':
    init_db()
    print("Database initialized successfully!")
    
    with get_db_context() as conn:
        protocols = conn.execute("SELECT * FROM protocols").fetchall()
        print(f"\nSeeded {len(protocols)} protocols:")
        for p in protocols:
            print(f"  - {p['name']} ({p['chain']}): {p['total_apy']}% APY, Risk: {p['risk_score']}, Status: {p['status']}")
