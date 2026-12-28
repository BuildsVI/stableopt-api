"""
StableOpt Authentication Layer
JWT-based auth using Python stdlib (hmac + hashlib + base64).
No external JWT library needed.
"""
import hmac
import hashlib
import base64
import json
import time
import os
import secrets
from functools import wraps
from flask import request, jsonify, g

SECRET_KEY = os.environ.get('JWT_SECRET', secrets.token_hex(32))
TOKEN_EXPIRY_SECONDS = 86400 * 7  # 7 days


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def _b64url_decode(s: str) -> bytes:
    padding = 4 - len(s) % 4
    if padding != 4:
        s += '=' * padding
    return base64.urlsafe_b64decode(s)


def create_token(payload: dict) -> str:
    """Create a JWT token"""
    header = {'alg': 'HS256', 'typ': 'JWT'}
    
    # Add standard claims
    now = int(time.time())
    payload['iat'] = now
    payload['exp'] = now + TOKEN_EXPIRY_SECONDS
    
    # Encode
    header_b64 = _b64url_encode(json.dumps(header).encode())
    payload_b64 = _b64url_encode(json.dumps(payload).encode())
    
    # Sign
    message = f"{header_b64}.{payload_b64}".encode()
    signature = hmac.new(SECRET_KEY.encode(), message, hashlib.sha256).digest()
    signature_b64 = _b64url_encode(signature)
    
    return f"{header_b64}.{payload_b64}.{signature_b64}"


def verify_token(token: str) -> dict:
    """Verify and decode a JWT token. Returns payload or None."""
    try:
        parts = token.split('.')
        if len(parts) != 3:
            return None
        
        header_b64, payload_b64, signature_b64 = parts
        
        # Verify signature
        message = f"{header_b64}.{payload_b64}".encode()
        expected_sig = hmac.new(SECRET_KEY.encode(), message, hashlib.sha256).digest()
        actual_sig = _b64url_decode(signature_b64)
        
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        
        # Decode payload
        payload = json.loads(_b64url_decode(payload_b64))
        
        # Check expiry
        if payload.get('exp', 0) < int(time.time()):
            return None
        
        return payload
    except Exception:
        return None


def hash_password(password: str) -> str:
    """Hash password with salt using PBKDF2"""
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 100000)
    return f"{salt}:{key.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify password against stored hash"""
    try:
        salt, key_hex = stored_hash.split(':')
        key = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 100000)
        return hmac.compare_digest(key.hex(), key_hex)
    except Exception:
        return False


def generate_nonce() -> str:
    """Generate a nonce for wallet-based authentication (Sign-In with Ethereum)"""
    return f"StableOpt authentication nonce: {secrets.token_hex(16)}"


# ============================================
# Flask Middleware
# ============================================

def auth_required(f):
    """Decorator: require valid JWT token"""
    @wraps(f)
    def decorated(*args, **kwargs):
        token = None
        
        # Check Authorization header
        auth_header = request.headers.get('Authorization', '')
        if auth_header.startswith('Bearer '):
            token = auth_header[7:]
        
        # Check query param (for WebSocket/SSE compatibility)
        if not token:
            token = request.args.get('token')
        
        if not token:
            return jsonify({'error': 'Authentication required', 'code': 'NO_TOKEN'}), 401
        
        payload = verify_token(token)
        if not payload:
            return jsonify({'error': 'Invalid or expired token', 'code': 'INVALID_TOKEN'}), 401
        
        g.user = payload
        return f(*args, **kwargs)
    
    return decorated


def auth_optional(f):
    """Decorator: attach user info if token present, but don't require it"""
    @wraps(f)
    def decorated(*args, **kwargs):
        token = None
        auth_header = request.headers.get('Authorization', '')
        if auth_header.startswith('Bearer '):
            token = auth_header[7:]
        
        if token:
            payload = verify_token(token)
            g.user = payload
        else:
            g.user = None
        
        return f(*args, **kwargs)
    
    return decorated


# ============================================
# Auth Routes (to be registered in app.py)
# ============================================

def register_auth_routes(app):
    """Register authentication endpoints"""
    
    from database import get_db_context, generate_id
    
    @app.route('/api/v1/auth/register', methods=['POST'])
    def register():
        """Register with email/password"""
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        
        if not email or not password:
            return jsonify({'error': 'Email and password required'}), 400
        
        if len(password) < 8:
            return jsonify({'error': 'Password must be at least 8 characters'}), 400
        
        with get_db_context() as conn:
            existing = conn.execute(
                "SELECT id FROM users WHERE email = ?", (email,)
            ).fetchone()
            
            if existing:
                return jsonify({'error': 'Email already registered'}), 409
            
            user_id = generate_id()
            pw_hash = hash_password(password)
            
            conn.execute(
                "INSERT INTO users (id, email, password_hash) VALUES (?, ?, ?)",
                (user_id, email, pw_hash)
            )
        
        token = create_token({'user_id': user_id, 'email': email})
        
        return jsonify({
            'token': token,
            'user': {'id': user_id, 'email': email},
        }), 201
    
    @app.route('/api/v1/auth/login', methods=['POST'])
    def login():
        """Login with email/password"""
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        
        with get_db_context() as conn:
            user = conn.execute(
                "SELECT * FROM users WHERE email = ?", (email,)
            ).fetchone()
            
            if not user or not verify_password(password, user['password_hash']):
                return jsonify({'error': 'Invalid credentials'}), 401
        
        token = create_token({
            'user_id': user['id'],
            'email': user['email'],
            'wallet': user['wallet_address'],
        })
        
        return jsonify({
            'token': token,
            'user': {
                'id': user['id'],
                'email': user['email'],
                'wallet_address': user['wallet_address'],
            },
        })
    
    @app.route('/api/v1/auth/wallet/nonce', methods=['POST'])
    def wallet_nonce():
        """
        Get a nonce for Sign-In with Ethereum (SIWE).
        Frontend signs this with MetaMask/Coinbase/Rabby and sends back.
        """
        data = request.get_json()
        wallet = data.get('wallet_address', '').lower()
        
        if not wallet or len(wallet) != 42 or not wallet.startswith('0x'):
            return jsonify({'error': 'Invalid wallet address'}), 400
        
        nonce = generate_nonce()
        
        # Store nonce temporarily
        with get_db_context() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO auth_nonces (wallet_address, nonce, created_at)
                   VALUES (?, ?, datetime('now'))""",
                (wallet, nonce)
            )
        
        return jsonify({'nonce': nonce, 'wallet_address': wallet})
    
    @app.route('/api/v1/auth/wallet/verify', methods=['POST'])
    def wallet_verify():
        """
        Verify a signed message from wallet.
        In production, use eth_account.Account.recover_message() to verify.
        For demo, we accept any valid-looking signature.
        """
        data = request.get_json()
        wallet = data.get('wallet_address', '').lower()
        signature = data.get('signature', '')
        
        if not wallet or not signature:
            return jsonify({'error': 'Wallet address and signature required'}), 400
        
        with get_db_context() as conn:
            # Verify nonce exists
            nonce_row = conn.execute(
                "SELECT * FROM auth_nonces WHERE wallet_address = ?", (wallet,)
            ).fetchone()
            
            if not nonce_row:
                return jsonify({'error': 'No pending nonce. Request a new one.'}), 400
            
            # In production: verify signature against nonce using eth_account
            # For now: accept and clean up nonce
            conn.execute("DELETE FROM auth_nonces WHERE wallet_address = ?", (wallet,))
            
            # Find or create user
            user = conn.execute(
                "SELECT * FROM users WHERE wallet_address = ?", (wallet,)
            ).fetchone()
            
            if not user:
                user_id = generate_id()
                conn.execute(
                    "INSERT INTO users (id, wallet_address) VALUES (?, ?)",
                    (user_id, wallet)
                )
            else:
                user_id = user['id']
        
        token = create_token({
            'user_id': user_id,
            'wallet': wallet,
        })
        
        return jsonify({
            'token': token,
            'user': {'id': user_id, 'wallet_address': wallet},
        })
    
    @app.route('/api/v1/auth/me', methods=['GET'])
    @auth_required
    def me():
        """Get current user info"""
        return jsonify({'user': g.user})
