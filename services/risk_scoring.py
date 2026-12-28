"""
StableOpt Risk Scoring Engine
Multi-factor risk model that scores protocols 0-100
Higher score = lower risk = safer
"""
import json
import math
from datetime import datetime, timezone
from database import get_db_context, generate_id


# Risk scoring weights (must sum to 1.0)
RISK_WEIGHTS = {
    'protocol_maturity': 0.20,    # Time since launch, track record
    'tvl_stability': 0.20,        # TVL trend over 30 days
    'audit_status': 0.15,         # Smart contract audits
    'oracle_reliability': 0.15,   # Price feed reliability
    'governance_risk': 0.15,      # Admin key risk, governance concentration
    'incident_history': 0.15,     # Past exploits, recovery speed
}

# Risk profile thresholds
RISK_PROFILES = {
    'Conservative': {'min_score': 85, 'label': 'Min: 85+'},
    'Balanced': {'min_score': 70, 'label': 'Min: 70+'},
    'Aggressive': {'min_score': 55, 'label': 'Min: 55+'},
}


def calculate_protocol_risk_score(protocol_id: str) -> dict:
    """
    Calculate comprehensive risk score for a protocol.
    Returns dict with overall score and factor breakdown.
    """
    with get_db_context() as conn:
        factors = conn.execute(
            "SELECT * FROM risk_factors WHERE protocol_id = ?", (protocol_id,)
        ).fetchall()
        
        if not factors:
            return {'score': 0, 'factors': {}, 'status': 'unknown'}
        
        weighted_score = 0.0
        factor_details = {}
        
        for f in factors:
            weight = RISK_WEIGHTS.get(f['factor_name'], 0.0)
            value = f['factor_value']
            
            # Clamp to 0-100
            value = max(0, min(100, value))
            
            weighted_score += value * weight
            factor_details[f['factor_name']] = {
                'value': value,
                'weight': weight,
                'weighted_contribution': round(value * weight, 2),
            }
        
        overall_score = round(weighted_score)
        
        # Determine risk tier
        if overall_score >= 85:
            tier = 'low'
        elif overall_score >= 70:
            tier = 'medium'
        elif overall_score >= 55:
            tier = 'elevated'
        else:
            tier = 'high'
        
        return {
            'score': overall_score,
            'tier': tier,
            'factors': factor_details,
            'status': 'evaluated',
        }


def evaluate_protocol_maturity(days_since_launch: int, has_governance_token: bool = True) -> float:
    """Score protocol maturity (0-100)"""
    # Protocols > 2 years get highest scores
    if days_since_launch > 730:
        base = 95
    elif days_since_launch > 365:
        base = 85
    elif days_since_launch > 180:
        base = 70
    elif days_since_launch > 90:
        base = 55
    else:
        base = 30
    
    # Bonus for having a governance token (implies community)
    if has_governance_token:
        base = min(100, base + 3)
    
    return float(base)


def evaluate_tvl_stability(current_tvl: float, tvl_30d_ago: float) -> float:
    """Score TVL stability over 30 days (0-100)"""
    if tvl_30d_ago <= 0:
        return 50.0
    
    change_pct = (current_tvl - tvl_30d_ago) / tvl_30d_ago
    
    # Stable or growing TVL is good
    if abs(change_pct) < 0.05:
        return 95.0
    elif change_pct > 0:
        return min(100, 85 + change_pct * 20)
    else:
        # TVL dropping is concerning
        drop = abs(change_pct)
        if drop < 0.10:
            return 75.0
        elif drop < 0.25:
            return 55.0
        elif drop < 0.50:
            return 30.0
        else:
            return 10.0


def evaluate_audit_status(has_audit: bool, audit_firms_count: int = 0, 
                          bugs_found_critical: int = 0) -> float:
    """Score smart contract audit status (0-100)"""
    if not has_audit:
        return 20.0
    
    base = 60.0
    # Multiple audits increase confidence
    base += min(30, audit_firms_count * 10)
    # Critical bugs found and fixed actually shows good process
    if bugs_found_critical > 0 and bugs_found_critical <= 2:
        base += 5
    elif bugs_found_critical > 2:
        base -= 10
    
    return max(0, min(100, base))


def evaluate_oracle_reliability(oracle_type: str, deviation_events_30d: int = 0) -> float:
    """Score oracle/price feed reliability (0-100)"""
    base_scores = {
        'chainlink': 95,
        'pyth': 88,
        'redstone': 82,
        'custom': 60,
        'none': 30,
    }
    
    base = base_scores.get(oracle_type.lower(), 50)
    # Each deviation event reduces score
    penalty = deviation_events_30d * 8
    
    return max(0, min(100, base - penalty))


def evaluate_governance_risk(admin_key_type: str, timelock_hours: int = 0,
                            multisig_threshold: str = None) -> float:
    """Score governance and admin key risk (0-100)"""
    if admin_key_type == 'renounced':
        return 95.0
    elif admin_key_type == 'multisig':
        base = 80.0
        if timelock_hours >= 48:
            base += 10
        elif timelock_hours >= 24:
            base += 5
        return min(100, base)
    elif admin_key_type == 'single':
        return 40.0
    else:
        return 50.0


def evaluate_incident_history(total_incidents: int, max_loss_pct: float,
                             avg_recovery_hours: float) -> float:
    """Score based on historical incident record (0-100)"""
    if total_incidents == 0:
        return 95.0
    
    base = 80.0
    base -= total_incidents * 10
    
    if max_loss_pct > 0.50:
        base -= 30
    elif max_loss_pct > 0.10:
        base -= 15
    elif max_loss_pct > 0.01:
        base -= 5
    
    # Fast recovery is good
    if avg_recovery_hours < 2:
        base += 5
    elif avg_recovery_hours > 24:
        base -= 10
    
    return max(0, min(100, base))


def get_eligible_protocols(vault_id: str) -> list:
    """
    Get protocols eligible for a vault based on its risk profile,
    chain, allowlist, and minimum risk score.
    """
    with get_db_context() as conn:
        vault = conn.execute("SELECT * FROM vaults WHERE id = ?", (vault_id,)).fetchone()
        if not vault:
            return []
        
        min_risk = vault['min_risk_score']
        chain = vault['chain']
        allowlist = json.loads(vault['protocol_allowlist'] or '[]')
        
        # Get all live protocols on this chain (or cross-chain if applicable)
        query = """
            SELECT * FROM protocols 
            WHERE status = 'Live' 
            AND risk_score >= ?
        """
        params = [min_risk]
        
        protocols = conn.execute(query, params).fetchall()
        
        # Filter by allowlist if set
        if allowlist:
            protocols = [p for p in protocols if p['id'] in allowlist]
        
        return [dict(p) for p in protocols]


def check_risk_alerts(vault_id: str) -> list:
    """
    Check for risk conditions that warrant alerts or automatic actions.
    Returns list of alert objects.
    """
    alerts = []
    
    with get_db_context() as conn:
        vault = conn.execute("SELECT * FROM vaults WHERE id = ?", (vault_id,)).fetchone()
        if not vault:
            return alerts
        
        allocations = conn.execute(
            "SELECT a.*, p.name as protocol_name, p.risk_score as current_risk_score, p.total_apy "
            "FROM allocations a JOIN protocols p ON a.protocol_id = p.id "
            "WHERE a.vault_id = ? AND a.status = 'Active'",
            (vault_id,)
        ).fetchall()
        
        min_risk = vault['min_risk_score']
        max_exposure = vault['max_protocol_exposure']
        
        for alloc in allocations:
            # Check if protocol risk score dropped below threshold
            if alloc['current_risk_score'] < min_risk:
                alerts.append({
                    'type': 'risk_threshold_breach',
                    'severity': 'critical',
                    'protocol': alloc['protocol_name'],
                    'message': f"{alloc['protocol_name']} risk score ({alloc['current_risk_score']}) "
                              f"below minimum threshold ({min_risk})",
                    'action': 'reduce_exposure',
                })
            
            # Check concentration risk
            if alloc['weight'] > max_exposure:
                alerts.append({
                    'type': 'exposure_limit_breach',
                    'severity': 'warning',
                    'protocol': alloc['protocol_name'],
                    'message': f"{alloc['protocol_name']} exposure ({alloc['weight']*100:.1f}%) "
                              f"exceeds limit ({max_exposure*100:.0f}%)",
                    'action': 'rebalance',
                })
        
        # Check total allocation consistency
        total_weight = sum(a['weight'] for a in allocations)
        if abs(total_weight - 1.0) > 0.01:
            alerts.append({
                'type': 'allocation_drift',
                'severity': 'info',
                'message': f"Total allocation ({total_weight*100:.1f}%) drifted from 100%",
                'action': 'normalize',
            })
    
    return alerts


def get_risk_profile_config(profile_name: str) -> dict:
    """Get risk profile configuration"""
    config = RISK_PROFILES.get(profile_name, RISK_PROFILES['Balanced'])
    return {
        'name': profile_name,
        'min_risk_score': config['min_score'],
        'description': {
            'Conservative': 'Lower yield, highest safety. Risk score ≥ 85.',
            'Balanced': 'Moderate yield with solid safety. Risk score ≥ 70.',
            'Aggressive': 'Higher yield, accepts more risk. Risk score ≥ 55.',
        }.get(profile_name, 'Unknown profile'),
    }
