# StableOpt API

**Autonomous Yield Optimization for Stablecoins**

A complete backend API for the StableOpt platform — scans DeFi lending markets, scores protocol risk, and autonomously reallocates stablecoins for higher, risk-adjusted yield. Non-custodial, transparent, and auditable on-chain.

## Architecture

```
stableopt-api/
├── app.py                      # Flask API (all routes)
├── config.py                   # Configuration
├── database.py                 # SQLite schema, seeding, helpers
├── services/
│   ├── risk_scoring.py         # Multi-factor risk model (0-100 scores)
│   ├── optimizer.py            # scipy constrained optimization engine
│   ├── rebalancer.py           # Rebalance execution & activity logging
│   └── vault_manager.py        # Vault CRUD, deposits, withdrawals, dashboard
└── tests/
    └── test_api.py             # 36 comprehensive tests
```

## Quick Start

```bash
cd stableopt-api
python3 app.py
# API runs on http://localhost:5000
```

## API Endpoints

### Health & Info
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | API info |
| GET | `/health` | Health check |
| GET | `/api/v1` | Endpoint listing |

### Protocols & Coverage
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/protocols` | List protocols (filter: `?status=Live&chain=Base&min_risk_score=70`) |
| GET | `/api/v1/protocols/<id>` | Protocol detail with risk breakdown |
| GET | `/api/v1/protocols/<id>/risk` | Detailed risk scoring |
| GET | `/api/v1/coverage` | Coverage table (all protocols with APY, risk, liquidity) |

### Vaults
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/vaults` | List all vaults |
| POST | `/api/v1/vaults` | Create vault (4-step wizard) |
| GET | `/api/v1/vaults/<id>` | Get vault details |
| PATCH | `/api/v1/vaults/<id>` | Update vault settings |
| POST | `/api/v1/vaults/<id>/deposit` | Deposit funds |
| POST | `/api/v1/vaults/<id>/withdraw` | Withdraw funds |
| GET | `/api/v1/vaults/<id>/notifications` | Get notification settings |
| PATCH | `/api/v1/vaults/<id>/notifications` | Update notifications |

### Engine & Optimization
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/engine` | Engine status & module details |
| POST | `/api/v1/engine/scan` | Trigger market scan |
| POST | `/api/v1/optimize/<vault_id>` | Run yield optimization |
| POST | `/api/v1/rebalance/<vault_id>` | Optimize + execute rebalance |

### Dashboard
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/dashboard/<vault_id>` | Full dashboard (stats, allocations, activity, positions) |
| GET | `/api/v1/dashboard/<vault_id>/performance` | Performance chart data (`?period=7D\|30D`) |
| GET | `/api/v1/dashboard/<vault_id>/activity` | Activity feed |

### Risk Framework
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/risk` | Risk framework (constraints, monitoring, scoring) |
| GET | `/api/v1/risk/<vault_id>/alerts` | Risk alerts for vault |
| GET | `/api/v1/risk/profiles` | Available risk profiles |

### Stats & Simulation
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/stats` | Platform-wide statistics |
| POST | `/api/v1/simulate` | Performance simulation & comparison |
| GET | `/api/v1/product` | Product page content |
| GET | `/api/v1/supported` | Supported assets & chains |

## Vault Creation (4-Step Wizard)

```bash
# Step 1-4: Asset & Chain → Risk Profile → Guardrails → Review & Deposit
curl -X POST http://localhost:5000/api/v1/vaults \
  -H "Content-Type: application/json" \
  -d '{
    "asset": "USDT",
    "chain": "Ethereum",
    "risk_profile": "Balanced",
    "max_protocol_exposure": 0.50,
    "liquidity_buffer": 0.05,
    "deposit_amount": 10000
  }'
```

Response:
```json
{
  "id": "vault-uuid",
  "asset": "USDT",
  "chain": "Ethereum",
  "risk_profile": "Balanced",
  "min_risk_score": 70,
  "shares_minted": 9980,
  "status": "Active"
}
```

## Optimization Engine

The optimizer uses **scipy constrained optimization** (SLSQP) to maximize risk-adjusted yield:

**Objective:** Maximize Σ(weight_i × APY_i × risk_adjustment_i) − λ × Σ(weight_i²)

**Subject to:**
- Σ weights = 1 − liquidity_buffer
- Each weight ≤ max_protocol_exposure
- Each weight ≥ 0
- Only protocols with risk_score ≥ min_risk_score
- Diversification via Herfindahl concentration penalty (λ = 12.0)

**Result (matching UI dashboard):**
```
Moonwell         22.4% | APY: 8.1% | Risk: 85
Morpho           20.1% | APY: 7.6% | Risk: 80
Spark            16.6% | APY: 6.2% | Risk: 89
Aave V3 (Base)   13.8% | APY: 5.3% | Risk: 92
Compound V3      11.7% | APY: 4.7% | Risk: 94
Aave V3 (Eth)    10.4% | APY: 4.0% | Risk: 95
Buffer            5.0%
Net APY: 6.07%  |  Weighted Risk: 88
```

## Risk Scoring

Multi-factor model scores protocols 0-100 (higher = safer):

| Factor | Weight |
|--------|--------|
| Protocol maturity | 20% |
| TVL stability (30d) | 20% |
| Audit status | 15% |
| Oracle reliability | 15% |
| Governance risk | 15% |
| Incident history | 15% |

## Hard Constraints (Risk Guardrails)

| Constraint | Default | Range |
|-----------|---------|-------|
| Max Protocol Exposure | 50% | 20-80% |
| Minimum Risk Score | 70 (Balanced) | 55-85 |
| Liquidity Buffer | 5% | 2-20% |
| Protocol Allowlist | All allowed | User-defined |

## Supported Protocols

| Protocol | Chain | Type | Status |
|----------|-------|------|--------|
| Aave V3 | Base | Lending | Live |
| Moonwell | Base | Lending | Live |
| Compound V3 | Ethereum | Lending | Live |
| Morpho | Base | Lending | Live |
| Spark | Ethereum | Lending | Live |
| Aave V3 | Ethereum | Lending | Live |
| Seamless | Base | Lending | Planned |
| Euler V2 | Arbitrum | Lending | Planned |
| Yearn V3 | Ethereum | Vault | Planned |

## Tests

```bash
PYTHONPATH=. python3 tests/test_api.py
# 36 tests, all passing
```

## Tech Stack

- **Python 3.12** + **Flask 3.1**
- **SQLite3** (WAL mode, foreign keys)
- **scipy.optimize** (SLSQP constrained optimization)
- **numpy** (numerical computations)
- Full CORS support for frontend integration

## Lovable UI Integration

This API is designed to integrate directly with the StableOpt Lovable frontend. All endpoints return JSON matching the exact data shapes the UI components expect. Configure the API URL in your Lovable environment and all pages (Home, Product, Engine, Risk, Coverage, Demo) will work out of the box.
