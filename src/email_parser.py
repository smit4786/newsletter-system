# C:\Users\dbkr\workspace\newsletter-system\src\email_parser.py
# Status: 🟢 ACTIVE | Sprint: 1011 | Last Revised: 2026-04-02
# Owner: @CTO-Agent | Project: DAA Infinite Synthesis


"""
Email Parser Module

Extracts commands from inbound email replies using pattern matching and NLP.
Handles multi-line commands, variations, and edge cases.

Supports commands:
- subscribe [newsletter_names]
- unsubscribe [newsletter_names]
- pause [duration_days]
- resume
- update-preferences [json_config]
- list-newsletters
"""

import re
import logging
import email
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from enum import Enum
from datetime import datetime
import json

logger = logging.getLogger(__name__)


class EmailCommand(Enum):
    """Supported email commands"""
    SUBSCRIBE = "subscribe"
    UNSUBSCRIBE = "unsubscribe"
    PAUSE = "pause"
    RESUME = "resume"
    UPDATE_PREFERENCES = "update_preferences"
    LIST_NEWSLETTERS = "list_newsletters"
    HELP = "help"
    INVALID = "invalid"


@dataclass
class ParsedCommand:
    """Result of parsing an email command"""
    command: EmailCommand
    confidence: float  # 0.0-1.0
    raw_text: str
    arguments: Dict = None
    error_message: Optional[str] = None
    parsing_hints: List[str] = None
    
    def __post_init__(self):
        if self.arguments is None:
            self.arguments = {}
        if self.parsing_hints is None:
            self.parsing_hints = []
    
    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization"""
        return {
            'command': self.command.value,
            'confidence': self.confidence,
            'raw_text': self.raw_text,
            'arguments': self.arguments,
            'error_message': self.error_message,
            'parsing_hints': self.parsing_hints
        }


class EmailParser:
    """Parses email bodies to extract newsletter commands"""
    
    # Command patterns (order matters: most specific first)
    COMMAND_PATTERNS = {
        EmailCommand.UNSUBSCRIBE: [
            r'^\s*unsubscribe\s*(?:all)?\s*$',
            r'^\s*stop\s+all\s+emails?\s*$',
            r'^\s*remove\s+me\s*$',
            r'^\s*no\s+more\s+emails?\s*$',
            r'^\s*quit\s*$',
        ],
        EmailCommand.SUBSCRIBE: [
            r'^\s*subscribe\s+to\s+(.+?)$',
            r'^\s*subscribe\s+(?:in)\s+(.+?)$',
            r'^\s*add\s+me\s+to\s+(.+?)$',
            r'^\s*join\s+(.+?)$',
        ],
        EmailCommand.PAUSE: [
            r'^\s*pause\s+(?:for\s+)?(\d+)\s*(?:days?|d)?\s*$',
            r'^\s*mute\s+(?:for\s+)?(\d+)\s*(?:days?|d)?\s*$',
            r'^\s*pause\s*$',
        ],
        EmailCommand.RESUME: [
            r'^\s*resume\s*$',
            r'^\s*unpause\s*$',
            r'^\s*unmute\s*$',
            r'^\s*reactivate\s*$',
        ],
        EmailCommand.UPDATE_PREFERENCES: [
            r'^\s*(?:update|set)\s+(?:preferences|settings)\s*:\s*(.+?)$',
            r'^\s*preferences\s*:\s*(.+?)$',
        ],
        EmailCommand.LIST_NEWSLETTERS: [
            r'^\s*list\s+(?:available\s+)?newsletters?\s*$',
            r'^\s*show\s+(?:available\s+)?newsletters?\s*$',
            r'^\s*what\s+newsletters?\s+(?:are\s+)?available\s*\??\s*$',
        ],
        EmailCommand.HELP: [
            r'^\s*help\s*$',
            r'^\s*commands?\s*$',
            r'^\s*what\s+can\s+i\s+do\s*\??\s*$',
        ]
    }
    
    def __init__(self, normalize_case: bool = True, fuzzy_match: bool = True):
        """
        Initialize parser
        
        Args:
            normalize_case: Convert input to lowercase for matching
            fuzzy_match: Enable fuzzy matching for common misspellings
        """
        self.normalize_case = normalize_case
        self.fuzzy_match = fuzzy_match
        self.misspelling_map = {
            'unsubribe': 'unsubscribe',
            'unsibscribe': 'unsubscribe',
            'unsibscribe': 'unsubscribe',
            'subscibe': 'subscribe',
            'prefences': 'preferences',
            'preferances': 'preferences',
        }
    
    def extract_command_text(self, email_body: str) -> str:
        """
        Extract command text from email body
        
        Removes quotes, signatures, and noise to find core command.
        
        Args:
            email_body: Full email body text
            
        Returns:
            Cleaned command text
        """
        lines = email_body.split('\n')
        command_lines = []
        
        for line in lines:
            # Skip common email markers
            if line.strip().startswith('>') or line.strip().startswith('|'):
                # Quoted text
                continue
            if re.match(r'^\s*--\s*$', line):
                # Signature separator
                break
            if line.strip().startswith('On ') and 'wrote:' in line:
                # Gmail-style quote header
                break
            if re.match(r'^\s*From:\s*', line, re.IGNORECASE):
                # From header in body
                break
            
            # Collect non-empty lines
            if line.strip():
                command_lines.append(line.strip())
        
        # Take first non-empty line(s) as command
        command_text = ' '.join(command_lines[:3])  # Usually command is first few lines
        
        return command_text
    
    def parse(self, email_body: str) -> ParsedCommand:
        """
        Parse email body and extract command
        
        Args:
            email_body: Full email body text
            
        Returns:
            ParsedCommand with parsed command, arguments, and confidence
        """
        # Extract and clean command text
        command_text = self.extract_command_text(email_body)
        original_text = command_text
        
        if not command_text:
            return ParsedCommand(
                command=EmailCommand.INVALID,
                confidence=0.0,
                raw_text=original_text,
                error_message="No command text found in email"
            )
        
        # Normalize for matching
        if self.normalize_case:
            command_text = command_text.lower()
        
        # Fix common misspellings
        if self.fuzzy_match:
            for misspelled, correct in self.misspelling_map.items():
                command_text = re.sub(rf'\b{misspelled}\b', correct, command_text)
        
        # Try to match command patterns
        for cmd_enum, patterns in self.COMMAND_PATTERNS.items():
            for pattern in patterns:
                match = re.search(pattern, command_text, re.IGNORECASE | re.MULTILINE)
                if match:
                    # Extract command-specific arguments
                    args = self._extract_arguments(cmd_enum, match, command_text)
                    confidence = self._calculate_confidence(cmd_enum, match)
                    
                    return ParsedCommand(
                        command=cmd_enum,
                        confidence=confidence,
                        raw_text=original_text,
                        arguments=args,
                        parsing_hints=[pattern]
                    )
        
        # No match found
        return ParsedCommand(
            command=EmailCommand.INVALID,
            confidence=0.0,
            raw_text=original_text,
            error_message=f"Command not recognized: '{original_text}'",
            parsing_hints=self._suggest_commands(command_text)
        )
    
    def _extract_arguments(self, command: EmailCommand, match, full_text: str) -> Dict:
        """Extract command-specific arguments"""
        args = {}
        
        try:
            if command == EmailCommand.SUBSCRIBE and match.groups():
                newsletter_names = match.group(1).strip()
                args['newsletter_names'] = [n.strip() for n in newsletter_names.split(',')]
            
            elif command == EmailCommand.PAUSE and match.groups():
                pause_days = match.group(1)
                args['pause_days'] = int(pause_days) if pause_days else 7
            
            elif command == EmailCommand.UPDATE_PREFERENCES and match.groups():
                prefs_text = match.group(1).strip()
                try:
                    # Try to parse as JSON
                    args['preferences'] = json.loads(prefs_text)
                except json.JSONDecodeError:
                    # Fall back to key=value parsing
                    args['preferences'] = self._parse_key_value_prefs(prefs_text)
            
            elif command == EmailCommand.UNSUBSCRIBE and match.groups():
                if len(match.groups()) > 0 and match.group(1):
                    newsletter_names = match.group(1).strip()
                    args['newsletter_names'] = [n.strip() for n in newsletter_names.split(',')]
        
        except (ValueError, IndexError, json.JSONDecodeError) as e:
            logger.warning(f"Error extracting arguments for {command}: {e}")
        
        return args
    
    def _parse_key_value_prefs(self, prefs_text: str) -> Dict:
        """Parse key=value format preferences"""
        prefs = {}
        pairs = re.findall(r'(\w+)\s*=\s*([^,]+)', prefs_text)
        for key, value in pairs:
            prefs[key.lower()] = value.strip()
        return prefs
    
    def _calculate_confidence(self, command: EmailCommand, match) -> float:
        """Calculate confidence score for matched command"""
        confidence = 0.8  # Base confidence for pattern match
        
        # Boost confidence if groups were captured (more specific match)
        if match.groups():
            confidence += 0.1
        
        # For INVALID command, confidence is 0
        if command == EmailCommand.INVALID:
            confidence = 0.0
        
        return min(confidence, 1.0)
    
    def _suggest_commands(self, text: str) -> List[str]:
        """Suggest valid commands based on failed parse"""
        suggestions = []
        
        text_lower = text.lower()
        
        if any(word in text_lower for word in ['unsub', 'stop', 'remove', 'quit']):
            suggestions.append("Did you mean: unsubscribe")
        
        if any(word in text_lower for word in ['sub', 'join', 'add', 'sign']):
            suggestions.append("Did you mean: subscribe [newsletter_name]")
        
        if any(word in text_lower for word in ['pause', 'mute', 'stop', 'hold']):
            suggestions.append("Did you mean: pause [days]")
        
        if any(word in text_lower for word in ['resume', 'unpause', 'unmute', 'start']):
            suggestions.append("Did you mean: resume")
        
        if any(word in text_lower for word in ['list', 'show', 'what', 'available']):
            suggestions.append("Did you mean: list-newsletters")
        
        if any(word in text_lower for word in ['help', 'command', 'options']):
            suggestions.append("Did you mean: help")
        
        return suggestions


class EmailCommandValidator:
    """Validates parsed commands before processing"""
    
    def __init__(self):
        self.validation_rules = {
            EmailCommand.SUBSCRIBE: self._validate_subscribe,
            EmailCommand.UNSUBSCRIBE: self._validate_unsubscribe,
            EmailCommand.PAUSE: self._validate_pause,
            EmailCommand.RESUME: self._validate_resume,
            EmailCommand.UPDATE_PREFERENCES: self._validate_preferences,
            EmailCommand.LIST_NEWSLETTERS: self._validate_list,
        }
    
    def validate(self, parsed_cmd: ParsedCommand) -> Tuple[bool, Optional[str]]:
        """
        Validate parsed command for safety/correctness
        
        Args:
            parsed_cmd: ParsedCommand from parser
            
        Returns:
            Tuple of (is_valid, error_message)
        """
        if parsed_cmd.command == EmailCommand.INVALID:
            return False, parsed_cmd.error_message
        
        if parsed_cmd.confidence < 0.5:
            return False, f"Low confidence ({parsed_cmd.confidence:.0%}) - command unclear"
        
        validator = self.validation_rules.get(parsed_cmd.command)
        if validator:
            return validator(parsed_cmd)
        
        return True, None
    
    def _validate_subscribe(self, cmd: ParsedCommand) -> Tuple[bool, Optional[str]]:
        """Validate subscribe command"""
        if 'newsletter_names' not in cmd.arguments:
            return False, "Subscribe requires newsletter name(s). Example: subscribe Daily News, Tech Updates"
        
        newsletters = cmd.arguments.get('newsletter_names', [])
        if not isinstance(newsletters, list) or len(newsletters) == 0:
            return False, "Invalid newsletter list"
        
        # Validate newsletter names (alphanumeric + space/dash)
        for name in newsletters:
            if not re.match(r'^[a-zA-Z0-9\s\-]+$', name):
                return False, f"Invalid newsletter name: {name}"
        
        return True, None
    
    def _validate_unsubscribe(self, cmd: ParsedCommand) -> Tuple[bool, Optional[str]]:
        """Validate unsubscribe command"""
        return True, None  # Unsubscribe is always valid
    
    def _validate_pause(self, cmd: ParsedCommand) -> Tuple[bool, Optional[str]]:
        """Validate pause command"""
        pause_days = cmd.arguments.get('pause_days', 7)
        
        if not isinstance(pause_days, int):
            return False, "Pause duration must be a number of days"
        
        if pause_days < 1 or pause_days > 365:
            return False, "Pause duration must be between 1 and 365 days"
        
        return True, None
    
    def _validate_resume(self, cmd: ParsedCommand) -> Tuple[bool, Optional[str]]:
        """Validate resume command"""
        return True, None
    
    def _validate_preferences(self, cmd: ParsedCommand) -> Tuple[bool, Optional[str]]:
        """Validate preferences update command"""
        if 'preferences' not in cmd.arguments:
            return False, "No preferences specified"
        
        prefs = cmd.arguments.get('preferences', {})
        
        # Allowed preference keys
        allowed_keys = {'format', 'frequency', 'digest', 'timezone', 'language'}
        
        for key in prefs.keys():
            if key.lower() not in allowed_keys:
                return False, f"Unknown preference key: {key}"
        
        # Validate format
        if 'format' in prefs:
            if prefs['format'].lower() not in ['html', 'text', 'markdown']:
                return False, "Format must be: html, text, or markdown"
        
        # Validate frequency
        if 'frequency' in prefs:
            if prefs['frequency'].lower() not in ['daily', 'weekly', 'biweekly', 'monthly']:
                return False, "Frequency must be: daily, weekly, biweekly, or monthly"
        
        return True, None
    
    def _validate_list(self, cmd: ParsedCommand) -> Tuple[bool, Optional[str]]:
        """Validate list-newsletters command"""
        return True, None
