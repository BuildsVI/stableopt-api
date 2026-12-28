/**
 * StableOpt API Client for Lovable Frontend
 * 
 * Drop this file into your Lovable project's src/lib/ directory.
 * Then use it in any component:
 * 
 *   import { stableOptAPI } from '@/lib/stableopt-api';
 *   const protocols = await stableOptAPI.getProtocols();
 */

// Set this to your deployed API URL
const API_BASE = import.meta.env.VITE_STABLEOPT_API_URL || 'http://localhost:5000';

class StableOptAPI {
  constructor(baseURL) {
    this.baseURL = baseURL;
    this.token = null;
  }

  setToken(token) {
    this.token = token;
    if (typeof window !== 'undefined') {
      sessionStorage.setItem('stableopt_token', token);
    }
  }

  getToken() {
    if (this.token) return this.token;
    if (typeof window !== 'undefined') {
      return sessionStorage.getItem('stableopt_token');
    }
    return null;
  }

  async _fetch(path, options = {}) {
    const url = `${this.baseURL}${path}`;
    const headers = {
      'Content-Type': 'application/json',
      ...options.headers,
    };

    const token = this.getToken();
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }

    const response = await fetch(url, { ...options, headers });
    
    if (!response.ok) {
      const error = await response.json().catch(() => ({ error: response.statusText }));
      throw new Error(error.error || `API error: ${response.status}`);
    }

    return response.json();
  }

  // ============================================
  // AUTH
  // ============================================

  async register(email, password) {
    const data = await this._fetch('/api/v1/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
    this.setToken(data.token);
    return data;
  }

  async login(email, password) {
    const data = await this._fetch('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
    this.setToken(data.token);
    return data;
  }

  async walletNonce(walletAddress) {
    return this._fetch('/api/v1/auth/wallet/nonce', {
      method: 'POST',
      body: JSON.stringify({ wallet_address: walletAddress }),
    });
  }

  async walletVerify(walletAddress, signature) {
    const data = await this._fetch('/api/v1/auth/wallet/verify', {
      method: 'POST',
      body: JSON.stringify({ wallet_address: walletAddress, signature }),
    });
    this.setToken(data.token);
    return data;
  }

  async getMe() {
    return this._fetch('/api/v1/auth/me');
  }

  // ============================================
  // PROTOCOLS & COVERAGE
  // ============================================

  async getProtocols(filters = {}) {
    const params = new URLSearchParams(filters).toString();
    return this._fetch(`/api/v1/protocols${params ? '?' + params : ''}`);
  }

  async getProtocol(id) {
    return this._fetch(`/api/v1/protocols/${id}`);
  }

  async getCoverage() {
    return this._fetch('/api/v1/coverage');
  }

  async getSupported() {
    return this._fetch('/api/v1/supported');
  }

  // ============================================
  // VAULTS
  // ============================================

  async createVault(config) {
    return this._fetch('/api/v1/vaults', {
      method: 'POST',
      body: JSON.stringify(config),
    });
  }

  async getVaults() {
    return this._fetch('/api/v1/vaults');
  }

  async getVault(id) {
    return this._fetch(`/api/v1/vaults/${id}`);
  }

  async updateVault(id, settings) {
    return this._fetch(`/api/v1/vaults/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(settings),
    });
  }

  async deposit(vaultId, amount) {
    return this._fetch(`/api/v1/vaults/${vaultId}/deposit`, {
      method: 'POST',
      body: JSON.stringify({ amount }),
    });
  }

  async withdraw(vaultId, amount) {
    return this._fetch(`/api/v1/vaults/${vaultId}/withdraw`, {
      method: 'POST',
      body: JSON.stringify({ amount }),
    });
  }

  // ============================================
  // DASHBOARD
  // ============================================

  async getDashboard(vaultId) {
    return this._fetch(`/api/v1/dashboard/${vaultId}`);
  }

  async getPerformance(vaultId, period = '7D') {
    return this._fetch(`/api/v1/dashboard/${vaultId}/performance?period=${period}`);
  }

  async getActivity(vaultId, limit = 20) {
    return this._fetch(`/api/v1/dashboard/${vaultId}/activity?limit=${limit}`);
  }

  // ============================================
  // ENGINE & OPTIMIZATION
  // ============================================

  async getEngineStatus() {
    return this._fetch('/api/v1/engine');
  }

  async triggerScan() {
    return this._fetch('/api/v1/engine/scan', { method: 'POST' });
  }

  async optimize(vaultId) {
    return this._fetch(`/api/v1/optimize/${vaultId}`, { method: 'POST' });
  }

  async rebalance(vaultId) {
    return this._fetch(`/api/v1/rebalance/${vaultId}`, { method: 'POST' });
  }

  // ============================================
  // RISK
  // ============================================

  async getRiskFramework() {
    return this._fetch('/api/v1/risk');
  }

  async getRiskAlerts(vaultId) {
    return this._fetch(`/api/v1/risk/${vaultId}/alerts`);
  }

  async getRiskProfiles() {
    return this._fetch('/api/v1/risk/profiles');
  }

  // ============================================
  // STATS & SIMULATION
  // ============================================

  async getStats() {
    return this._fetch('/api/v1/stats');
  }

  async simulate(depositAmount = 10000, days = 365) {
    return this._fetch('/api/v1/simulate', {
      method: 'POST',
      body: JSON.stringify({ deposit_amount: depositAmount, days }),
    });
  }

  async getProductInfo() {
    return this._fetch('/api/v1/product');
  }

  // ============================================
  // NOTIFICATIONS
  // ============================================

  async getNotifications(vaultId) {
    return this._fetch(`/api/v1/vaults/${vaultId}/notifications`);
  }

  async updateNotifications(vaultId, settings) {
    return this._fetch(`/api/v1/vaults/${vaultId}/notifications`, {
      method: 'PATCH',
      body: JSON.stringify(settings),
    });
  }
}

// Singleton instance
export const stableOptAPI = new StableOptAPI(API_BASE);
export default StableOptAPI;
