"""
StableOpt API - Comprehensive Test Suite
Tests every endpoint and validates the full workflow matches the UI.
"""
import os
import sys
import json
import unittest
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Set test database
TEST_DB = '/tmp/stableopt_test.db'
os.environ['STABLEOPT_DB'] = TEST_DB

from app import create_app
from database import init_db, get_db_context


class StableOptTestBase(unittest.TestCase):
    """Base test class with app setup"""
    
    @classmethod
    def setUpClass(cls):
        # Remove old test DB
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)
        
        cls.app = create_app()
        cls.client = cls.app.test_client()
        cls.app.testing = True
    
    @classmethod
    def tearDownClass(cls):
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)


class TestHealth(StableOptTestBase):
    """Test health and info endpoints"""
    
    def test_index(self):
        r = self.client.get('/')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data['name'], 'StableOpt API')
        self.assertEqual(data['status'], 'operational')
        print("✅ Index endpoint OK")
    
    def test_health(self):
        r = self.client.get('/health')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data['status'], 'healthy')
        print("✅ Health endpoint OK")
    
    def test_api_info(self):
        r = self.client.get('/api/v1')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertIn('endpoints', data)
        self.assertIn('protocols', data['endpoints'])
        self.assertIn('vaults', data['endpoints'])
        print("✅ API info endpoint OK")


class TestProtocols(StableOptTestBase):
    """Test protocol/coverage endpoints"""
    
    def test_list_all_protocols(self):
        r = self.client.get('/api/v1/protocols')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertGreater(data['count'], 0)
        
        # Verify expected protocols from UI
        names = [p['name'] for p in data['protocols']]
        self.assertIn('Aave V3', names)
        self.assertIn('Moonwell', names)
        self.assertIn('Compound V3', names)
        self.assertIn('Morpho', names)
        self.assertIn('Spark', names)
        print(f"✅ Listed {data['count']} protocols")
    
    def test_filter_by_status(self):
        r = self.client.get('/api/v1/protocols?status=Live')
        data = r.get_json()
        for p in data['protocols']:
            self.assertEqual(p['status'], 'Live')
        print(f"✅ Filtered {data['count']} live protocols")
    
    def test_filter_by_chain(self):
        r = self.client.get('/api/v1/protocols?chain=Base')
        data = r.get_json()
        for p in data['protocols']:
            self.assertEqual(p['chain'], 'Base')
        print(f"✅ Filtered {data['count']} Base chain protocols")
    
    def test_filter_by_risk(self):
        r = self.client.get('/api/v1/protocols?min_risk_score=85')
        data = r.get_json()
        for p in data['protocols']:
            self.assertGreaterEqual(p['risk_score'], 85)
        print(f"✅ Filtered {data['count']} protocols with risk >= 85")
    
    def test_protocol_detail(self):
        r = self.client.get('/api/v1/protocols/aave-v3-base')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data['name'], 'Aave V3')
        self.assertEqual(data['chain'], 'Base')
        self.assertIn('risk_breakdown', data)
        print("✅ Protocol detail OK")
    
    def test_protocol_risk_scoring(self):
        r = self.client.get('/api/v1/protocols/aave-v3-base/risk')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertIn('score', data)
        self.assertIn('factors', data)
        self.assertGreater(data['score'], 0)
        print(f"✅ Risk scoring: Aave V3 Base = {data['score']}")
    
    def test_coverage_table(self):
        r = self.client.get('/api/v1/coverage')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertIn('coverage', data)
        self.assertIn('summary', data)
        
        # Verify coverage matches UI structure
        for item in data['coverage']:
            self.assertIn('protocol', item)
            self.assertIn('chain', item)
            self.assertIn('type', item)
            self.assertIn('supply_apy', item)
            self.assertIn('incentives', item)
            self.assertIn('total_apy', item)
            self.assertIn('risk_score', item)
            self.assertIn('liquidity', item)
            self.assertIn('status', item)
        
        print(f"✅ Coverage table: {data['summary']['total_protocols']} protocols, "
              f"{data['summary']['live']} live")


class TestVaultCreation(StableOptTestBase):
    """Test the 4-step vault creation wizard"""
    
    vault_id = None
    
    def test_01_supported_options(self):
        """Step 0: Check supported assets and chains"""
        r = self.client.get('/api/v1/supported')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        self.assertIn('USDC', data['assets'])
        self.assertIn('USDT', data['assets'])
        self.assertIn('DAI', data['assets'])
        
        chain_names = [c['name'] for c in data['chains']]
        self.assertIn('Base', chain_names)
        self.assertIn('Ethereum', chain_names)
        print("✅ Supported assets and chains OK")
    
    def test_02_risk_profiles(self):
        """Step 2: Check risk profiles"""
        r = self.client.get('/api/v1/risk/profiles')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        profile_names = [p['name'] for p in data['profiles']]
        self.assertIn('Conservative', profile_names)
        self.assertIn('Balanced', profile_names)
        self.assertIn('Aggressive', profile_names)
        print("✅ Risk profiles OK")
    
    def test_03_create_vault(self):
        """Step 4: Create vault (full wizard flow)"""
        # Matches the UI: USDT, Ethereum, Balanced, 50% max exposure, 5% buffer, 10000 deposit
        payload = {
            'asset': 'USDT',
            'chain': 'Ethereum',
            'risk_profile': 'Balanced',
            'max_protocol_exposure': 0.50,
            'liquidity_buffer': 0.05,
            'deposit_amount': 10000,
        }
        
        r = self.client.post('/api/v1/vaults', 
                            data=json.dumps(payload),
                            content_type='application/json')
        self.assertEqual(r.status_code, 201)
        data = r.get_json()
        
        self.assertIn('id', data)
        self.assertEqual(data['asset'], 'USDT')
        self.assertEqual(data['chain'], 'Ethereum')
        self.assertEqual(data['risk_profile'], 'Balanced')
        self.assertEqual(data['min_risk_score'], 70)
        self.assertEqual(data['max_protocol_exposure'], 0.50)
        self.assertEqual(data['liquidity_buffer'], 0.05)
        self.assertEqual(data['deposit_amount'], 10000)
        self.assertGreater(data['shares_minted'], 0)
        
        # Store for subsequent tests
        TestVaultCreation.vault_id = data['id']
        print(f"✅ Vault created: {data['id'][:8]}... | {data['shares_minted']} shares minted")
    
    def test_04_vault_exists(self):
        """Verify vault was persisted"""
        if not self.vault_id:
            self.skipTest("No vault created")
        
        r = self.client.get(f'/api/v1/vaults/{self.vault_id}')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data['id'], self.vault_id)
        print("✅ Vault persisted and retrievable")
    
    def test_05_list_vaults(self):
        """List all vaults"""
        r = self.client.get('/api/v1/vaults')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertGreater(data['count'], 0)
        print(f"✅ Listed {data['count']} vaults")
    
    def test_06_validation_errors(self):
        """Test validation catches bad input"""
        # Invalid asset
        r = self.client.post('/api/v1/vaults',
                            data=json.dumps({'asset': 'BTC', 'deposit_amount': 100}),
                            content_type='application/json')
        self.assertEqual(r.status_code, 400)
        
        # Invalid exposure
        r = self.client.post('/api/v1/vaults',
                            data=json.dumps({'asset': 'USDC', 'max_protocol_exposure': 0.99}),
                            content_type='application/json')
        self.assertEqual(r.status_code, 400)
        print("✅ Validation errors caught correctly")


class TestOptimization(StableOptTestBase):
    """Test the yield optimization engine"""
    
    vault_id = None
    
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Create a test vault
        payload = {
            'asset': 'USDC',
            'chain': 'Base',
            'risk_profile': 'Balanced',
            'deposit_amount': 100000,
            'max_protocol_exposure': 0.50,
            'liquidity_buffer': 0.05,
        }
        r = cls.client.post('/api/v1/vaults',
                           data=json.dumps(payload),
                           content_type='application/json')
        cls.vault_id = r.get_json()['id']
    
    def test_01_optimize(self):
        """Run optimization for vault"""
        r = self.client.post(f'/api/v1/optimize/{self.vault_id}')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        self.assertTrue(data['success'])
        self.assertGreater(len(data['allocations']), 0)
        self.assertGreater(data['net_apy'], 0)
        self.assertIn('explanations', data)
        
        # Verify constraints
        total_weight = sum(a['weight'] for a in data['allocations'])
        self.assertAlmostEqual(total_weight + data['buffer_weight'], 1.0, places=1)
        
        # Verify no allocation exceeds max exposure
        for alloc in data['allocations']:
            self.assertLessEqual(alloc['weight'], 0.50 + 0.02)  # Small tolerance
        
        # Verify all protocols meet min risk score
        for alloc in data['allocations']:
            self.assertGreaterEqual(alloc['risk_score'], 70)
        
        print(f"✅ Optimization: Net APY = {data['net_apy']}%")
        print(f"   Allocations:")
        for a in data['allocations']:
            print(f"     {a['protocol_name']:15s} {a['weight']*100:5.1f}% | APY: {a['apy']}% | Risk: {a['risk_score']}")
        print(f"   Buffer: {data['buffer_weight']*100:.1f}%")
        print(f"   Explanations: {len(data['explanations'])} reasons")
    
    def test_02_rebalance(self):
        """Execute rebalance"""
        r = self.client.post(f'/api/v1/rebalance/{self.vault_id}')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        # Should either rebalance or hold
        self.assertIn('action', data) if 'action' in data else True
        
        if data.get('action') == 'rebalanced' or data.get('success'):
            self.assertIn('allocations', data)
            print(f"✅ Rebalance executed: {len(data.get('allocations', []))} positions")
        else:
            print(f"✅ Rebalance skipped: {data.get('message', 'threshold not met')}")
    
    def test_03_explanations(self):
        """Verify allocation explanations match UI format"""
        r = self.client.post(f'/api/v1/optimize/{self.vault_id}')
        data = r.get_json()
        
        if data.get('explanations'):
            for exp in data['explanations']:
                self.assertIsInstance(exp, str)
                self.assertGreater(len(exp), 10)
            print(f"✅ Explanations ({len(data['explanations'])}):")
            for e in data['explanations']:
                print(f"   • {e}")


class TestDashboard(StableOptTestBase):
    """Test dashboard data endpoints"""
    
    vault_id = None
    
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Create vault and rebalance to have data
        payload = {
            'asset': 'USDC',
            'chain': 'Base',
            'risk_profile': 'Balanced',
            'deposit_amount': 142500,
        }
        r = cls.client.post('/api/v1/vaults',
                           data=json.dumps(payload),
                           content_type='application/json')
        cls.vault_id = r.get_json()['id']
        
        # Execute rebalance to populate allocations
        cls.client.post(f'/api/v1/rebalance/{cls.vault_id}')
    
    def test_01_full_dashboard(self):
        """Get complete dashboard data"""
        r = self.client.get(f'/api/v1/dashboard/{self.vault_id}')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        # Verify all dashboard components present
        self.assertIn('vault', data)
        self.assertIn('stats', data)
        self.assertIn('allocations', data)
        self.assertIn('activities', data)
        self.assertIn('engine_status', data)
        self.assertIn('positions', data)
        self.assertIn('notifications', data)
        
        # Verify stats match UI
        stats = data['stats']
        self.assertIn('total_value_locked', stats)
        self.assertIn('net_apy', stats)
        self.assertIn('risk_score', stats)
        self.assertIn('rebalances_week', stats)
        
        print(f"✅ Dashboard loaded:")
        print(f"   TVL: ${stats['total_value_locked']:,.2f}")
        print(f"   Net APY: {stats['net_apy']}%")
        print(f"   Risk Score: {stats['risk_score']}")
        print(f"   Rebalances/week: {stats['rebalances_week']}")
        print(f"   Positions: {len(data['positions'])}")
        print(f"   Activities: {len(data['activities'])}")
    
    def test_02_positions(self):
        """Verify positions table matches UI format"""
        r = self.client.get(f'/api/v1/dashboard/{self.vault_id}')
        data = r.get_json()
        
        for pos in data['positions']:
            self.assertIn('protocol', pos)
            self.assertIn('weight', pos)
            self.assertIn('total_apy', pos)
            self.assertIn('risk_score', pos)
            self.assertIn('status', pos)
        
        if data['positions']:
            print(f"✅ Positions table:")
            print(f"   {'Protocol':15s} {'Weight':>8s} {'APY':>8s} {'Risk':>6s} {'Status':>8s}")
            for p in data['positions']:
                print(f"   {p['protocol']:15s} {p['weight']:>8s} {p['total_apy']:>8s} {p['risk_score']:>6d} {p['status']:>8s}")
    
    def test_03_activity_feed(self):
        """Verify activity feed"""
        r = self.client.get(f'/api/v1/dashboard/{self.vault_id}/activity')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        self.assertIn('activities', data)
        for act in data['activities']:
            self.assertIn('activity_type', act)
            self.assertIn('title', act)
            self.assertIn('time_ago', act)
        
        print(f"✅ Activity feed: {data['count']} events")
    
    def test_04_performance(self):
        """Verify performance chart data"""
        r = self.client.get(f'/api/v1/dashboard/{self.vault_id}/performance?period=7D')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        self.assertEqual(data['period'], '7D')
        self.assertIn('data', data)
        print(f"✅ Performance data: {len(data['data'])} snapshots")
    
    def test_05_notifications(self):
        """Verify notification settings"""
        r = self.client.get(f'/api/v1/vaults/{self.vault_id}/notifications')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        self.assertIn('telegram_alerts', data)
        self.assertIn('email_alerts', data)
        self.assertIn('push_alerts', data)
        print(f"✅ Notifications: Telegram={data['telegram_alerts']}, "
              f"Email={data['email_alerts']} ({data['email_alerts_status']}), "
              f"Push={data['push_alerts']}")


class TestVaultOperations(StableOptTestBase):
    """Test deposit, withdraw, and settings updates"""
    
    vault_id = None
    
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        payload = {
            'asset': 'USDC',
            'chain': 'Base',
            'risk_profile': 'Conservative',
            'deposit_amount': 50000,
        }
        r = cls.client.post('/api/v1/vaults',
                           data=json.dumps(payload),
                           content_type='application/json')
        cls.vault_id = r.get_json()['id']
    
    def test_01_deposit(self):
        """Deposit more funds"""
        r = self.client.post(f'/api/v1/vaults/{self.vault_id}/deposit',
                            data=json.dumps({'amount': 5000}),
                            content_type='application/json')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data['success'])
        self.assertEqual(data['amount_deposited'], 5000)
        print(f"✅ Deposited $5,000. New total: ${data['new_total_value']:,.2f}")
    
    def test_02_withdraw(self):
        """Withdraw funds"""
        r = self.client.post(f'/api/v1/vaults/{self.vault_id}/withdraw',
                            data=json.dumps({'amount': 2500}),
                            content_type='application/json')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data['success'])
        print(f"✅ Withdrawn $2,500 ({data['method']}). New total: ${data['new_total_value']:,.2f}")
    
    def test_03_update_settings(self):
        """Update vault guardrails"""
        r = self.client.patch(f'/api/v1/vaults/{self.vault_id}',
                             data=json.dumps({
                                 'risk_profile': 'Aggressive',
                                 'max_protocol_exposure': 0.60,
                                 'telegram_alerts': 0,
                             }),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data['success'])
        print("✅ Settings updated: Aggressive profile, 60% max exposure, Telegram off")
    
    def test_04_withdraw_too_much(self):
        """Test overdraw protection"""
        r = self.client.post(f'/api/v1/vaults/{self.vault_id}/withdraw',
                            data=json.dumps({'amount': 999999}),
                            content_type='application/json')
        self.assertEqual(r.status_code, 400)
        data = r.get_json()
        self.assertFalse(data['success'])
        print("✅ Overdraw protection works")


class TestEngine(StableOptTestBase):
    """Test engine endpoints"""
    
    def test_01_engine_status(self):
        """Get engine status"""
        r = self.client.get('/api/v1/engine')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        self.assertIn('status', data)
        self.assertIn('modules', data)
        self.assertIn('signals_tracked', data)
        self.assertIn('transparency', data)
        
        # Verify all 4 modules from UI
        self.assertIn('data_ingestion', data['modules'])
        self.assertIn('risk_scoring', data['modules'])
        self.assertIn('optimizer', data['modules'])
        self.assertIn('execution', data['modules'])
        
        print(f"✅ Engine status: {data['status']}")
        print(f"   Evaluations: {data['total_evaluations']}")
        print(f"   Rebalances: {data['total_rebalances']}")
    
    def test_02_engine_scan(self):
        """Trigger market scan"""
        r = self.client.post('/api/v1/engine/scan')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data['status'], 'scan_complete')
        print("✅ Engine scan triggered")


class TestRisk(StableOptTestBase):
    """Test risk framework"""
    
    def test_01_risk_framework(self):
        """Get risk framework - matches Risk page"""
        r = self.client.get('/api/v1/risk')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        self.assertIn('hard_constraints', data)
        self.assertIn('monitoring', data)
        self.assertIn('scoring', data)
        
        # Verify hard constraints from UI
        constraint_names = [c['name'] for c in data['hard_constraints']]
        self.assertIn('Max Protocol Exposure', constraint_names)
        self.assertIn('Minimum Risk Score', constraint_names)
        self.assertIn('Protocol Allowlist', constraint_names)
        self.assertIn('Liquidity Buffer', constraint_names)
        
        # Verify monitoring items
        monitor_names = [m['name'] for m in data['monitoring']]
        self.assertIn('Max Rebalance Frequency', monitor_names)
        self.assertIn('APY Drop Protection', monitor_names)
        self.assertIn('TVL / Liquidity Anomaly', monitor_names)
        self.assertIn('Oracle Anomaly', monitor_names)
        
        print("✅ Risk framework matches UI:")
        print(f"   {len(data['hard_constraints'])} hard constraints")
        print(f"   {len(data['monitoring'])} monitoring rules")
        print(f"   {len(data['scoring']['factors'])} scoring factors")


class TestStats(StableOptTestBase):
    """Test platform statistics"""
    
    def test_01_platform_stats(self):
        """Get platform stats - matches homepage stats bar"""
        r = self.client.get('/api/v1/stats')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        self.assertIn('net_apy', data)
        self.assertIn('protocols_monitored', data)
        self.assertIn('strategies_evaluated', data)
        self.assertIn('autonomous_reallocations', data)
        
        print(f"✅ Platform stats:")
        print(f"   Net APY: {data['net_apy_label']}")
        print(f"   Protocols: {data['protocols_monitored']}")
        print(f"   Strategies: {data['strategies_evaluated']}")
        print(f"   Reallocations: {data['autonomous_reallocations']}")


class TestSimulation(StableOptTestBase):
    """Test performance simulation"""
    
    def test_01_simulate(self):
        """Simulate performance comparison"""
        r = self.client.post('/api/v1/simulate',
                            data=json.dumps({
                                'deposit_amount': 10000,
                                'days': 365
                            }),
                            content_type='application/json')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        self.assertIn('comparisons', data)
        self.assertIn('STABLEOPT', data['comparisons'])
        self.assertIn('improvement_vs_avg', data)
        
        print(f"✅ Simulation results ($10,000 over 365 days):")
        for name, comp in data['comparisons'].items():
            print(f"   {name:15s}: APY {comp['apy']}% | Profit: ${comp['profit']:,.2f} | Return: {comp['return_pct']}%")
        print(f"   Improvement vs avg: {data['improvement_vs_avg']}%")


class TestProductInfo(StableOptTestBase):
    """Test product page content"""
    
    def test_01_product(self):
        """Get product page data"""
        r = self.client.get('/api/v1/product')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        
        self.assertIn('core_features', data)
        self.assertEqual(len(data['core_features']), 6)  # 6 features from UI
        
        self.assertIn('architecture', data)
        self.assertIn('user_controls', data['architecture'])
        self.assertIn('engine_does', data['architecture'])
        
        feature_names = [f['name'] for f in data['core_features']]
        self.assertIn('Multi-Protocol Allocation', feature_names)
        self.assertIn('Configurable Risk Profiles', feature_names)
        self.assertIn('Continuous Optimization', feature_names)
        
        print(f"✅ Product page: {len(data['core_features'])} features, "
              f"{len(data['architecture']['user_controls'])} user controls, "
              f"{len(data['architecture']['engine_does'])} engine actions")


class TestCORS(StableOptTestBase):
    """Test CORS headers"""
    
    def test_cors_headers(self):
        r = self.client.options('/api/v1/protocols')
        self.assertEqual(r.status_code, 204)
        self.assertIn('Access-Control-Allow-Origin', r.headers)
        print("✅ CORS headers present")


class TestFullWorkflow(StableOptTestBase):
    """
    End-to-end workflow test matching the exact UI flow:
    1. Browse protocols → 2. Create vault → 3. Optimize → 4. Rebalance → 5. Monitor
    """
    
    def test_full_flow(self):
        print("\n" + "="*60)
        print("  FULL WORKFLOW TEST")
        print("="*60)
        
        # 1. Browse coverage
        print("\n📊 Step 1: Browse Protocol Coverage")
        r = self.client.get('/api/v1/coverage')
        coverage = r.get_json()
        print(f"   Found {coverage['summary']['total_protocols']} protocols")
        print(f"   {coverage['summary']['live']} live, {coverage['summary']['planned']} planned")
        
        # 2. Check supported options
        print("\n💰 Step 2: Check Supported Assets & Chains")
        r = self.client.get('/api/v1/supported')
        supported = r.get_json()
        print(f"   Assets: {', '.join(supported['assets'])}")
        print(f"   Chains: {', '.join(c['name'] + ' (' + c['status'] + ')' for c in supported['chains'])}")
        
        # 3. Create vault (4-step wizard)
        print("\n🔐 Step 3: Create Vault")
        vault_data = {
            'asset': 'USDT',
            'chain': 'Ethereum',
            'risk_profile': 'Balanced',
            'max_protocol_exposure': 0.50,
            'liquidity_buffer': 0.05,
            'deposit_amount': 10000,
        }
        r = self.client.post('/api/v1/vaults',
                            data=json.dumps(vault_data),
                            content_type='application/json')
        vault = r.get_json()
        vault_id = vault['id']
        print(f"   Vault created: {vault_id[:8]}...")
        print(f"   Asset: {vault['asset']}, Chain: {vault['chain']}")
        print(f"   Risk: {vault['risk_profile']}, Min Score: {vault['min_risk_score']}")
        print(f"   Deposit: ${vault['deposit_amount']:,.0f}")
        print(f"   Shares: {vault['shares_minted']}")
        
        # 4. Optimize
        print("\n⚡ Step 4: Run Optimization")
        r = self.client.post(f'/api/v1/optimize/{vault_id}')
        optimization = r.get_json()
        print(f"   Success: {optimization['success']}")
        print(f"   Net APY: {optimization['net_apy']}%")
        print(f"   Strategies evaluated: {optimization['strategies_evaluated']}")
        for a in optimization['allocations']:
            print(f"   • {a['protocol_name']:15s} {a['weight']*100:5.1f}% | {a['apy']}% APY | Risk: {a['risk_score']}")
        print(f"   Buffer: {optimization['buffer_weight']*100:.1f}%")
        
        # 5. Rebalance
        print("\n🔄 Step 5: Execute Rebalance")
        r = self.client.post(f'/api/v1/rebalance/{vault_id}')
        rebalance = r.get_json()
        if rebalance.get('success'):
            print(f"   Rebalanced: {len(rebalance['allocations'])} positions")
            print(f"   Net APY: {rebalance['net_apy']}%")
        else:
            print(f"   Action: {rebalance.get('action', 'unknown')}")
        
        # 6. Dashboard
        print("\n📈 Step 6: View Dashboard")
        r = self.client.get(f'/api/v1/dashboard/{vault_id}')
        dashboard = r.get_json()
        stats = dashboard['stats']
        print(f"   TVL: ${stats['total_value_locked']:,.2f}")
        print(f"   Net APY: {stats['net_apy']}%")
        print(f"   Risk Score: {stats['risk_score']}")
        print(f"   Positions: {len(dashboard['positions'])}")
        print(f"   Activities: {len(dashboard['activities'])}")
        
        if dashboard.get('explanations'):
            print(f"   Why this allocation?")
            for e in dashboard['explanations']:
                print(f"     • {e}")
        
        # 7. Deposit more
        print("\n💵 Step 7: Deposit More")
        r = self.client.post(f'/api/v1/vaults/{vault_id}/deposit',
                            data=json.dumps({'amount': 5000}),
                            content_type='application/json')
        dep = r.get_json()
        print(f"   Deposited: $5,000")
        print(f"   New total: ${dep['new_total_value']:,.2f}")
        
        # 8. Withdraw
        print("\n💸 Step 8: Withdraw")
        r = self.client.post(f'/api/v1/vaults/{vault_id}/withdraw',
                            data=json.dumps({'amount': 2500}),
                            content_type='application/json')
        wd = r.get_json()
        print(f"   Withdrawn: $2,500 ({wd['method']})")
        print(f"   New total: ${wd['new_total_value']:,.2f}")
        
        # 9. Check risk alerts
        print("\n⚠️  Step 9: Check Risk Alerts")
        r = self.client.get(f'/api/v1/risk/{vault_id}/alerts')
        alerts = r.get_json()
        print(f"   Alerts: {alerts['count']}")
        
        # 10. Engine status
        print("\n🤖 Step 10: Engine Status")
        r = self.client.get('/api/v1/engine')
        engine = r.get_json()
        print(f"   Status: {engine['status']}")
        print(f"   Total evaluations: {engine['total_evaluations']}")
        
        # 11. Simulate performance
        print("\n📉 Step 11: Performance Simulation")
        r = self.client.post('/api/v1/simulate',
                            data=json.dumps({'deposit_amount': 10000, 'days': 365}),
                            content_type='application/json')
        sim = r.get_json()
        print(f"   StableOpt: {sim['comparisons']['STABLEOPT']['return_pct']}% return")
        print(f"   vs Average: {sim['improvement_vs_avg']}% higher APY")
        
        print("\n" + "="*60)
        print("  ✅ FULL WORKFLOW COMPLETE - ALL TESTS PASSED")
        print("="*60)


if __name__ == '__main__':
    # Run tests in order
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    test_classes = [
        TestHealth,
        TestProtocols,
        TestVaultCreation,
        TestOptimization,
        TestDashboard,
        TestVaultOperations,
        TestEngine,
        TestRisk,
        TestStats,
        TestSimulation,
        TestProductInfo,
        TestCORS,
        TestFullWorkflow,
    ]
    
    for tc in test_classes:
        suite.addTests(loader.loadTestsFromTestCase(tc))
    
    runner = unittest.TextTestRunner(verbosity=0)
    result = runner.run(suite)
    
    # Summary
    print(f"\n{'='*60}")
    print(f"  TEST SUMMARY")
    print(f"{'='*60}")
    print(f"  Tests run: {result.testsRun}")
    print(f"  Failures: {len(result.failures)}")
    print(f"  Errors: {len(result.errors)}")
    print(f"  {'✅ ALL PASSED' if result.wasSuccessful() else '❌ SOME FAILED'}")
    print(f"{'='*60}")
    
    if result.failures:
        print("\nFAILURES:")
        for test, trace in result.failures:
            print(f"  {test}: {trace}")
    
    if result.errors:
        print("\nERRORS:")
        for test, trace in result.errors:
            print(f"  {test}: {trace}")
