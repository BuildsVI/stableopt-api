"""
StableOpt API Configuration
"""
import os

class Config:
    """Base configuration"""
    SECRET_KEY = os.environ.get('SECRET_KEY', 'stableopt-dev-secret-key-change-in-production')
    DATABASE_URI = os.environ.get('DATABASE_URI', 'stableopt.db')
    
    # Engine settings
    ENGINE_SCAN_INTERVAL_SECONDS = 60  # How often the engine scans markets
    ENGINE_REBALANCE_COOLDOWN_SECONDS = 300  # Min time between rebalances
    
    # Risk defaults
    DEFAULT_MAX_PROTOCOL_EXPOSURE = 0.50  # 50%
    DEFAULT_LIQUIDITY_BUFFER = 0.05  # 5%
    DEFAULT_MIN_RISK_SCORE_CONSERVATIVE = 85
    DEFAULT_MIN_RISK_SCORE_BALANCED = 70
    DEFAULT_MIN_RISK_SCORE_AGGRESSIVE = 55
    
    # Supported chains
    SUPPORTED_CHAINS = ['Base', 'Ethereum', 'Arbitrum']
    LIVE_CHAINS = ['Base', 'Ethereum']
    
    # Supported assets
    SUPPORTED_ASSETS = ['USDC', 'USDT', 'DAI', 'FRAX', 'TUSD', 'USDP']
    
    # Risk scoring weights
    RISK_WEIGHTS = {
        'protocol_maturity': 0.20,
        'tvl_stability': 0.20,
        'audit_status': 0.15,
        'oracle_reliability': 0.15,
        'governance_risk': 0.15,
        'incident_history': 0.15,
    }
    
    # Gas optimization
    MIN_REBALANCE_IMPROVEMENT_BPS = 25  # Only rebalance if improvement > 25 bps
    GAS_COST_ESTIMATE_USD = {
        'Base': 0.01,
        'Ethereum': 5.00,
        'Arbitrum': 0.10,
    }
    
    # Optimization constraints
    OPTIMIZER_MAX_ITERATIONS = 1000
    OPTIMIZER_TOLERANCE = 1e-8


class DevelopmentConfig(Config):
    DEBUG = True

class ProductionConfig(Config):
    DEBUG = False

config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'default': DevelopmentConfig,
}
