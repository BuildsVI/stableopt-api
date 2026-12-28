"""
StableOpt API - Autonomous Yield Optimization for Stablecoins
Complete Flask REST API matching the Lovable UI.
 
Routes:
  /api/v1/protocols     - Protocol data & coverage
  /api/v1/vaults        - Vault CRUD & management
  /api/v1/engine        - Optimization engine status & triggers
  /api/v1/dashboard     - Dashboard data & performance
  /api/v1/risk          - Risk framework & scoring
  /api/v1/stats         - Platform-wide statistics
"""
 
import os
import sys
import json
import traceback
from datetime import datetime, timedelta
from functools import wraps
 
from flask import Flask, request, jsonify, g
 
# Ensure project root is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
 
from database import init_db, get_db, get_db_context, generate_id
from services.risk_scoring import (
    calculate_protocol_risk_score, get_eligible_protocols,
    check_risk_alerts, get_risk_profile_config, RISK_PROFILES, RISK_WEIGHTS
)
from services.optimizer import YieldOptimizer, run_optimization_for_vault, simulate_performance
from services.rebalancer import Rebalancer, generate_demo_activity_feed
from services.vault_manager import (
    create_vault, get_vault, list_vaults, deposit, withdraw,
    get_vault_dashboard, update_vault_settings, generate_performance_snapshots
)
 
# ============================================
# App Setup
# ============================================
 
app = Flask(__name__)
app.config['JSON_SORT_KEYS'] = False
 
 
# Manual CORS middleware (no flask-cors available)
@app.after_request
def add_cors_headers(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Methods'] = 'GET, POST, PUT, PATCH, DELETE, OPTIONS'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Authorization, X-Requested-With'
    response.headers['Access-Control-Max-Age'] = '3600'
    return response
 
 
@app.before_request
def handle_options():
    if request.method == 'OPTIONS':
        return '', 204
 
 
# Error handler
@app.errorhandler(Exception)
def handle_error(e):
    traceback.print_exc()
    return jsonify({
        'error': str(e),
        'type': type(e).__name__,
    }), 500
 
 
@app.errorhandler(404)
def not_found(e):
    return jsonify({'error': 'Not found'}), 404
 
 
@app.errorhandler(400)
def bad_request(e):
    return jsonify({'error': str(e)}), 400
 
 
# Register authentication routes
from services.auth import register_auth_routes
register_auth_routes(app)
 
 
# ============================================
# Health & Info
# ============================================
 
@app.route('/')
def index():
    return jsonify({
        'name': 'StableOpt API',
        'version': '1.0.0',
        'description': 'Autonomous Yield Optimization for Stablecoins',
        'docs': '/api/v1',
        'status': 'operational',
    })
 
 
@app.route('/api/v1')
def api_info():
    return jsonify({
        'version': 'v1',
        'endpoints': {
            'protocols': '/api/v1/protocols',
            'vaults': '/api/v1/vaults',
            'engine': '/api/v1/engine',
            'dashboard': '/api/v1/dashboard/<vault_id>',
            'risk': '/api/v1/risk',
            'stats': '/api/v1/stats',
            'coverage': '/api/v1/coverage',
            'optimize': '/api/v1/optimize/<vault_id>',
            'rebalance': '/api/v1/rebalance/<vault_id>',
            'simulate': '/api/v1/simulate',
        }
    })
 
 
@app.route('/health')
def health():
    return jsonify({'status': 'healthy', 'timestamp': datetime.utcnow().isoformat()})
 
 
# ============================================
# PROTOCOLS - Coverage & Data
# ============================================
 
@app.route('/api/v1/protocols', methods=['GET'])
def get_protocols():
    """
    List all monitored protocols with filtering.
    Query params: status, chain, type, min_risk_score
    """
    with get_db_context() as conn:
        query = "SELECT * FROM protocols WHERE 1=1"
        params = []
        
        status = request.args.get('status')
        if status and status != 'All':
            query += " AND status = ?"
            params.append(status)
        
        chain = request.args.get('chain')
        if chain and chain != 'All':
            query += " AND chain = ?"
            params.append(chain)
        
        ptype = request.args.get('type')
        if ptype and ptype != 'All':
            query += " AND protocol_type = ?"
            params.append(ptype)
        
        min_risk = request.args.get('min_risk_score')
        if min_risk:
            query += " AND risk_score >= ?"
            params.append(int(min_risk))
        
        query += " ORDER BY total_apy DESC"
        
        protocols = conn.execute(query, params).fetchall()
        
        result = []
        for p in protocols:
            pd = dict(p)
            pd['risk_factors'] = json.loads(pd.get('risk_factors', '{}'))
            # Format TVL and liquidity for display
            pd['tvl_formatted'] = _format_currency(pd['tvl'])
            pd['liquidity_formatted'] = _format_currency(pd['liquidity'])
            result.append(pd)
        
        return jsonify({
            'protocols': result,
            'count': len(result),
            'filters': {
                'status': status or 'All',
                'chain': chain or 'All',
                'type': ptype or 'All',
            }
        })
 
 
@app.route('/api/v1/protocols/<protocol_id>', methods=['GET'])
def get_protocol(protocol_id):
    """Get detailed protocol information with risk breakdown"""
    with get_db_context() as conn:
        protocol = conn.execute(
            "SELECT * FROM protocols WHERE id = ?", (protocol_id,)
        ).fetchone()
        
        if not protocol:
            return jsonify({'error': 'Protocol not found'}), 404
        
        pd = dict(protocol)
        pd['risk_factors'] = json.loads(pd.get('risk_factors', '{}'))
        pd['risk_breakdown'] = calculate_protocol_risk_score(protocol_id)
        pd['tvl_formatted'] = _format_currency(pd['tvl'])
        
        return jsonify(pd)
 
 
@app.route('/api/v1/protocols/<protocol_id>/risk', methods=['GET'])
def get_protocol_risk(protocol_id):
    """Get detailed risk scoring for a protocol"""
    risk = calculate_protocol_risk_score(protocol_id)
    if risk['score'] == 0:
        return jsonify({'error': 'Protocol not found or not scored'}), 404
    return jsonify(risk)
 
 
# ============================================
# COVERAGE - Protocol Coverage Table
# ============================================
 
@app.route('/api/v1/coverage', methods=['GET'])
def get_coverage():
    """
    Get protocol coverage table - matches the Coverage page in UI.
    Returns all protocols with APY, risk scores, liquidity, status.
    """
    with get_db_context() as conn:
        protocols = conn.execute(
            "SELECT * FROM protocols ORDER BY status ASC, total_apy DESC"
        ).fetchall()
        
        coverage = []
        for p in protocols:
            coverage.append({
                'protocol': p['name'],
                'chain': p['chain'],
                'type': p['protocol_type'],
                'supply_apy': f"{p['supply_apy']}%",
                'incentives': f"+{p['incentive_apy']}%",
                'total_apy': f"{p['total_apy']}%",
                'risk_score': p['risk_score'],
                'liquidity': _format_currency(p['liquidity']),
                'status': p['status'],
                'id': p['id'],
                # Raw values for sorting
                '_supply_apy': p['supply_apy'],
                '_incentive_apy': p['incentive_apy'],
                '_total_apy': p['total_apy'],
                '_liquidity': p['liquidity'],
            })
        
        # Summary stats
        live_count = sum(1 for p in protocols if p['status'] == 'Live')
        chains = list(set(p['chain'] for p in protocols))
        
        return jsonify({
            'coverage': coverage,
            'summary': {
                'total_protocols': len(protocols),
                'live': live_count,
                'planned': len(protocols) - live_count,
                'chains': chains,
                'avg_apy': round(sum(p['total_apy'] for p in protocols) / max(len(protocols), 1), 2),
            }
        })
 
 
# ============================================
# VAULTS - Create & Manage
# ============================================
 
@app.route('/api/v1/vaults', methods=['GET'])
def get_vaults():
    """List all vaults"""
    user_address = request.args.get('user_address')
    vaults = list_vaults(user_address)
    return jsonify({'vaults': vaults, 'count': len(vaults)})
 
 
@app.route('/api/v1/vaults', methods=['POST'])
def create_vault_route():
    """
    Create a new vault - implements the 4-step wizard.
    Required fields:
      - asset: USDC, USDT, DAI
      - chain: Base, Ethereum, Arbitrum
      - risk_profile: Conservative, Balanced, Aggressive
      - deposit_amount: number
    Optional:
      - max_protocol_exposure: 0.20-0.80 (default 0.50)
      - liquidity_buffer: 0.02-0.20 (default 0.05)
      - protocol_allowlist: list of protocol IDs
    """
    data = request.get_json()
    if not data:
        return jsonify({'error': 'Request body required'}), 400
    
    # Validation
    errors = []
    
    asset = data.get('asset', 'USDC')
    if asset not in ['USDC', 'USDT', 'DAI', 'FRAX', 'TUSD', 'USDP']:
        errors.append(f"Invalid asset: {asset}")
    
    chain = data.get('chain', 'Base')
    if chain not in ['Base', 'Ethereum', 'Arbitrum']:
        errors.append(f"Invalid chain: {chain}")
    
    risk_profile = data.get('risk_profile', 'Balanced')
    if risk_profile not in ['Conservative', 'Balanced', 'Aggressive']:
        errors.append(f"Invalid risk profile: {risk_profile}")
    
    deposit_amount = data.get('deposit_amount', 0)
    try:
        deposit_amount = float(deposit_amount)
        if deposit_amount < 0:
            errors.append("Deposit amount must be non-negative")
    except (ValueError, TypeError):
        errors.append("Invalid deposit amount")
    
    max_exposure = float(data.get('max_protocol_exposure', 0.50))
    if max_exposure < 0.20 or max_exposure > 0.80:
        errors.append("Max protocol exposure must be between 20% and 80%")
    
    liquidity_buffer = float(data.get('liquidity_buffer', 0.05))
    if liquidity_buffer < 0.02 or liquidity_buffer > 0.20:
        errors.append("Liquidity buffer must be between 2% and 20%")
    
    if errors:
        return jsonify({'error': 'Validation failed', 'details': errors}), 400
    
    result = create_vault(data)
    
    return jsonify(result), 201
 
 
@app.route('/api/v1/vaults/<vault_id>', methods=['GET'])
def get_vault_route(vault_id):
    """Get vault details"""
    vault = get_vault(vault_id)
    if not vault:
        return jsonify({'error': 'Vault not found'}), 404
    return jsonify(vault)
 
 
@app.route('/api/v1/vaults/<vault_id>', methods=['PATCH'])
def update_vault_route(vault_id):
    """Update vault settings"""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'Request body required'}), 400
    
    result = update_vault_settings(vault_id, data)
    if not result.get('success'):
        return jsonify(result), 404
    return jsonify(result)
 
 
@app.route('/api/v1/vaults/<vault_id>/deposit', methods=['POST'])
def deposit_route(vault_id):
    """Deposit more funds into a vault"""
    data = request.get_json()
    amount = float(data.get('amount', 0))
    if amount <= 0:
        return jsonify({'error': 'Amount must be positive'}), 400
    
    result = deposit(vault_id, amount)
    if not result.get('success'):
        return jsonify(result), 400
    return jsonify(result)
 
 
@app.route('/api/v1/vaults/<vault_id>/withdraw', methods=['POST'])
def withdraw_route(vault_id):
    """Withdraw funds from a vault"""
    data = request.get_json()
    amount = float(data.get('amount', 0))
    if amount <= 0:
        return jsonify({'error': 'Amount must be positive'}), 400
    
    result = withdraw(vault_id, amount)
    if not result.get('success'):
        return jsonify(result), 400
    return jsonify(result)
 
 
# ============================================
# DASHBOARD - Vault Performance & Monitoring
# ============================================
 
@app.route('/api/v1/dashboard/<vault_id>', methods=['GET'])
def dashboard(vault_id):
    """
    Get complete dashboard data for a vault.
    Returns: stats, allocations, positions, activity feed, engine status,
    performance chart data, notifications, and allocation explanations.
    """
    # Ensure demo data exists
    generate_demo_activity_feed(vault_id)
    generate_performance_snapshots(vault_id)
    
    dashboard_data = get_vault_dashboard(vault_id)
    if not dashboard_data:
        return jsonify({'error': 'Vault not found'}), 404
    
    # Add allocation explanations
    if dashboard_data.get('allocations'):
        vault = dashboard_data['vault']
        optimizer = YieldOptimizer(
            vault,
            []  # We just need it for explain
        )
        optimizer.max_exposure = vault.get('max_protocol_exposure', 0.50)
        optimizer.liquidity_buffer = vault.get('liquidity_buffer', 0.05)
        
        alloc_data = []
        for a in dashboard_data['allocations']:
            alloc_data.append({
                'protocol_name': a.get('protocol_name', ''),
                'weight': a.get('weight', 0),
                'apy': a.get('current_total_apy', a.get('current_apy', 0)),
                'risk_score': a.get('current_risk_score', a.get('risk_score', 0)),
                'incentive_apy': a.get('incentive_apy', 0),
            })
        
        dashboard_data['explanations'] = optimizer.explain_allocation(alloc_data)
    
    # Format positions table (matches UI)
    positions = []
    for a in dashboard_data.get('allocations', []):
        positions.append({
            'protocol': a.get('protocol_name', ''),
            'weight': f"{a.get('weight', 0)*100:.1f}%",
            'total_apy': f"{a.get('current_total_apy', a.get('current_apy', 0)):.2f}%",
            'risk_score': a.get('current_risk_score', a.get('risk_score', 0)),
            'status': a.get('status', 'Active'),
            'protocol_id': a.get('protocol_id', ''),
            '_weight': a.get('weight', 0),
            '_apy': a.get('current_total_apy', a.get('current_apy', 0)),
        })
    
    dashboard_data['positions'] = positions
    
    return jsonify(dashboard_data)
 
 
@app.route('/api/v1/dashboard/<vault_id>/performance', methods=['GET'])
def dashboard_performance(vault_id):
    """Get performance chart data"""
    period = request.args.get('period', '7D')  # 7D or 30D
    
    days = 7 if period == '7D' else 30
    
    with get_db_context() as conn:
        snapshots = conn.execute(
            """SELECT * FROM performance_snapshots 
               WHERE vault_id = ? ORDER BY date DESC LIMIT ?""",
            (vault_id, days)
        ).fetchall()
        
        if not snapshots:
            generate_performance_snapshots(vault_id, days)
            snapshots = conn.execute(
                """SELECT * FROM performance_snapshots 
                   WHERE vault_id = ? ORDER BY date DESC LIMIT ?""",
                (vault_id, days)
            ).fetchall()
        
        return jsonify({
            'period': period,
            'data': [dict(s) for s in snapshots],
        })
 
 
@app.route('/api/v1/dashboard/<vault_id>/activity', methods=['GET'])
def dashboard_activity(vault_id):
    """Get activity feed for a vault"""
    limit = int(request.args.get('limit', 20))
    
    with get_db_context() as conn:
        activities = conn.execute(
            """SELECT * FROM activities WHERE vault_id = ?
               ORDER BY created_at DESC LIMIT ?""",
            (vault_id, limit)
        ).fetchall()
        
        result = []
        for a in activities:
            ad = dict(a)
            ad['metadata'] = json.loads(ad.get('metadata', '{}'))
            ad['time_ago'] = _time_ago(ad['created_at'])
            result.append(ad)
        
        return jsonify({'activities': result, 'count': len(result)})
 
 
# ============================================
# ENGINE - Optimization Engine
# ============================================
 
@app.route('/api/v1/engine', methods=['GET'])
def engine_status():
    """Get engine status - matches Engine page in UI"""
    with get_db_context() as conn:
        engine = conn.execute("SELECT * FROM engine_state WHERE id = 'singleton'").fetchone()
        
        if not engine:
            return jsonify({'error': 'Engine not initialized'}), 500
        
        return jsonify({
            'status': engine['status'],
            'last_run': engine['last_run'],
            'next_evaluation': '~45s',
            'total_evaluations': engine['total_evaluations'],
            'total_rebalances': engine['total_rebalances'],
            'strategies_evaluated': engine['strategies_evaluated'],
            'modules': {
                'data_ingestion': {
                    'name': 'Data Ingestion',
                    'description': 'Continuously pulls APY rates, liquidity depths, TVL, and risk indicators from on-chain and off-chain sources.',
                    'features': ['Multi-source aggregation', 'Sub-minute refresh', 'Anomaly detection', 'Historical tracking'],
                    'status': 'Active',
                },
                'risk_scoring': {
                    'name': 'Risk Scoring',
                    'description': 'Multi-factor risk model evaluates protocol safety, audit status, TVL stability, and governance risk.',
                    'features': ['Composite score (0-100)', 'Continuous re-evaluation', 'Oracle monitoring', 'Anomaly detection'],
                    'status': 'Active',
                },
                'optimizer': {
                    'name': 'Optimizer',
                    'description': 'Constrained optimization engine maximizes yield subject to user risk profiles, exposure caps, and liquidity requirements.',
                    'features': ['Convex optimization', 'User constraints', 'Multi-chain allocation', 'Scenario analysis'],
                    'status': 'Active',
                },
                'execution': {
                    'name': 'Execution',
                    'description': 'Translates optimal allocations into on-chain transactions. Batches for gas efficiency and validates before submission.',
                    'features': ['Gas-optimized batching', 'Slippage protection', 'Transaction simulation', 'MEV mitigation'],
                    'status': 'Active',
                },
            },
            'signals_tracked': [
                'Interest rates & utilization ratios',
                'TVL changes & liquidity depth',
                'Incentive emissions & schedules',
                'Protocol governance actions',
                'Oracle deviations & anomalies',
            ],
            'transparency': [
                'Guardrails enforced every allocation cycle',
                'Automatic exposure reductions on alerts',
                'No manual chasing required',
                'Every action logged in dashboard',
            ],
        })
 
 
@app.route('/api/v1/engine/scan', methods=['POST'])
def engine_scan():
    """Trigger a manual market scan"""
    with get_db_context() as conn:
        conn.execute(
            """UPDATE engine_state SET status = 'Scanning', 
               last_run = datetime('now'), 
               total_evaluations = total_evaluations + 1,
               updated_at = datetime('now')
               WHERE id = 'singleton'"""
        )
        
        # Simulate rate changes
        protocols = conn.execute("SELECT * FROM protocols WHERE status = 'Live'").fetchall()
        import random
        for p in protocols:
            # Small random APY fluctuation
            new_supply = max(0.1, p['supply_apy'] + random.uniform(-0.3, 0.3))
            new_incentive = max(0, p['incentive_apy'] + random.uniform(-0.1, 0.1))
            new_total = round(new_supply + new_incentive, 2)
            
            conn.execute(
                """UPDATE protocols SET supply_apy = ?, incentive_apy = ?, 
                   total_apy = ?, last_updated = datetime('now')
                   WHERE id = ?""",
                (round(new_supply, 2), round(new_incentive, 2), new_total, p['id'])
            )
        
        # Back to monitoring
        conn.execute(
            """UPDATE engine_state SET status = 'Monitoring',
               next_evaluation = datetime('now', '+45 seconds'),
               strategies_evaluated = strategies_evaluated + 150,
               updated_at = datetime('now')
               WHERE id = 'singleton'"""
        )
    
    return jsonify({
        'status': 'scan_complete',
        'protocols_updated': len(protocols) if 'protocols' in dir() else 0,
        'message': 'Market data refreshed. Rates updated.',
    })
 
 
# ============================================
# OPTIMIZE - Run Optimization
# ============================================
 
@app.route('/api/v1/optimize/<vault_id>', methods=['POST'])
def optimize(vault_id):
    """
    Run yield optimization for a vault.
    Returns optimal allocation with explanations.
    """
    result = run_optimization_for_vault(vault_id)
    return jsonify(result)
 
 
# ============================================
# REBALANCE - Execute Rebalancing
# ============================================
 
@app.route('/api/v1/rebalance/<vault_id>', methods=['POST'])
def rebalance(vault_id):
    """
    Run optimization and execute rebalance if improvement exceeds threshold.
    This is the main "autonomous" action endpoint.
    """
    # First optimize
    optimization = run_optimization_for_vault(vault_id)
    if not optimization.get('success'):
        return jsonify(optimization), 400
    
    # Get current allocations
    with get_db_context() as conn:
        current = conn.execute(
            """SELECT a.*, p.name as protocol_name 
               FROM allocations a JOIN protocols p ON a.protocol_id = p.id
               WHERE a.vault_id = ? AND a.status = 'Active'""",
            (vault_id,)
        ).fetchall()
        current_allocs = [dict(a) for a in current]
    
    # Check if rebalance is warranted
    rebalancer = Rebalancer(vault_id)
    recommendation = rebalancer.should_rebalance(current_allocs, optimization['allocations'])
    
    if not recommendation.get('should_rebalance') and current_allocs:
        return jsonify({
            'action': 'hold',
            'message': recommendation.get('reason', 'No rebalance needed'),
            'current_apy': recommendation.get('current_apy'),
            'optimal_apy': recommendation.get('optimal_apy'),
        })
    
    # Execute rebalance
    total_value = optimization.get('total_value', 10000)
    result = rebalancer.execute_rebalance(optimization['allocations'], total_value)
    
    if result.get('success'):
        result['explanations'] = optimization.get('explanations', [])
        result['action'] = 'rebalanced'
    
    return jsonify(result)
 
 
# ============================================
# RISK - Risk Framework
# ============================================
 
@app.route('/api/v1/risk', methods=['GET'])
def risk_framework():
    """
    Get risk framework configuration - matches Risk page in UI.
    Returns hard constraints, monitoring rules, and scoring methodology.
    """
    return jsonify({
        'framework': {
            'description': 'Every optimization is bounded by safety policies you define. The engine respects your limits — always.',
        },
        'hard_constraints': [
            {
                'name': 'Max Protocol Exposure',
                'default': '50%',
                'description': 'No single protocol exceeds a user-defined percentage of total vault value.',
                'configurable': True,
                'range': {'min': '20%', 'max': '80%'},
            },
            {
                'name': 'Minimum Risk Score',
                'default': 'Conservative: 85+',
                'description': 'Only protocols above the risk threshold are eligible for allocation.',
                'configurable': True,
                'profiles': {
                    'Conservative': 85,
                    'Balanced': 70,
                    'Aggressive': 55,
                },
            },
            {
                'name': 'Protocol Allowlist',
                'default': 'User-defined',
                'description': 'Restrict allocations to a curated set of approved protocols.',
                'configurable': True,
            },
            {
                'name': 'Liquidity Buffer',
                'default': '5%',
                'description': 'Minimum vault value kept liquid for instant redemption.',
                'configurable': True,
                'range': {'min': '2%', 'max': '20%'},
            },
        ],
        'monitoring': [
            {
                'name': 'Max Rebalance Frequency',
                'description': 'Prevents excessive gas and churn.',
            },
            {
                'name': 'APY Drop Protection',
                'description': 'Pauses allocations if yield collapses below threshold.',
            },
            {
                'name': 'TVL / Liquidity Anomaly',
                'description': 'Detects sudden TVL drops and reduces exposure automatically.',
            },
            {
                'name': 'Oracle Anomaly',
                'description': 'Monitors price feeds for deviations and halts affected allocations.',
            },
        ],
        'scoring': {
            'description': 'Each protocol receives a composite risk score (0-100). Higher scores indicate lower risk. The engine uses these to weight allocations.',
            'factors': [
                {'name': 'Protocol maturity and time since launch', 'weight': '20%'},
                {'name': 'TVL stability and trend over 30 days', 'weight': '20%'},
                {'name': 'Smart contract audit status', 'weight': '15%'},
                {'name': 'Oracle dependency and price feed reliability', 'weight': '15%'},
                {'name': 'Governance concentration and admin key risk', 'weight': '15%'},
                {'name': 'Historical incident count and recovery speed', 'weight': '15%'},
            ],
            'disclaimer': 'Risk scores are indicative and based on available public data. They do not guarantee protocol safety. Audit status is labeled when available.',
        },
        'risk_weights': RISK_WEIGHTS,
    })
 
 
@app.route('/api/v1/risk/<vault_id>/alerts', methods=['GET'])
def risk_alerts(vault_id):
    """Check risk alerts for a vault"""
    alerts = check_risk_alerts(vault_id)
    return jsonify({'alerts': alerts, 'count': len(alerts)})
 
 
@app.route('/api/v1/risk/profiles', methods=['GET'])
def risk_profiles():
    """Get available risk profiles"""
    profiles = []
    for name in ['Conservative', 'Balanced', 'Aggressive']:
        profiles.append(get_risk_profile_config(name))
    return jsonify({'profiles': profiles})
 
 
# ============================================
# STATS - Platform Statistics
# ============================================
 
@app.route('/api/v1/stats', methods=['GET'])
def platform_stats():
    """
    Get platform-wide statistics - matches the stats bar on homepage.
    """
    with get_db_context() as conn:
        # Calculate blended APY from live protocols
        protocols = conn.execute(
            "SELECT * FROM protocols WHERE status = 'Live'"
        ).fetchall()
        
        if protocols:
            avg_apy = sum(p['total_apy'] for p in protocols) / len(protocols)
        else:
            avg_apy = 6.59
        
        protocol_count = conn.execute("SELECT COUNT(*) FROM protocols").fetchone()[0]
        
        engine = conn.execute("SELECT * FROM engine_state WHERE id = 'singleton'").fetchone()
        
        vault_count = conn.execute("SELECT COUNT(*) FROM vaults").fetchone()[0]
        total_tvl = conn.execute("SELECT COALESCE(SUM(current_value), 0) FROM vaults").fetchone()[0]
        
        return jsonify({
            'net_apy': round(avg_apy, 2),
            'net_apy_label': f"{avg_apy:.2f}%",
            'protocols_monitored': f"{protocol_count}+",
            'protocols_monitored_detail': 'Across Base, Ethereum, Arbitrum',
            'strategies_evaluated': f"{engine['strategies_evaluated']}+",
            'strategies_evaluated_detail': 'Optimization candidates screened',
            'autonomous_reallocations': _format_large_number(engine['total_rebalances']),
            'autonomous_reallocations_detail': 'Executed when signals trigger',
            'total_vaults': vault_count,
            'total_tvl': total_tvl,
            'total_tvl_formatted': _format_currency(total_tvl),
        })
 
 
# ============================================
# SIMULATE - Performance Simulation
# ============================================
 
@app.route('/api/v1/simulate', methods=['POST'])
def simulate():
    """
    Simulate performance comparison.
    Generates the "68% higher APY" comparison data.
    """
    data = request.get_json() or {}
    deposit = float(data.get('deposit_amount', 10000))
    days = int(data.get('days', 365))
    vault_id = data.get('vault_id')
    
    if vault_id:
        result = simulate_performance({'id': vault_id, 'deposit_amount': deposit}, days)
    else:
        # Use platform average
        with get_db_context() as conn:
            protocols = conn.execute(
                "SELECT * FROM protocols WHERE status = 'Live'"
            ).fetchall()
        
        if protocols:
            avg_apy = sum(p['total_apy'] for p in protocols) / len(protocols)
        else:
            avg_apy = 6.59
        
        import numpy as np
        
        # StableOpt optimized APY (higher than simple average)
        optimized_apy = avg_apy * 1.15  # 15% improvement through optimization
        
        daily_rate = optimized_apy / 100 / 365
        values = []
        value = deposit
        for d in range(days + 1):
            values.append(round(value, 2))
            value *= (1 + daily_rate)
        
        comparisons = {
            'STABLEOPT': {
                'apy': round(optimized_apy, 2),
                'final_value': values[-1],
                'profit': round(values[-1] - deposit, 2),
                'return_pct': round((values[-1] - deposit) / deposit * 100, 2),
                'daily_avg_apr': f"{optimized_apy:.2f}%",
            }
        }
        
        benchmarks = [
            ('AAVE V3', 3.57), ('Compound V3', 4.70), ('Morpho', 7.60),
            ('Moonwell', 8.10), ('Spark', 6.20),
        ]
        
        for name, apy in benchmarks:
            daily = apy / 100 / 365
            final = deposit * ((1 + daily) ** days)
            comparisons[name] = {
                'apy': apy,
                'final_value': round(final, 2),
                'profit': round(final - deposit, 2),
                'return_pct': round((final - deposit) / deposit * 100, 2),
                'daily_avg_apr': f"{apy:.2f}%",
            }
        
        avg_benchmark = np.mean([apy for _, apy in benchmarks])
        improvement = round((optimized_apy / avg_benchmark - 1) * 100, 0)
        
        result = {
            'deposit': deposit,
            'days': days,
            'stableopt_values': values,
            'comparisons': comparisons,
            'improvement_vs_avg': improvement,
            'improvement_label': f"{int(improvement)}% higher APY",
        }
    
    return jsonify(result)
 
 
# ============================================
# PRODUCT INFO - Static content for product page
# ============================================
 
@app.route('/api/v1/product', methods=['GET'])
def product_info():
    """Product page content"""
    return jsonify({
        'tagline': 'Deposit once. Set risk. The engine reallocates.',
        'description': 'StableOpt monitors DeFi lending markets, scores risk, and reallocates your capital — all without manual intervention.',
        'core_features': [
            {
                'name': 'Multi-Protocol Allocation',
                'description': 'Spread capital across vetted lending and yield protocols automatically.',
                'icon': 'layers',
            },
            {
                'name': 'Configurable Risk Profiles',
                'description': 'Conservative, balanced, or aggressive — you choose, the engine executes.',
                'icon': 'settings',
            },
            {
                'name': 'Continuous Optimization',
                'description': 'Real-time monitoring and rebalancing based on market conditions.',
                'icon': 'trending-up',
            },
            {
                'name': 'On-Chain Safety',
                'description': 'Non-custodial smart contracts. Third-party audits planned / in progress.',
                'icon': 'shield',
            },
            {
                'name': 'Transparent Analytics',
                'description': 'Full dashboard visibility into allocations, APY, and risk scores.',
                'icon': 'bar-chart',
            },
            {
                'name': 'Auto-Compounding',
                'description': 'Yield is automatically reinvested for maximum capital efficiency.',
                'icon': 'refresh',
            },
        ],
        'architecture': {
            'user_controls': [
                'Risk profile (Conservative / Balanced / Aggressive)',
                'Max protocol exposure percentage',
                'Protocol allowlist',
                'Liquidity buffer size',
                'Notification preferences',
            ],
            'engine_does': [
                'Scans markets across chains every minute',
                'Scores protocol risk in real-time',
                'Optimizes allocations within your guardrails',
                'Executes batched, gas-efficient rebalances',
                'Compounds rewards automatically',
            ],
        },
    })
 
 
# ============================================
# NOTIFICATIONS - Manage alerts
# ============================================
 
@app.route('/api/v1/vaults/<vault_id>/notifications', methods=['GET'])
def get_notifications(vault_id):
    """Get notification settings for a vault"""
    vault = get_vault(vault_id)
    if not vault:
        return jsonify({'error': 'Vault not found'}), 404
    
    return jsonify({
        'telegram_alerts': bool(vault.get('telegram_alerts', 1)),
        'email_alerts': bool(vault.get('email_alerts', 0)),
        'email_alerts_status': 'Coming soon',
        'push_alerts': bool(vault.get('push_alerts', 1)),
    })
 
 
@app.route('/api/v1/vaults/<vault_id>/notifications', methods=['PATCH'])
def update_notifications(vault_id):
    """Update notification settings"""
    data = request.get_json()
    result = update_vault_settings(vault_id, {
        k: (1 if v else 0) for k, v in data.items()
        if k in ['telegram_alerts', 'email_alerts', 'push_alerts']
    })
    
    if not result.get('success'):
        return jsonify(result), 404
    return jsonify(result)
 
 
# ============================================
# SUPPORTED ASSETS & CHAINS
# ============================================
 
@app.route('/api/v1/supported', methods=['GET'])
def supported():
    """Get supported assets and chains"""
    return jsonify({
        'assets': ['USDC', 'USDT', 'DAI', 'FRAX', 'TUSD', 'USDP'],
        'chains': [
            {'name': 'Base', 'description': 'Deep stablecoin liquidity', 'status': 'Live'},
            {'name': 'Ethereum', 'description': 'Blue-chip lending markets', 'status': 'Live'},
            {'name': 'Arbitrum', 'description': 'Low-cost execution', 'status': 'Coming soon'},
        ],
    })
 
 
# ============================================
# HELPERS
# ============================================
 
def _format_currency(value):
    """Format large numbers for display"""
    if value >= 1_000_000_000:
        return f"${value/1_000_000_000:.1f}B"
    elif value >= 1_000_000:
        return f"${value/1_000_000:.0f}M"
    elif value >= 1_000:
        return f"${value/1_000:.0f}K"
    else:
        return f"${value:,.2f}"
 
 
def _format_large_number(value):
    """Format large numbers without $ sign"""
    if value >= 1_000_000:
        return f"{value/1_000_000:.1f}M"
    elif value >= 1_000:
        return f"{value/1_000:.0f}k"
    else:
        return str(value)
 
 
def _time_ago(timestamp_str):
    """Convert timestamp to 'X ago' format"""
    try:
        if isinstance(timestamp_str, str):
            ts = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00').replace('+00:00', ''))
        else:
            return 'just now'
        
        now = datetime.utcnow()
        diff = now - ts
        
        if diff.total_seconds() < 60:
            return 'just now'
        elif diff.total_seconds() < 3600:
            mins = int(diff.total_seconds() / 60)
            return f"{mins} min ago"
        elif diff.total_seconds() < 86400:
            hrs = int(diff.total_seconds() / 3600)
            return f"{hrs} hr ago"
        else:
            days = int(diff.total_seconds() / 86400)
            return f"{days} day ago"
    except:
        return 'recently'
 
 
# ============================================
# ON-CHAIN VAULT ENDPOINTS
# ============================================
 
@app.route('/api/v1/onchain/config', methods=['GET'])
def onchain_config():
    """Get on-chain vault configuration for frontend"""
    return jsonify({
        'activeNetwork': 'baseSepolia',
        'config': {
            'vault': '0x0000000000000000000000000000000000000000',
            'usdc': '0x036CbD53842c5426634e7929541eC2318f3dCF7e',
            'rpc': 'https://sepolia.base.org',
            'explorer': 'https://sepolia.basescan.org',
            'chainId': 84532,
            'chainIdHex': '0x14a34',
            'name': 'Base Sepolia',
        },
        'fees': {
            'performanceFeeBps': 1000,
            'managementFeeBps': 0,
            'description': '10% performance fee on yield earned. No fee on deposits or withdrawals.',
        },
    })
 
 
@app.route('/api/v1/onchain/vault', methods=['GET'])
def onchain_vault_info():
    """Get vault info combining on-chain + API data"""
    vault_address = '0x0000000000000000000000000000000000000000'
    
    with get_db_context() as conn:
        vaults = conn.execute("SELECT * FROM vaults ORDER BY created_at DESC LIMIT 1").fetchone()
        engine = conn.execute("SELECT * FROM engine_state WHERE id = 'singleton'").fetchone()
    
    return jsonify({
        'address': vault_address,
        'network': 'Base Sepolia',
        'explorer': f'https://sepolia.basescan.org/address/{vault_address}',
        'stats': {
            'totalAssets': vaults['current_value'] if vaults else 0,
            'sharePrice': 1.0,
            'paused': False,
        },
        'engine': {
            'status': engine['status'] if engine else 'Monitoring',
            'lastRun': engine['last_run'] if engine else None,
        },
        'fees': {
            'performanceFee': '10%',
            'managementFee': '0%',
        },
    })
 
 
@app.route('/api/v1/onchain/deposit-instructions', methods=['POST'])
def deposit_instructions():
    """Return deposit flow instructions for frontend"""
    data = request.get_json() or {}
    amount = float(data.get('amount', 0))
    return jsonify({
        'steps': [
            {'step': 1, 'action': 'connect_wallet', 'description': 'Connect MetaMask'},
            {'step': 2, 'action': 'approve_usdc', 'description': 'Approve USDC spending (one-time)'},
            {'step': 3, 'action': 'deposit', 'description': f'Deposit {amount:.2f} USDC', 'amountWei': int(amount * 1e6)},
        ],
        'vault': '0x0000000000000000000000000000000000000000',
        'network': 'Base Sepolia (testnet)',
    })
 
 
@app.route('/api/v1/onchain/fee-preview', methods=['POST'])
def fee_preview():
    """Preview fees for a deposit"""
    data = request.get_json() or {}
    deposit_amount = float(data.get('amount', 10000))
    days = int(data.get('days', 365))
    estimated_apy = float(data.get('apy', 6.0))
    
    projected_yield = deposit_amount * ((1 + estimated_apy/100/365) ** days - 1)
    performance_fee = projected_yield * 0.10
    net_yield = projected_yield - performance_fee
    
    return jsonify({
        'deposit': deposit_amount,
        'projectedYield': round(projected_yield, 2),
        'performanceFee': round(performance_fee, 2),
        'netYield': round(net_yield, 2),
        'netApy': round((net_yield / deposit_amount) * (365 / days) * 100, 2),
        'note': 'Fees charged on yield only, never on principal.',
    })
 
 
# ============================================
# INIT & RUN
# ============================================
 
def create_app():
    """Application factory"""
    # Initialize database
    init_db()
    return app
 
 
if __name__ == '__main__':
    app = create_app()
    port = int(os.environ.get('PORT', 5000))
    print(f"\n{'='*60}")
    print(f"  StableOpt API v1.0.0")
    print(f"  Autonomous Yield Optimization for Stablecoins")
    print(f"  Running on http://localhost:{port}")
    print(f"{'='*60}\n")
    app.run(host='0.0.0.0', port=port, debug=True)
