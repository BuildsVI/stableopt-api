"""
StableOpt Notification Service
Sends alerts via Telegram, push, and email (future).
Handles: rebalances, APY changes, risk alerts, daily digests.
"""
import json
import hashlib
import time
from datetime import datetime
from database import get_db_context, generate_id


class NotificationService:
    """
    Manages notifications matching the UI notification panel:
    - Telegram alerts (via bot API)
    - In-app push notifications
    - Email alerts (coming soon)
    
    To set up Telegram:
    1. Create bot via @BotFather -> get BOT_TOKEN
    2. User sends /start to bot -> get CHAT_ID
    3. Set env: TELEGRAM_BOT_TOKEN, or store per-user in DB
    """
    
    TEMPLATES = {
        'rebalance': {
            'title': '⚡ REBALANCE',
            'template': 'Reallocated: {from_protocol} → {to_protocol}\nAPR: {from_apy}% → {to_apy}%\nReason: {reason}',
        },
        'apy_change': {
            'title': '📈 APY CHANGE',
            'template': '{protocol} APY changed by {change:+.2f}%\nNew APY: {new_apy}%',
        },
        'risk_alert': {
            'title': '⚠️ RISK ALERT',
            'template': '{protocol} risk score dropped to {risk_score}\nAction: {action}',
        },
        'daily_digest': {
            'title': '📊 DAILY DIGEST',
            'template': 'Vault value: ${value:,.2f}\nNet APY: {apy}%\nRebalances today: {rebalances}\nRisk status: {risk_status}',
        },
        'deposit': {
            'title': '💰 DEPOSIT',
            'template': 'Deposited {amount:,.0f} {asset} into vault\nNew total: ${total:,.2f}',
        },
        'withdraw': {
            'title': '💸 WITHDRAWAL',
            'template': 'Withdrawn {amount:,.0f} {asset}\nMethod: {method}\nRemaining: ${remaining:,.2f}',
        },
    }
    
    def __init__(self, bot_token: str = None):
        self.bot_token = bot_token
    
    def send_notification(self, vault_id: str, notification_type: str, data: dict):
        """
        Send notification to all enabled channels for a vault.
        """
        with get_db_context() as conn:
            vault = conn.execute("SELECT * FROM vaults WHERE id = ?", (vault_id,)).fetchone()
            if not vault:
                return
            
            # Format message
            template = self.TEMPLATES.get(notification_type, {})
            title = template.get('title', notification_type.upper())
            body = template.get('template', json.dumps(data))
            
            try:
                message = body.format(**data)
            except (KeyError, ValueError):
                message = json.dumps(data, indent=2)
            
            full_message = f"*StableOpt* • {title}\n\n{message}"
            
            # Store in DB
            conn.execute(
                """INSERT INTO notifications (id, vault_id, type, title, message, 
                   channel, status, created_at)
                   VALUES (?, ?, ?, ?, ?, 'all', 'pending', datetime('now'))""",
                (generate_id(), vault_id, notification_type, title, full_message)
            )
            
            # Dispatch to channels
            results = {}
            
            if vault['telegram_alerts']:
                results['telegram'] = self._send_telegram(vault_id, full_message)
            
            if vault['push_alerts']:
                results['push'] = self._send_push(vault_id, title, message)
            
            if vault['email_alerts']:
                results['email'] = self._send_email(vault_id, title, message)
            
            return results
    
    def _send_telegram(self, vault_id: str, message: str) -> dict:
        """
        Send Telegram message via Bot API.
        Requires: TELEGRAM_BOT_TOKEN env and user's chat_id in DB.
        
        Production call:
          POST https://api.telegram.org/bot{token}/sendMessage
          {"chat_id": chat_id, "text": message, "parse_mode": "Markdown"}
        """
        if not self.bot_token:
            return {'status': 'skipped', 'reason': 'No bot token configured'}
        
        with get_db_context() as conn:
            # Get user's telegram chat_id
            user_telegram = conn.execute(
                """SELECT u.telegram_chat_id FROM vaults v 
                   JOIN users u ON v.user_address = u.wallet_address
                   WHERE v.id = ?""",
                (vault_id,)
            ).fetchone()
            
            if not user_telegram or not user_telegram['telegram_chat_id']:
                return {'status': 'skipped', 'reason': 'No telegram chat_id'}
        
        # In production: make HTTP request to Telegram API
        # import requests
        # url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        # resp = requests.post(url, json={
        #     "chat_id": user_telegram['telegram_chat_id'],
        #     "text": message,
        #     "parse_mode": "Markdown",
        # })
        # return {'status': 'sent', 'response': resp.json()}
        
        return {'status': 'queued', 'message': message[:100]}
    
    def _send_push(self, vault_id: str, title: str, message: str) -> dict:
        """Store push notification for in-app delivery"""
        with get_db_context() as conn:
            conn.execute(
                """INSERT INTO notifications (id, vault_id, type, title, message,
                   channel, status, created_at)
                   VALUES (?, ?, 'push', ?, ?, 'push', 'delivered', datetime('now'))""",
                (generate_id(), vault_id, title, message)
            )
        return {'status': 'delivered'}
    
    def _send_email(self, vault_id: str, title: str, message: str) -> dict:
        """Email notifications (coming soon)"""
        return {'status': 'coming_soon'}
    
    def get_unread_notifications(self, vault_id: str, limit: int = 20) -> list:
        """Get unread push notifications for a vault"""
        with get_db_context() as conn:
            notifications = conn.execute(
                """SELECT * FROM notifications 
                   WHERE vault_id = ? AND channel = 'push' AND read = 0
                   ORDER BY created_at DESC LIMIT ?""",
                (vault_id, limit)
            ).fetchall()
            return [dict(n) for n in notifications]
    
    def mark_read(self, notification_id: str):
        """Mark a notification as read"""
        with get_db_context() as conn:
            conn.execute(
                "UPDATE notifications SET read = 1 WHERE id = ?",
                (notification_id,)
            )


# Alert generators (called by engine)

def alert_rebalance(vault_id: str, from_protocol: str, to_protocol: str,
                    from_apy: float, to_apy: float, reason: str):
    """Generate rebalance alert"""
    svc = NotificationService()
    svc.send_notification(vault_id, 'rebalance', {
        'from_protocol': from_protocol,
        'to_protocol': to_protocol,
        'from_apy': from_apy,
        'to_apy': to_apy,
        'reason': reason,
    })


def alert_risk(vault_id: str, protocol: str, risk_score: int, action: str):
    """Generate risk alert"""
    svc = NotificationService()
    svc.send_notification(vault_id, 'risk_alert', {
        'protocol': protocol,
        'risk_score': risk_score,
        'action': action,
    })


def alert_apy_change(vault_id: str, protocol: str, old_apy: float, new_apy: float):
    """Generate APY change alert"""
    change = new_apy - old_apy
    svc = NotificationService()
    svc.send_notification(vault_id, 'apy_change', {
        'protocol': protocol,
        'change': change,
        'new_apy': new_apy,
    })
