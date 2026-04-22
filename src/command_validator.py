# C:\Users\dbkr\workspace\newsletter-system\src\command_validator.py
# Status: 🟢 ACTIVE | Sprint: 1011 | Last Revised: 2026-04-02
# Owner: @CTO-Agent | Project: DAA Infinite Synthesis


"""
Command Validation & Sanitization Module

Validates commands against business rules:
- Subscriber exists and is in valid state
- No conflicting concurrent operations
- Rate limiting (prevent spam)
- State transition rules (can't resume if not paused, etc.)
"""

import logging
from typing import Dict, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
import asyncio
from collections import defaultdict

logger = logging.getLogger(__name__)


class SubscriberStatus(Enum):
    """Valid subscriber states"""
    ACTIVE = "active"
    PAUSED = "paused"
    UNSUBSCRIBED = "unsubscribed"
    PENDING_CONFIRMATION = "pending_confirmation"


@dataclass
class ValidationResult:
    """Result of command validation"""
    is_valid: bool
    error_message: Optional[str] = None
    warnings: list = None
    metadata: Dict = None
    
    def __post_init__(self):
        if self.warnings is None:
            self.warnings = []
        if self.metadata is None:
            self.metadata = {}


class SubscriberStateValidator:
    """Validates subscriber state and transitions"""
    
    # Valid state transitions
    STATE_TRANSITIONS = {
        SubscriberStatus.ACTIVE: [
            SubscriberStatus.PAUSED,
            SubscriberStatus.UNSUBSCRIBED,
        ],
        SubscriberStatus.PAUSED: [
            SubscriberStatus.ACTIVE,
            SubscriberStatus.UNSUBSCRIBED,
        ],
        SubscriberStatus.UNSUBSCRIBED: [],  # Terminal state
        SubscriberStatus.PENDING_CONFIRMATION: [
            SubscriberStatus.ACTIVE,
            SubscriberStatus.UNSUBSCRIBED,
        ],
    }
    
    def __init__(self, db_connection):
        """
        Initialize validator
        
        Args:
            db_connection: Database connection
        """
        self.db = db_connection
    
    def validate_subscribe(self, email: str) -> ValidationResult:
        """
        Validate subscribe command
        
        Args:
            email: Email address to subscribe
            
        Returns:
            ValidationResult with any issues
        """
        # Check if already subscribed
        subscriber = self._get_subscriber(email)
        
        if subscriber is None:
            # New subscriber - always valid
            return ValidationResult(
                is_valid=True,
                metadata={'action': 'create_new_subscriber'}
            )
        
        current_status = SubscriberStatus(subscriber['status'])
        
        if current_status == SubscriberStatus.ACTIVE:
            return ValidationResult(
                is_valid=True,
                warnings=["Already subscribed"],
                metadata={'action': 'already_subscribed', 'subscriber_id': subscriber['id']}
            )
        
        if current_status == SubscriberStatus.UNSUBSCRIBED:
            return ValidationResult(
                is_valid=True,
                warnings=["Re-subscribing after previous unsubscribe"],
                metadata={
                    'action': 'resubscribe',
                    'subscriber_id': subscriber['id'],
                    'unsubscribed_at': subscriber.get('unsubscribed_at')
                }
            )
        
        if current_status == SubscriberStatus.PAUSED:
            return ValidationResult(
                is_valid=True,
                warnings=["Resuming from paused state"],
                metadata={'action': 'resume_from_pause', 'subscriber_id': subscriber['id']}
            )
        
        return ValidationResult(is_valid=True)
    
    def validate_unsubscribe(self, email: str) -> ValidationResult:
        """
        Validate unsubscribe command
        
        Args:
            email: Email address to unsubscribe
            
        Returns:
            ValidationResult with any issues
        """
        subscriber = self._get_subscriber(email)
        
        if subscriber is None:
            return ValidationResult(
                is_valid=False,
                error_message=f"Subscriber not found: {email}"
            )
        
        current_status = SubscriberStatus(subscriber['status'])
        
        if current_status == SubscriberStatus.UNSUBSCRIBED:
            return ValidationResult(
                is_valid=True,
                warnings=["Already unsubscribed"],
                metadata={'action': 'already_unsubscribed', 'subscriber_id': subscriber['id']}
            )
        
        # Check for recent unsubscribe (within 1 day)
        if subscriber.get('unsubscribed_at'):
            time_since_unsub = datetime.utcnow() - subscriber['unsubscribed_at']
            if time_since_unsub < timedelta(days=1):
                return ValidationResult(
                    is_valid=True,
                    warnings=["Duplicate unsubscribe request within 24 hours"],
                    metadata={'action': 'duplicate_unsubscribe', 'subscriber_id': subscriber['id']}
                )
        
        return ValidationResult(
            is_valid=True,
            metadata={'action': 'unsubscribe', 'subscriber_id': subscriber['id']}
        )
    
    def validate_pause(self, email: str, pause_days: int) -> ValidationResult:
        """
        Validate pause command
        
        Args:
            email: Email address to pause
            pause_days: Number of days to pause
            
        Returns:
            ValidationResult with any issues
        """
        subscriber = self._get_subscriber(email)
        
        if subscriber is None:
            return ValidationResult(
                is_valid=False,
                error_message=f"Subscriber not found: {email}"
            )
        
        current_status = SubscriberStatus(subscriber['status'])
        
        if current_status == SubscriberStatus.UNSUBSCRIBED:
            return ValidationResult(
                is_valid=False,
                error_message="Cannot pause unsubscribed email"
            )
        
        if current_status == SubscriberStatus.PAUSED:
            return ValidationResult(
                is_valid=True,
                warnings=["Already paused"],
                metadata={'action': 'already_paused', 'subscriber_id': subscriber['id']}
            )
        
        # Validate pause duration
        if pause_days < 1 or pause_days > 365:
            return ValidationResult(
                is_valid=False,
                error_message=f"Invalid pause duration: {pause_days}. Must be 1-365 days."
            )
        
        return ValidationResult(
            is_valid=True,
            metadata={
                'action': 'pause',
                'subscriber_id': subscriber['id'],
                'pause_days': pause_days,
                'resume_at': datetime.utcnow() + timedelta(days=pause_days)
            }
        )
    
    def validate_resume(self, email: str) -> ValidationResult:
        """
        Validate resume command
        
        Args:
            email: Email address to resume
            
        Returns:
            ValidationResult with any issues
        """
        subscriber = self._get_subscriber(email)
        
        if subscriber is None:
            return ValidationResult(
                is_valid=False,
                error_message=f"Subscriber not found: {email}"
            )
        
        current_status = SubscriberStatus(subscriber['status'])
        
        if current_status == SubscriberStatus.ACTIVE:
            return ValidationResult(
                is_valid=True,
                warnings=["Already active"],
                metadata={'action': 'already_active', 'subscriber_id': subscriber['id']}
            )
        
        if current_status == SubscriberStatus.UNSUBSCRIBED:
            return ValidationResult(
                is_valid=False,
                error_message="Cannot resume unsubscribed email"
            )
        
        return ValidationResult(
            is_valid=True,
            metadata={'action': 'resume', 'subscriber_id': subscriber['id']}
        )
    
    def _get_subscriber(self, email: str) -> Optional[Dict]:
        """Retrieve subscriber from database"""
        try:
            cursor = self.db.cursor()
            cursor.execute("""
                SELECT id, email, status, unsubscribed_at
                FROM subscribers
                WHERE LOWER(email) = LOWER(%s)
            """, (email,))
            
            result = cursor.fetchone()
            
            if result:
                return {
                    'id': result[0],
                    'email': result[1],
                    'status': result[2],
                    'unsubscribed_at': result[3]
                }
            
            return None
        
        except Exception as e:
            logger.error(f"Error retrieving subscriber {email}: {e}")
            raise


class RateLimiter:
    """Rate limiting to prevent spam and abuse"""
    
    def __init__(self, max_commands_per_hour: int = 100):
        """
        Initialize rate limiter
        
        Args:
            max_commands_per_hour: Max commands per email per hour
        """
        self.max_commands = max_commands_per_hour
        self.command_history = defaultdict(list)  # email -> [timestamps]
    
    def is_rate_limited(self, email: str) -> Tuple[bool, Optional[str]]:
        """
        Check if email is rate limited
        
        Args:
            email: Email address
            
        Returns:
            Tuple of (is_limited, error_message)
        """
        now = datetime.utcnow()
        one_hour_ago = now - timedelta(hours=1)
        
        # Prune old commands
        recent_commands = [
            ts for ts in self.command_history[email]
            if ts > one_hour_ago
        ]
        
        self.command_history[email] = recent_commands
        
        if len(recent_commands) >= self.max_commands:
            return True, f"Rate limit exceeded: max {self.max_commands} commands/hour"
        
        return False, None
    
    def record_command(self, email: str):
        """Record a command from email"""
        self.command_history[email].append(datetime.utcnow())
    
    def get_rate_limit_status(self, email: str) -> Dict:
        """Get rate limit status for email"""
        now = datetime.utcnow()
        one_hour_ago = now - timedelta(hours=1)
        
        recent = len([
            ts for ts in self.command_history[email]
            if ts > one_hour_ago
        ])
        
        return {
            'email': email,
            'commands_this_hour': recent,
            'limit': self.max_commands,
            'remaining': max(0, self.max_commands - recent)
        }


class ConflictDetector:
    """Detects conflicting concurrent commands"""
    
    def __init__(self, db_connection, conflict_window_seconds: int = 60):
        """
        Initialize conflict detector
        
        Args:
            db_connection: Database connection
            conflict_window_seconds: Consider operations within this window as concurrent
        """
        self.db = db_connection
        self.conflict_window = conflict_window_seconds
    
    def check_conflicts(self, email: str, new_operation: str) -> Tuple[bool, Optional[str]]:
        """
        Check for conflicting recent operations
        
        Args:
            email: Email address
            new_operation: Operation to check (subscribe, unsubscribe, pause, resume)
            
        Returns:
            Tuple of (has_conflict, conflict_message)
        """
        try:
            cursor = self.db.cursor()
            
            # Find recent operations on this email
            cursor.execute("""
                SELECT operation, created_at, id
                FROM audit_log
                WHERE subscriber_id = (
                    SELECT id FROM subscribers WHERE LOWER(email) = LOWER(%s)
                )
                AND created_at > NOW() - INTERVAL '%s seconds'
                ORDER BY created_at DESC
                LIMIT 5
            """, (email, self.conflict_window))
            
            recent_ops = cursor.fetchall()
            
            # Check for conflicts
            conflicting_ops = {
                'subscribe': ['unsubscribe'],
                'unsubscribe': ['subscribe', 'resume'],
                'pause': ['resume', 'unsubscribe'],
                'resume': ['pause', 'unsubscribe'],
            }
            
            conflicts = conflicting_ops.get(new_operation, [])
            
            for op, timestamp, audit_id in recent_ops:
                if op in conflicts:
                    time_diff = (datetime.utcnow() - timestamp).total_seconds()
                    return True, f"Conflicting operation '{op}' detected {time_diff:.0f}s ago"
            
            return False, None
        
        except Exception as e:
            logger.error(f"Error checking conflicts for {email}: {e}")
            # Don't block on error - return no conflict
            return False, None


class CommandValidator:
    """Main validator orchestrating all validation checks"""
    
    def __init__(self, db_connection, rate_limit_per_hour: int = 100):
        """
        Initialize command validator
        
        Args:
            db_connection: Database connection
            rate_limit_per_hour: Max commands per email per hour
        """
        self.db = db_connection
        self.state_validator = SubscriberStateValidator(db_connection)
        self.rate_limiter = RateLimiter(max_commands_per_hour=rate_limit_per_hour)
        self.conflict_detector = ConflictDetector(db_connection)
    
    def validate_command(
        self,
        email: str,
        command: str,
        arguments: Dict = None
    ) -> ValidationResult:
        """
        Validate command comprehensively
        
        Args:
            email: Email address
            command: Command type (subscribe, unsubscribe, pause, resume, etc.)
            arguments: Command arguments
            
        Returns:
            ValidationResult with validation outcome
        """
        if arguments is None:
            arguments = {}
        
        # Check rate limiting
        is_limited, rate_error = self.rate_limiter.is_rate_limited(email)
        if is_limited:
            return ValidationResult(
                is_valid=False,
                error_message=rate_error
            )
        
        # Check for conflicts
        has_conflict, conflict_msg = self.conflict_detector.check_conflicts(email, command)
        if has_conflict:
            return ValidationResult(
                is_valid=False,
                error_message=conflict_msg
            )
        
        # Validate based on command type
        if command == 'subscribe':
            result = self.state_validator.validate_subscribe(email)
        elif command == 'unsubscribe':
            result = self.state_validator.validate_unsubscribe(email)
        elif command == 'pause':
            pause_days = arguments.get('pause_days', 7)
            result = self.state_validator.validate_pause(email, pause_days)
        elif command == 'resume':
            result = self.state_validator.validate_resume(email)
        else:
            result = ValidationResult(
                is_valid=False,
                error_message=f"Unknown command: {command}"
            )
        
        # Record command if validation passed
        if result.is_valid:
            self.rate_limiter.record_command(email)
        
        return result
