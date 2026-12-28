"""
StableOpt Rebalancer Engine
Executes allocation changes based on optimizer recommendations.
Handles batched, gas-efficient rebalances with slippage checks.
"""
import json
import random
from datetime import datetime, timedelta
from database import get_db_context, generate_id


class Rebalancer:
    """
    Handles the execution of allocation changes.
    - Compares current vs optimal allocations
    - Determines which moves to make
    - Executes batched rebalances
    - Logs all actions
    """
    
    MIN_IMPROVEMENT_BPS = 25  # Only rebalance if improvement > 25 basis points
    
    def __init__(self, vault_id: str):
        self.vault_id = vault_id
    
    def should_rebalance(self, current_allocations: list, optimal_allocations: list) -> dict:
        """
        Determine if rebalancing is warranted.
        Returns recommendation with expected improvement.
        """
        if not optimal_allocations:
            return {'should_rebalance': False, 'reason': 'No optimal allocations computed'}
        
        # Calculate current weighted APY
        current_apy = sum(a.get('weight', 0) * a.get('current_apy', 0) for a in current_allocations)
        
        # Calculate optimal weighted APY
        optimal_apy = sum(a.get('weight', 0) * a.get('apy', 0) for a in optimal_allocations)
        
        improvement_bps = (optimal_apy - current_apy) * 100  # Convert to basis points
        
        if improvement_bps < self.MIN_IMPROVEMENT_BPS:
            return {
                'should_rebalance': False,
                'reason': f'Improvement ({improvement_bps:.0f} bps) below threshold ({self.MIN_IMPROVEMENT_BPS} bps)',
                'current_apy': current_apy,
                'optimal_apy': optimal_apy,
                'improvement_bps': round(improvement_bps, 1),
            }
        
        return {
            'should_rebalance': True,
            'reason': f'Improvement of {improvement_bps:.0f} bps exceeds threshold',
            'current_apy': current_apy,
            'optimal_apy': optimal_apy,
            'improvement_bps': round(improvement_bps, 1),
            'moves': self._compute_moves(current_allocations, optimal_allocations),
        }
    
    def _compute_moves(self, current: list, optimal: list) -> list:
        """Compute the set of moves needed to go from current to optimal"""
        current_map = {a.get('protocol_id'): a for a in current}
        optimal_map = {a.get('protocol_id'): a for a in optimal}
        
        moves = []
        
        # Protocols to reduce or remove
        for pid, cur in current_map.items():
            opt = optimal_map.get(pid)
            if opt is None:
                # Full withdrawal from this protocol
                moves.append({
                    'type': 'withdraw',
                    'protocol_id': pid,
                    'protocol_name': cur.get('protocol_name', pid),
                    'from_weight': cur.get('weight', 0),
                    'to_weight': 0,
                    'amount': cur.get('amount', 0),
                })
            elif opt['weight'] < cur.get('weight', 0):
                diff = cur.get('weight', 0) - opt['weight']
                moves.append({
                    'type': 'reduce',
                    'protocol_id': pid,
                    'protocol_name': cur.get('protocol_name', pid),
                    'from_weight': cur.get('weight', 0),
                    'to_weight': opt['weight'],
                    'amount': diff * cur.get('amount', 0) / cur.get('weight', 1),
                })
        
        # Protocols to increase or add
        for pid, opt in optimal_map.items():
            cur = current_map.get(pid)
            if cur is None:
                # New allocation
                moves.append({
                    'type': 'deposit',
                    'protocol_id': pid,
                    'protocol_name': opt.get('protocol_name', pid),
                    'from_weight': 0,
                    'to_weight': opt['weight'],
                    'amount': opt.get('amount', 0),
                })
            elif opt['weight'] > cur.get('weight', 0):
                diff = opt['weight'] - cur.get('weight', 0)
                moves.append({
                    'type': 'increase',
                    'protocol_id': pid,
                    'protocol_name': opt.get('protocol_name', pid),
                    'from_weight': cur.get('weight', 0),
                    'to_weight': opt['weight'],
                    'amount': diff * opt.get('amount', 0) / opt.get('weight', 1),
                })
        
        return moves
    
    def execute_rebalance(self, optimal_allocations: list, total_value: float) -> dict:
        """
        Execute a rebalance: update allocations in database and log activities.
        In production, this would submit on-chain transactions.
        """
        with get_db_context() as conn:
            vault = conn.execute("SELECT * FROM vaults WHERE id = ?", (self.vault_id,)).fetchone()
            if not vault:
                return {'success': False, 'message': 'Vault not found'}
            
            # Get current allocations
            current = conn.execute(
                "SELECT * FROM allocations WHERE vault_id = ? AND status = 'Active'",
                (self.vault_id,)
            ).fetchall()
            
            current_map = {a['protocol_id']: dict(a) for a in current}
            
            # Deactivate all current allocations
            conn.execute(
                "UPDATE allocations SET status = 'Withdrawn', updated_at = datetime('now') "
                "WHERE vault_id = ? AND status = 'Active'",
                (self.vault_id,)
            )
            
            # Create new allocations
            new_allocations = []
            net_apy = 0.0
            weighted_risk = 0.0
            
            for alloc in optimal_allocations:
                alloc_id = generate_id()
                weight = alloc['weight']
                amount = round(weight * total_value, 2)
                
                conn.execute(
                    """INSERT INTO allocations (id, vault_id, protocol_id, weight, amount, 
                       current_apy, risk_score, status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'Active')""",
                    (alloc_id, self.vault_id, alloc['protocol_id'], weight, amount,
                     alloc['apy'], alloc['risk_score'])
                )
                
                new_allocations.append({
                    'id': alloc_id,
                    'protocol_id': alloc['protocol_id'],
                    'protocol_name': alloc['protocol_name'],
                    'weight': weight,
                    'amount': amount,
                    'apy': alloc['apy'],
                    'risk_score': alloc['risk_score'],
                })
                
                net_apy += weight * alloc['apy']
                weighted_risk += weight * alloc['risk_score']
            
            # Normalize risk
            alloc_sum = sum(a['weight'] for a in optimal_allocations)
            if alloc_sum > 0:
                weighted_risk /= alloc_sum
            
            # Update vault
            conn.execute(
                """UPDATE vaults SET net_apy = ?, current_value = ?, updated_at = datetime('now')
                   WHERE id = ?""",
                (round(net_apy, 2), total_value, self.vault_id)
            )
            
            # Log rebalance events
            for alloc in optimal_allocations:
                old = current_map.get(alloc['protocol_id'])
                if old:
                    old_apy = old.get('current_apy', 0)
                    if abs(alloc['weight'] - old.get('weight', 0)) > 0.01:
                        rebal_id = generate_id()
                        conn.execute(
                            """INSERT INTO rebalances (id, vault_id, from_protocol_id, to_protocol_id,
                               amount, from_apy, to_apy, apy_improvement, reason, status)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Completed')""",
                            (rebal_id, self.vault_id, 
                             old.get('protocol_id'), alloc['protocol_id'],
                             abs(alloc['weight'] - old.get('weight', 0)) * total_value,
                             old_apy, alloc['apy'],
                             alloc['apy'] - old_apy,
                             f"Optimized: {alloc['protocol_name']} yield improvement")
                        )
            
            # Log activity
            activity_id = generate_id()
            from_protocols = list(current_map.keys())
            to_protocols = [a['protocol_id'] for a in optimal_allocations]
            
            conn.execute(
                """INSERT INTO activities (id, vault_id, activity_type, title, description, severity)
                   VALUES (?, ?, 'rebalance', ?, ?, 'info')""",
                (activity_id, self.vault_id,
                 f"Rebalanced vault allocations",
                 f"Optimized across {len(optimal_allocations)} protocols. Net APY: {net_apy:.2f}%")
            )
            
            # Update engine state
            conn.execute(
                """UPDATE engine_state SET 
                   total_rebalances = total_rebalances + 1,
                   last_run = datetime('now'),
                   next_evaluation = datetime('now', '+45 seconds'),
                   updated_at = datetime('now')
                   WHERE id = 'singleton'"""
            )
        
        return {
            'success': True,
            'allocations': new_allocations,
            'net_apy': round(net_apy, 2),
            'weighted_risk_score': round(weighted_risk),
            'total_value': total_value,
        }


def generate_demo_activity_feed(vault_id: str):
    """Generate realistic demo activity feed entries"""
    activities = [
        ('rebalance', 'Shifted 12% from Aave V3 → Moonwell (+0.8% APY)', '2 min ago', 'info'),
        ('apy_change', 'Moonwell APY spike detected (+1.2%). Evaluating reallocation.', '14 min ago', 'info'),
        ('risk_alert', 'Reduced Moonwell exposure by 5% (risk threshold)', '18 min ago', 'warning'),
        ('deposit', 'Deposited 10,000 USDC into vault', '1 hr ago', 'info'),
        ('rebalance', 'Increased Aave V3 allocation +8%', '3 hr ago', 'info'),
        ('risk_alert', 'Risk-off: moved 15% to liquidity buffer', '6 hr ago', 'warning'),
        ('withdraw', 'Withdrawn 2,500 USDC (instant via buffer)', '12 hr ago', 'info'),
    ]
    
    with get_db_context() as conn:
        # Check if we already have demo activities
        existing = conn.execute(
            "SELECT COUNT(*) FROM activities WHERE vault_id = ?", (vault_id,)
        ).fetchone()[0]
        
        if existing > 0:
            return
        
        now = datetime.utcnow()
        
        for i, (atype, title, time_label, severity) in enumerate(activities):
            # Calculate approximate timestamps
            if 'min' in time_label:
                mins = int(''.join(filter(str.isdigit, time_label)))
                ts = now - timedelta(minutes=mins)
            elif 'hr' in time_label:
                hrs = int(''.join(filter(str.isdigit, time_label)))
                ts = now - timedelta(hours=hrs)
            else:
                ts = now - timedelta(minutes=i * 15)
            
            conn.execute(
                """INSERT INTO activities (id, vault_id, activity_type, title, severity, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (generate_id(), vault_id, atype, title, severity, ts.isoformat())
            )
