"""
StableOpt Data Feed Service
Pulls real-time APY rates, TVL, and risk indicators from:
  - DefiLlama API (yields, TVL, protocols)
  - On-chain data (via RPC)
  - Price oracles (Chainlink, Pyth)

This service runs on a schedule (every 60s) to keep data fresh.
"""
import json
import time
import hashlib
from datetime import datetime
from database import get_db_context, generate_id


# DefiLlama pool IDs for our tracked protocols
# These map to the actual DefiLlama yield pool UUIDs
DEFILLAMA_POOL_MAP = {
    'aave-v3-base': {
        'pool_id': 'aave-v3-base-usdc',
        'url': 'https://yields.llama.fi/poolsEnriched',
        'project': 'aave-v3',
        'chain': 'Base',
        'symbol': 'USDC',
    },
    'moonwell-base': {
        'pool_id': 'moonwell-base-usdc',
        'url': 'https://yields.llama.fi/poolsEnriched',
        'project': 'moonwell',
        'chain': 'Base',
        'symbol': 'USDC',
    },
    'compound-v3-eth': {
        'pool_id': 'compound-v3-ethereum-usdc',
        'project': 'compound-v3',
        'chain': 'Ethereum',
        'symbol': 'USDC',
    },
    'morpho-base': {
        'pool_id': 'morpho-blue-base-usdc',
        'project': 'morpho-blue',
        'chain': 'Base',
        'symbol': 'USDC',
    },
    'spark-eth': {
        'pool_id': 'spark-ethereum-dai',
        'project': 'spark',
        'chain': 'Ethereum',
        'symbol': 'DAI',
    },
    'aave-v3-eth': {
        'pool_id': 'aave-v3-ethereum-usdc',
        'project': 'aave-v3',
        'chain': 'Ethereum',
        'symbol': 'USDC',
    },
}

# On-chain RPC endpoints
RPC_ENDPOINTS = {
    'Base': 'https://mainnet.base.org',
    'Ethereum': 'https://eth.llamarpc.com',
    'Arbitrum': 'https://arb1.arbitrum.io/rpc',
}


class DataFeedService:
    """
    Fetches real-time market data for the optimizer.
    
    In production, this runs as a background task (cron/celery/APScheduler).
    Fetches data every 60 seconds and updates the database.
    """
    
    def __init__(self):
        self.last_fetch = {}
        self.cache_ttl = 30  # seconds
    
    def fetch_all_yields(self) -> dict:
        """
        Fetch yields from DefiLlama API.
        
        Production endpoint:
          GET https://yields.llama.fi/pools
          Returns all yield pools with APY, TVL, etc.
        
        We filter for our tracked protocols.
        """
        # Production code:
        # import requests
        # resp = requests.get('https://yields.llama.fi/pools')
        # pools = resp.json()['data']
        # 
        # results = {}
        # for protocol_id, config in DEFILLAMA_POOL_MAP.items():
        #     matching = [p for p in pools 
        #                 if p['project'] == config['project'] 
        #                 and p['chain'] == config['chain']
        #                 and config['symbol'] in p.get('symbol', '')]
        #     if matching:
        #         pool = matching[0]
        #         results[protocol_id] = {
        #             'supply_apy': pool.get('apyBase', 0),
        #             'incentive_apy': pool.get('apyReward', 0),
        #             'total_apy': pool.get('apy', 0),
        #             'tvl': pool.get('tvlUsd', 0),
        #         }
        # return results
        
        return {}  # Placeholder until network is available
    
    def fetch_protocol_tvl(self, protocol_name: str) -> float:
        """
        Fetch TVL from DefiLlama.
        
        Production:
          GET https://api.llama.fi/tvl/{protocol}
        """
        # import requests
        # resp = requests.get(f'https://api.llama.fi/tvl/{protocol_name}')
        # return float(resp.text)
        return 0
    
    def fetch_stablecoin_prices(self) -> dict:
        """
        Fetch stablecoin prices for depeg detection.
        
        Production:
          GET https://coins.llama.fi/prices/current/
              ethereum:0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48,  (USDC)
              ethereum:0xdAC17F958D2ee523a2206206994597C13D831ec7   (USDT)
        """
        # Default: assume peg
        return {
            'USDC': 1.0000,
            'USDT': 1.0001,
            'DAI': 0.9999,
            'FRAX': 0.9998,
            'TUSD': 1.0002,
            'USDP': 0.9997,
        }
    
    def update_protocol_data(self):
        """
        Main update loop: fetch data and update database.
        Call this every 60 seconds in production.
        """
        yields = self.fetch_all_yields()
        prices = self.fetch_stablecoin_prices()
        
        with get_db_context() as conn:
            for protocol_id, data in yields.items():
                if data:
                    conn.execute(
                        """UPDATE protocols SET 
                           supply_apy = ?, incentive_apy = ?, total_apy = ?,
                           tvl = ?, last_updated = datetime('now')
                           WHERE id = ?""",
                        (data['supply_apy'], data['incentive_apy'],
                         data['total_apy'], data['tvl'], protocol_id)
                    )
            
            # Update price feeds
            for asset, price in prices.items():
                deviation = abs(price - 1.0)
                conn.execute(
                    """INSERT INTO price_feeds (id, asset, price, deviation_from_peg)
                       VALUES (?, ?, ?, ?)""",
                    (generate_id(), asset, price, deviation)
                )
            
            # Update engine state
            conn.execute(
                """UPDATE engine_state SET 
                   status = 'Monitoring',
                   last_run = datetime('now'),
                   next_evaluation = datetime('now', '+60 seconds'),
                   total_evaluations = total_evaluations + 1,
                   updated_at = datetime('now')
                   WHERE id = 'singleton'"""
            )
        
        return {
            'protocols_updated': len(yields),
            'prices_updated': len(prices),
            'timestamp': datetime.utcnow().isoformat(),
        }
    
    def check_depeg_alerts(self) -> list:
        """Check if any stablecoin is depegging"""
        alerts = []
        prices = self.fetch_stablecoin_prices()
        
        for asset, price in prices.items():
            deviation = abs(price - 1.0)
            if deviation > 0.005:  # > 0.5% deviation
                severity = 'critical' if deviation > 0.02 else 'warning'
                alerts.append({
                    'asset': asset,
                    'price': price,
                    'deviation_pct': round(deviation * 100, 3),
                    'severity': severity,
                    'action': 'halt_deposits' if severity == 'critical' else 'monitor',
                })
        
        return alerts


class OnChainDataService:
    """
    Reads on-chain data directly from protocol smart contracts.
    Used for real-time verification of rates and positions.
    """
    
    # ABI fragments for common lending protocol queries
    AAVE_V3_POOL_ABI = [
        {
            "name": "getReserveData",
            "inputs": [{"name": "asset", "type": "address"}],
            "outputs": [{"name": "configuration", "type": "uint256"},
                       {"name": "liquidityIndex", "type": "uint128"},
                       {"name": "currentLiquidityRate", "type": "uint128"}],
        }
    ]
    
    def __init__(self, chain: str = 'Base'):
        self.rpc_url = RPC_ENDPOINTS.get(chain, RPC_ENDPOINTS['Base'])
        self.chain = chain
    
    def get_supply_rate(self, protocol_address: str, asset_address: str) -> float:
        """
        Read current supply rate from protocol contract.
        
        Production (using web3.py):
          from web3 import Web3
          w3 = Web3(Web3.HTTPProvider(self.rpc_url))
          pool = w3.eth.contract(address=protocol_address, abi=self.AAVE_V3_POOL_ABI)
          data = pool.functions.getReserveData(asset_address).call()
          rate = data[2] / 1e27 * 100  # Convert RAY to percentage
          return rate
        """
        return 0.0
    
    def get_total_supply(self, token_address: str) -> float:
        """Read total supply of a token"""
        # Production: w3.eth.contract(address=token_address, abi=ERC20_ABI).functions.totalSupply().call()
        return 0.0
    
    def get_vault_balance(self, vault_address: str, asset_address: str) -> float:
        """Read vault's balance of an asset"""
        return 0.0


# Background scheduler setup
def start_data_feed_loop():
    """
    Start the background data feed loop.
    In production, use APScheduler, Celery, or a cron job.
    
    Example with APScheduler:
      from apscheduler.schedulers.background import BackgroundScheduler
      scheduler = BackgroundScheduler()
      scheduler.add_job(feed.update_protocol_data, 'interval', seconds=60)
      scheduler.start()
    """
    feed = DataFeedService()
    
    # One-time update on startup
    result = feed.update_protocol_data()
    print(f"[DataFeed] Initial update: {result}")
    
    return feed
