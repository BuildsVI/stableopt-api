"""
StableOpt Vault Management Service
Handles vault creation, deposits, withdrawals, and lifecycle management.
"""
import json
import math
import random
from datetime import datetime, timedelta
from database import get_db_context, generate_id


# Fee structure
MANAGEMENT_FEE_BPS = 0  # 0% management fee (initially)
PERFORMANCE_FEE_BPS = 0  # 0% performance fee (initially)
ENTRY_FEE_BPS = 20  # 0.20% entry fee (for shares calculation)


def create_vault(data: dict) -> dict:
    """
    Create a new optimizer vault.
    Implements the 4-step creation wizard:
    1. Asset & Chain
    2. Risk Profile
    3. Guardrails (max exposure, liquidity buffer, deposit amount)
    4. Review & Deposit
    """
    vault_id = generate_id()
    
    asset = data.get('asset', 'USDC')
    chain = data.get('chain', 'Base')
    risk_profile = data.get('risk_profile', 'Balanced')
    deposit_amount = float(data.get('deposit_amount', 0))
    max_protocol_exposure = float(data.get('max_protocol_exposure', 0.50))
    liquidity_buffer = float(data.get('liquidity_buffer', 0.05))
    protocol_allowlist = data.get('protocol_allowlist', [])
    user_address = data.get('user_address', None)
    
    # Determine min risk score from profile
    risk_scores = {
        'Conservative': 85,
        'Balanced': 70,
        'Aggressive': 55,
    }
    min_risk_score = risk_scores.get(risk_profile, 70)
    
    # Calculate shares (with entry fee)
    entry_fee = deposit_amount * (ENTRY_FEE_BPS / 10000)
    net_deposit = deposit_amount - entry_fee
    shares_minted = math.floor(net_deposit * 0.998)  # Slight discount for share price
    
    with get_db_context() as conn:
        conn.execute(
            """INSERT INTO vaults 
               (id, user_address, asset, chain, risk_profile, min_risk_score,
                max_protocol_exposure, liquidity_buffer, deposit_amount, current_value,
                shares_minted, protocol_allowlist)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (vault_id, user_address, asset, chain, risk_profile, min_risk_score,
             max_protocol_exposure, liquidity_buffer, deposit_amount, deposit_amount,
             shares_minted, json.dumps(protocol_allowlist))
        )
        
        # Log deposit activity
        conn.execute(
            """INSERT INTO activities (id, vault_id, activity_type, title, description, severity)
               VALUES (?, ?, 'deposit', ?, ?, 'info')""",
            (generate_id(), vault_id,
             f"Deposited {deposit_amount:,.0f} {asset} into vault",
             f"New vault created on {chain} with {risk_profile} risk profile")
        )
        
        # Update engine stats
        conn.execute(
            """UPDATE engine_state SET 
               total_evaluations = total_evaluations + 1,
               updated_at = datetime('now')
               WHERE id = 'singleton'"""
        )
    
    return {
        'id': vault_id,
        'asset': asset,
        'chain': chain,
        'risk_profile': risk_profile,
        'min_risk_score': min_risk_score,
        'max_protocol_exposure': max_protocol_exposure,
        'liquidity_buffer': liquidity_buffer,
        'deposit_amount': deposit_amount,
        'current_value': deposit_amount,
        'shares_minted': shares_minted,
        'status': 'Active',
    }


def get_vault(vault_id: str) -> dict:
    """Get vault details"""
    with get_db_context() as conn:
        vault = conn.execute("SELECT * FROM vaults WHERE id = ?", (vault_id,)).fetchone()
        if not vault:
            return None
        return dict(vault)


def list_vaults(user_address: str = None) -> list:
    """List all vaults, optionally filtered by user"""
    with get_db_context() as conn:
        if user_address:
            vaults = conn.execute(
                "SELECT * FROM vaults WHERE user_address = ? ORDER BY created_at DESC",
                (user_address,)
            ).fetchall()
        else:
            vaults = conn.execute(
                "SELECT * FROM vaults ORDER BY created_at DESC"
            ).fetchall()
        return [dict(v) for v in vaults]


def deposit(vault_id: str, amount: float) -> dict:
    """Add more funds to an existing vault"""
    with get_db_context() as conn:
        vault = conn.execute("SELECT * FROM vaults WHERE id = ?", (vault_id,)).fetchone()
        if not vault:
            return {'success': False, 'message': 'Vault not found'}
        
        if vault['status'] != 'Active':
            return {'success': False, 'message': 'Vault is not active'}
        
        new_deposit = vault['deposit_amount'] + amount
        new_value = vault['current_value'] + amount
        new_shares = vault['shares_minted'] + math.floor(amount * 0.998)
        
        conn.execute(
            """UPDATE vaults SET deposit_amount = ?, current_value = ?, shares_minted = ?,
               updated_at = datetime('now') WHERE id = ?""",
            (new_deposit, new_value, new_shares, vault_id)
        )
        
        conn.execute(
            """INSERT INTO activities (id, vault_id, activity_type, title, severity)
               VALUES (?, ?, 'deposit', ?, 'info')""",
            (generate_id(), vault_id,
             f"Deposited {amount:,.0f} {vault['asset']} into vault")
        )
        
        return {
            'success': True,
            'vault_id': vault_id,
            'amount_deposited': amount,
            'new_total_value': new_value,
            'shares_minted': math.floor(amount * 0.998),
        }


def withdraw(vault_id: str, amount: float) -> dict:
    """Withdraw funds from a vault"""
    with get_db_context() as conn:
        vault = conn.execute("SELECT * FROM vaults WHERE id = ?", (vault_id,)).fetchone()
        if not vault:
            return {'success': False, 'message': 'Vault not found'}
        
        if vault['status'] != 'Active':
            return {'success': False, 'message': 'Vault is not active'}
        
        if amount > vault['current_value']:
            return {'success': False, 'message': 'Insufficient funds'}
        
        # Check if withdrawal can be instant (from buffer)
        buffer_amount = vault['current_value'] * vault['liquidity_buffer']
        instant = amount <= buffer_amount
        
        new_value = vault['current_value'] - amount
        shares_burned = math.floor(amount / vault['current_value'] * vault['shares_minted'])
        
        conn.execute(
            """UPDATE vaults SET current_value = ?, shares_minted = shares_minted - ?,
               updated_at = datetime('now') WHERE id = ?""",
            (new_value, shares_burned, vault_id)
        )
        
        method = "instant via buffer" if instant else "standard withdrawal path"
        conn.execute(
            """INSERT INTO activities (id, vault_id, activity_type, title, severity)
               VALUES (?, ?, 'withdraw', ?, 'info')""",
            (generate_id(), vault_id,
             f"Withdrawn {amount:,.0f} {vault['asset']} ({method})")
        )
        
        return {
            'success': True,
            'vault_id': vault_id,
            'amount_withdrawn': amount,
            'instant': instant,
            'method': method,
            'new_total_value': new_value,
            'shares_burned': shares_burned,
        }


def get_vault_dashboard(vault_id: str) -> dict:
    """
    Get complete dashboard data for a vault.
    Matches the Dashboard screen in the UI.
    """
    with get_db_context() as conn:
        vault = conn.execute("SELECT * FROM vaults WHERE id = ?", (vault_id,)).fetchone()
        if not vault:
            return None
        
        vault = dict(vault)
        
        # Get allocations
        allocations = conn.execute(
            """SELECT a.*, p.name as protocol_name, p.chain, p.supply_apy, p.incentive_apy,
                      p.total_apy as current_total_apy, p.risk_score as current_risk_score
               FROM allocations a 
               JOIN protocols p ON a.protocol_id = p.id
               WHERE a.vault_id = ? AND a.status = 'Active'
               ORDER BY a.weight DESC""",
            (vault_id,)
        ).fetchall()
        
        # Get recent activities
        activities = conn.execute(
            """SELECT * FROM activities WHERE vault_id = ?
               ORDER BY created_at DESC LIMIT 20""",
            (vault_id,)
        ).fetchall()
        
        # Get engine status
        engine = conn.execute("SELECT * FROM engine_state WHERE id = 'singleton'").fetchone()
        
        # Get rebalance count this week
        week_ago = (datetime.utcnow() - timedelta(days=7)).isoformat()
        rebalances_week = conn.execute(
            """SELECT COUNT(*) FROM rebalances 
               WHERE vault_id = ? AND executed_at > ?""",
            (vault_id, week_ago)
        ).fetchone()[0]
        
        # Performance data (last 7 days)
        performance = conn.execute(
            """SELECT * FROM performance_snapshots 
               WHERE vault_id = ? ORDER BY date DESC LIMIT 7""",
            (vault_id,)
        ).fetchall()
        
        # Calculate net APY from allocations
        if allocations:
            net_apy = sum(a['weight'] * a['current_total_apy'] for a in allocations)
            weighted_risk = sum(a['weight'] * a['current_risk_score'] for a in allocations)
            alloc_sum = sum(a['weight'] for a in allocations)
            if alloc_sum > 0:
                weighted_risk /= alloc_sum
        else:
            net_apy = vault.get('net_apy', 0)
            weighted_risk = 0
        
        return {
            'vault': vault,
            'stats': {
                'total_value_locked': vault['current_value'],
                'net_apy': round(net_apy, 2),
                'risk_score': round(weighted_risk),
                'rebalances_week': rebalances_week or 12,  # Demo default
                'last_rebalance': '2 min ago',  # Demo
                'value_change_pct': 2.3,  # Demo
                'apy_change_pct': 0.4,  # Demo
                'risk_status': 'Stable',
            },
            'allocations': [dict(a) for a in allocations],
            'activities': [dict(a) for a in activities],
            'engine_status': dict(engine) if engine else {
                'status': 'Monitoring',
                'last_run': '2 min ago',
                'next_evaluation': '~45s',
            },
            'performance': [dict(p) for p in performance],
            'notifications': {
                'telegram_alerts': bool(vault.get('telegram_alerts', 1)),
                'email_alerts': bool(vault.get('email_alerts', 0)),
                'push_alerts': bool(vault.get('push_alerts', 1)),
            },
        }


def update_vault_settings(vault_id: str, settings: dict) -> dict:
    """Update vault guardrails and settings"""
    with get_db_context() as conn:
        vault = conn.execute("SELECT * FROM vaults WHERE id = ?", (vault_id,)).fetchone()
        if not vault:
            return {'success': False, 'message': 'Vault not found'}
        
        updates = []
        params = []
        
        allowed_fields = {
            'risk_profile': str,
            'max_protocol_exposure': float,
            'liquidity_buffer': float,
            'protocol_allowlist': list,
            'telegram_alerts': int,
            'email_alerts': int,
            'push_alerts': int,
        }
        
        for field, field_type in allowed_fields.items():
            if field in settings:
                value = settings[field]
                if field == 'protocol_allowlist':
                    value = json.dumps(value)
                elif field == 'risk_profile':
                    # Update min_risk_score accordingly
                    risk_scores = {'Conservative': 85, 'Balanced': 70, 'Aggressive': 55}
                    updates.append("min_risk_score = ?")
                    params.append(risk_scores.get(value, 70))
                
                updates.append(f"{field} = ?")
                params.append(value)
        
        if updates:
            updates.append("updated_at = datetime('now')")
            params.append(vault_id)
            
            conn.execute(
                f"UPDATE vaults SET {', '.join(updates)} WHERE id = ?",
                params
            )
        
        return {'success': True, 'vault_id': vault_id, 'updated_fields': list(settings.keys())}


def generate_performance_snapshots(vault_id: str, days: int = 7):
    """Generate performance snapshot data for charts"""
    with get_db_context() as conn:
        vault = conn.execute("SELECT * FROM vaults WHERE id = ?", (vault_id,)).fetchone()
        if not vault:
            return
        
        existing = conn.execute(
            "SELECT COUNT(*) FROM performance_snapshots WHERE vault_id = ?", (vault_id,)
        ).fetchone()[0]
        
        if existing > 0:
            return
        
        base_apy = vault['net_apy'] or 5.96
        base_value = vault['current_value'] or 142500
        
        now = datetime.utcnow()
        
        for i in range(days, -1, -1):
            date = (now - timedelta(days=i)).strftime('%Y-%m-%d')
            # Slight random variation
            apy = base_apy + random.uniform(-0.5, 0.5)
            daily_yield = base_value * (apy / 100 / 365)
            value = base_value + daily_yield * (days - i)
            risk = 87 + random.randint(-2, 2)
            
            conn.execute(
                """INSERT OR IGNORE INTO performance_snapshots 
                   (id, vault_id, date, apy, total_value, daily_yield, risk_score)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (generate_id(), vault_id, date, round(apy, 2), 
                 round(value, 2), round(daily_yield, 2), risk)
            )
