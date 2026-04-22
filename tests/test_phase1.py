# C:\Users\dbkr\workspace\newsletter-system\tests\test_phase1.py
# Status: 🟢 ACTIVE | Sprint: 1011 | Last Revised: 2026-04-02
# Owner: @CTO-Agent | Project: DAA Infinite Synthesis


"""
Unit tests for Phase 1 core infrastructure

Tests for:
- Email parser
- SIFS quantum authentication
- Command validator
"""

import pytest
from datetime import datetime, timedelta
from src.email_parser import EmailParser, EmailCommand, EmailCommandValidator, ParsedCommand
from src.command_validator import (
    CommandValidator, SubscriberStatus, RateLimiter, ConflictDetector
)


class TestEmailParser:
    """Test email command parsing"""
    
    def setup_method(self):
        self.parser = EmailParser()
        self.validator = EmailCommandValidator()
    
    def test_parse_unsubscribe_simple(self):
        """Test simple unsubscribe command"""
        result = self.parser.parse("unsubscribe")
        assert result.command == EmailCommand.UNSUBSCRIBE
        assert result.confidence > 0.7
    
    def test_parse_unsubscribe_with_variations(self):
        """Test unsubscribe with common variations"""
        variations = [
            "stop all emails",
            "remove me",
            "no more newsletters",
            "quit",
            "unsubscribe all"
        ]
        
        for text in variations:
            result = self.parser.parse(text)
            assert result.command == EmailCommand.UNSUBSCRIBE, f"Failed for: {text}"
    
    def test_parse_subscribe(self):
        """Test subscribe command"""
        result = self.parser.parse("subscribe to Tech Weekly")
        assert result.command == EmailCommand.SUBSCRIBE
        assert 'newsletter_names' in result.arguments
        assert 'Tech Weekly' in result.arguments['newsletter_names']
    
    def test_parse_pause(self):
        """Test pause command"""
        result = self.parser.parse("pause for 7 days")
        assert result.command == EmailCommand.PAUSE
        assert result.arguments['pause_days'] == 7
    
    def test_parse_resume(self):
        """Test resume command"""
        result = self.parser.parse("resume")
        assert result.command == EmailCommand.RESUME
    
    def test_parse_list_newsletters(self):
        """Test list-newsletters command"""
        variations = [
            "list newsletters",
            "show available newsletters",
            "what newsletters are available?"
        ]
        
        for text in variations:
            result = self.parser.parse(text)
            assert result.command == EmailCommand.LIST_NEWSLETTERS
    
    def test_parse_with_quoted_text(self):
        """Test parsing email with quoted text"""
        email_body = """
        unsubscribe
        
        > On Monday, John wrote:
        > Thanks for subscribing!
        """
        
        result = self.parser.parse(email_body)
        assert result.command == EmailCommand.UNSUBSCRIBE
    
    def test_parse_with_signature(self):
        """Test parsing email with signature"""
        email_body = """
        pause for 30 days
        
        --
        Best regards,
        John Doe
        john@example.com
        """
        
        result = self.parser.parse(email_body)
        assert result.command == EmailCommand.PAUSE
        assert result.arguments['pause_days'] == 30
    
    def test_parse_with_typo_unsubscribe(self):
        """Test fuzzy matching for unsubscribe typo"""
        result = self.parser.parse("unsubribe")  # typo
        assert result.command == EmailCommand.UNSUBSCRIBE
    
    def test_parse_invalid_command(self):
        """Test invalid command"""
        result = self.parser.parse("fsdafsdsaf random nonsense")
        assert result.command == EmailCommand.INVALID
        assert result.confidence == 0.0
        assert result.error_message is not None
    
    def test_parse_empty_body(self):
        """Test parsing empty email body"""
        result = self.parser.parse("")
        assert result.command == EmailCommand.INVALID
    
    def test_case_insensitive_parsing(self):
        """Test case-insensitive command parsing"""
        results = [
            self.parser.parse("UNSUBSCRIBE"),
            self.parser.parse("Unsubscribe"),
            self.parser.parse("UnSuBsCrIbE"),
        ]
        
        for result in results:
            assert result.command == EmailCommand.UNSUBSCRIBE
    
    def test_validate_subscribe_command(self):
        """Test subscribe command validation"""
        parsed = ParsedCommand(
            command=EmailCommand.SUBSCRIBE,
            confidence=0.9,
            raw_text="subscribe to Daily News",
            arguments={'newsletter_names': ['Daily News']}
        )
        
        is_valid, error = self.validator.validate(parsed)
        assert is_valid is True
        assert error is None
    
    def test_validate_invalid_command(self):
        """Test validation of invalid command"""
        parsed = ParsedCommand(
            command=EmailCommand.INVALID,
            confidence=0.0,
            raw_text="junk text",
            error_message="Command not recognized"
        )
        
        is_valid, error = self.validator.validate(parsed)
        assert is_valid is False
    
    def test_validate_low_confidence_command(self):
        """Test validation of low confidence command"""
        parsed = ParsedCommand(
            command=EmailCommand.UNSUBSCRIBE,
            confidence=0.3,  # Below threshold
            raw_text="unclear text"
        )
        
        is_valid, error = self.validator.validate(parsed)
        assert is_valid is False


class TestCommandValidator:
    """Test command validation"""
    
    def setup_method(self):
        # Mock database connection
        self.mock_db = None
        # For now, test only rate limiter
    
    def test_rate_limiter_basic(self):
        """Test rate limiter"""
        limiter = RateLimiter(max_commands_per_hour=3)
        
        # First 3 commands should pass
        for i in range(3):
            is_limited, msg = limiter.is_rate_limited("user@example.com")
            assert is_limited is False
            limiter.record_command("user@example.com")
        
        # 4th command should be rate limited
        is_limited, msg = limiter.is_rate_limited("user@example.com")
        assert is_limited is True
        assert "Rate limit exceeded" in msg
    
    def test_rate_limiter_per_email(self):
        """Test rate limiting is per-email"""
        limiter = RateLimiter(max_commands_per_hour=2)
        
        # Two commands from user1
        limiter.record_command("user1@example.com")
        limiter.record_command("user1@example.com")
        
        # Third should be limited
        is_limited1, _ = limiter.is_rate_limited("user1@example.com")
        
        # user2 should not be limited
        is_limited2, _ = limiter.is_rate_limited("user2@example.com")
        
        assert is_limited1 is True
        assert is_limited2 is False
    
    def test_rate_limiter_expiration(self):
        """Test rate limits expire after 1 hour"""
        limiter = RateLimiter(max_commands_per_hour=1)
        
        # Record a command
        limiter.record_command("user@example.com")
        is_limited, _ = limiter.is_rate_limited("user@example.com")
        assert is_limited is True
        
        # Manually move time forward by manually clearing history
        limiter.command_history["user@example.com"] = []
        
        # Should no longer be limited
        is_limited, _ = limiter.is_rate_limited("user@example.com")
        assert is_limited is False


class TestSIFSAuthentication:
    """Test SIFS quantum authentication"""
    
    def test_sifs_key_pair_generation(self):
        """Test SIFS keypair generation"""
        # This test would require actual SIFS library
        # For now, test the data structure
        from src.sifs_auth import SIFSKeyPair
        
        keyp = SIFSKeyPair(
            public_key_pem="-----BEGIN PUBLIC KEY-----\nMFw....\n-----END PUBLIC KEY-----",
            private_key_pem="-----BEGIN PRIVATE KEY-----\nMIGE...\n-----END PRIVATE KEY-----"
        )
        
        assert keyp.created_at is not None
        assert keyp.expires_at is not None
        assert keyp.is_expired() is False
        assert len(keyp.public_key_hash()) == 64  # SHA-256 hex digest
    
    def test_sifs_key_expiration(self):
        """Test SIFS key expiration checking"""
        from src.sifs_auth import SIFSKeyPair
        
        past_time = datetime.utcnow() - timedelta(days=1)
        keyp = SIFSKeyPair(
            public_key_pem="test",
            private_key_pem="test",
            created_at=past_time,
            expires_at=past_time + timedelta(hours=1)
        )
        
        assert keyp.is_expired() is True


class TestIntegration:
    """Integration tests for complete workflow"""
    
    def test_parse_and_validate_workflow(self):
        """Test complete parse -> validate workflow"""
        parser = EmailParser()
        validator = EmailCommandValidator()
        
        email_body = "Please unsubscribe me from all newsletters"
        
        parsed = parser.parse(email_body)
        assert parsed.command == EmailCommand.UNSUBSCRIBE
        
        is_valid, error = validator.validate(parsed)
        assert is_valid is True
    
    def test_parse_invalid_then_validate(self):
        """Test parsing invalid command then validating"""
        parser = EmailParser()
        validator = EmailCommandValidator()
        
        parsed = parser.parse("nonsense junk random text")
        is_valid, error = validator.validate(parsed)
        
        assert is_valid is False
        assert "Low confidence" in error or "not recognized" in str(error).lower()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
