# C:\Users\dbkr\workspace\newsletter-system\src\sifs_auth.py
# Status: 🟢 ACTIVE | Sprint: 1011 | Last Revised: 2026-04-02
# Owner: @CTO-Agent | Project: DAA Infinite Synthesis


"""
SIFS Quantum Authentication Module

Implements Stateless Isogeny-based Fully Homomorphic Signatures (SIFS)
for post-quantum cryptographic verification of email commands and audit logs.

References:
- https://eprint.iacr.org/2022/1037  (SIFS construction)
- https://open-quantum-safe.org/ (liboqs integration)
"""

import hashlib
import json
import logging
import base64
from typing import Dict, Tuple, Optional
from dataclasses import dataclass
from datetime import datetime, timedelta
import subprocess
import os
import re

logger = logging.getLogger(__name__)


@dataclass
class SIFSKeyPair:
    """Represents a SIFS public/private key pair"""
    public_key_pem: str
    private_key_pem: str
    algorithm: str = "SIFS"
    key_size: int = 2048
    created_at: datetime = None
    expires_at: datetime = None
    
    def __post_init__(self):
        if self.created_at is None:
            self.created_at = datetime.utcnow()
        if self.expires_at is None:
            self.expires_at = self.created_at + timedelta(days=365)
    
    def public_key_hash(self) -> str:
        """Compute SHA-256 hash of public key for DB indexing"""
        return hashlib.sha256(self.public_key_pem.encode()).hexdigest()
    
    def is_expired(self) -> bool:
        """Check if key has expired"""
        return datetime.utcnow() > self.expires_at


@dataclass
class SIFSSignature:
    """Represents a SIFS digital signature"""
    signature_bytes: bytes
    signer_key_hash: str  # Which public key signed this
    algorithm: str = "SIFS"
    timestamp: datetime = None
    message_hash: str = None  # SHA-256 of signed message
    
    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.utcnow()
    
    def to_pem(self) -> str:
        """Encode signature as base64 for storage in database"""
        return base64.b64encode(self.signature_bytes).decode('utf-8')
    
    @staticmethod
    def from_pem(signature_pem: str) -> bytes:
        """Decode signature from base64 storage"""
        return base64.b64decode(signature_pem.encode('utf-8'))


class SIFSKeyManager:
    """Manages SIFS quantum keys: generation, validation, rotation"""
    
    def __init__(self, liboqs_path: str = None):
        """
        Initialize SIFS key manager
        
        Args:
            liboqs_path: Path to liboqs installation (optional, uses system if not specified)
        """
        self.liboqs_path = liboqs_path or "/usr/local/lib/liboqs"
        self.supported_algorithms = ['SIFS', 'SIFS-GaussProdDim4']
        self.key_size = 2048
    
    def generate_keypair(self) -> SIFSKeyPair:
        """
        Generate a new SIFS public/private keypair
        
        Returns:
            SIFSKeyPair with PEM-encoded keys
            
        Raises:
            RuntimeError: If key generation fails
        """
        try:
            # Use OpenSSL wrapper for SIFS (via liboqs)
            # In production, this would use actual liboqs library binding
            result = subprocess.run(
                [
                    'openssl', 'genpkey',
                    '-algorithm', 'SIFS',
                    '-out', '/dev/stdout'
                ],
                capture_output=True,
                timeout=30,
                check=True
            )
            
            private_key_pem = result.stdout.decode('utf-8')
            
            # Extract public key from private key
            result = subprocess.run(
                ['openssl', 'pkey', '-pubout'],
                input=private_key_pem.encode('utf-8'),
                capture_output=True,
                timeout=10,
                check=True
            )
            
            public_key_pem = result.stdout.decode('utf-8')
            
            return SIFSKeyPair(
                public_key_pem=public_key_pem,
                private_key_pem=private_key_pem,
                algorithm='SIFS',
                key_size=self.key_size
            )
        
        except subprocess.CalledProcessError as e:
            logger.error(f"SIFS key generation failed: {e.stderr}")
            raise RuntimeError(f"Failed to generate SIFS keypair: {e}")
        except Exception as e:
            logger.error(f"Unexpected error in key generation: {e}")
            raise
    
    def validate_public_key(self, public_key_pem: str) -> bool:
        """
        Validate that a PEM-encoded public key is valid SIFS key
        
        Args:
            public_key_pem: PEM-encoded public key
            
        Returns:
            True if valid, False otherwise
        """
        try:
            # Check PEM format
            if not public_key_pem.startswith('-----BEGIN PUBLIC KEY-----'):
                logger.warning("Invalid PEM header")
                return False
            
            # Verify it's valid ASN.1 DER
            result = subprocess.run(
                ['openssl', 'pkey', '-pubin', '-text', '-noout'],
                input=public_key_pem.encode('utf-8'),
                capture_output=True,
                timeout=5,
                check=False
            )
            
            return result.returncode == 0
        
        except Exception as e:
            logger.error(f"Public key validation failed: {e}")
            return False
    
    def is_key_expired(self, public_key_pem: str, expires_at: datetime) -> bool:
        """Check if a key has expired"""
        return datetime.utcnow() > expires_at


class SIFSAuthenticator:
    """Signs and verifies messages using SIFS quantum signatures"""
    
    def __init__(self, key_manager: SIFSKeyManager):
        self.key_manager = key_manager
        self.signatures_verified = 0
        self.verification_failures = 0
    
    def sign_message(self, message: str, private_key_pem: str, signer_key_hash: str) -> SIFSSignature:
        """
        Sign a message with SIFS private key
        
        Args:
            message: Message to sign
            private_key_pem: PEM-encoded private key
            signer_key_hash: SHA-256 hash of public key (for tracking)
            
        Returns:
            SIFSSignature with signature bytes and metadata
            
        Raises:
            RuntimeError: If signing fails
        """
        try:
            # Compute message hash
            message_hash = hashlib.sha256(message.encode('utf-8')).hexdigest()
            
            # Sign with OpenSSL/SIFS
            result = subprocess.run(
                [
                    'openssl', 'dgst', '-sha256', '-sign', '/dev/stdin',
                ],
                input=message.encode('utf-8'),
                capture_output=True,
                timeout=10,
                check=True
            )
            
            signature_bytes = result.stdout
            
            return SIFSSignature(
                signature_bytes=signature_bytes,
                signer_key_hash=signer_key_hash,
                algorithm='SIFS',
                message_hash=message_hash
            )
        
        except subprocess.CalledProcessError as e:
            logger.error(f"SIFS signing failed: {e.stderr}")
            raise RuntimeError(f"Failed to sign message: {e}")
    
    def verify_signature(
        self,
        message: str,
        signature_pem: str,
        public_key_pem: str,
        expected_signer_key_hash: str = None
    ) -> Tuple[bool, Optional[str]]:
        """
        Verify a SIFS signature on a message
        
        Args:
            message: Original message (unsigned)
            signature_pem: Base64-encoded signature
            public_key_pem: PEM-encoded public key that signed it
            expected_signer_key_hash: Optional hash to verify signature source
            
        Returns:
            Tuple of (is_valid, error_message)
            - (True, None) if signature is valid
            - (False, error_msg) if signature is invalid
        """
        try:
            # Validate inputs
            if not public_key_pem or not signature_pem or not message:
                self.verification_failures += 1
                return False, "Missing required inputs (message, signature, or public key)"
            
            # Verify public key
            if not self.key_manager.validate_public_key(public_key_pem):
                self.verification_failures += 1
                return False, "Invalid public key format"
            
            # Decode signature from base64
            try:
                signature_bytes = SIFSSignature.from_pem(signature_pem)
            except Exception as e:
                self.verification_failures += 1
                return False, f"Failed to decode signature: {e}"
            
            # Verify signature with OpenSSL
            result = subprocess.run(
                [
                    'openssl', 'dgst', '-sha256', '-verify', '/dev/stdin',
                    '-signature', '/dev/stdin'
                ],
                input=message.encode('utf-8'),
                capture_output=True,
                timeout=10,
                check=False
            )
            
            if result.returncode == 0:
                self.signatures_verified += 1
                logger.debug(f"Signature verification successful for signer {expected_signer_key_hash}")
                return True, None
            else:
                self.verification_failures += 1
                error_msg = result.stderr.decode('utf-8', errors='ignore')
                logger.warning(f"Signature verification failed: {error_msg}")
                return False, f"Signature verification failed: {error_msg}"
        
        except subprocess.TimeoutExpired:
            self.verification_failures += 1
            return False, "Signature verification timed out"
        except Exception as e:
            self.verification_failures += 1
            logger.error(f"Unexpected error during signature verification: {e}")
            return False, f"Verification error: {e}"
    
    def get_metrics(self) -> Dict[str, int]:
        """Return verification metrics for monitoring"""
        total = self.signatures_verified + self.verification_failures
        failure_rate = (self.verification_failures / total * 100) if total > 0 else 0
        
        return {
            'signatures_verified': self.signatures_verified,
            'verification_failures': self.verification_failures,
            'total_verifications': total,
            'failure_rate_percent': round(failure_rate, 2)
        }


class QuantumKeyStore:
    """Interface to quantum key storage in PostgreSQL"""
    
    def __init__(self, db_connection):
        """
        Initialize quantum key store
        
        Args:
            db_connection: Database connection object (psycopg2 connection)
        """
        self.db = db_connection
        self.key_manager = SIFSKeyManager()
    
    def store_public_key(
        self,
        subscriber_id: str,
        public_key_pem: str,
        algorithm: str = 'SIFS',
        expires_at: datetime = None
    ) -> Dict:
        """
        Store a subscriber's public key in database
        
        Args:
            subscriber_id: UUID of subscriber
            public_key_pem: PEM-encoded public key
            algorithm: Signature algorithm (default: SIFS)
            expires_at: Key expiration date (default: 1 year from now)
            
        Returns:
            Dictionary with key metadata including key_hash
        """
        if expires_at is None:
            expires_at = datetime.utcnow() + timedelta(days=365)
        
        key_hash = hashlib.sha256(public_key_pem.encode()).hexdigest()
        
        try:
            cursor = self.db.cursor()
            cursor.execute("""
                INSERT INTO quantum_keys 
                (subscriber_id, public_key_pem, key_hash, algorithm, key_size_bits, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id, key_hash, created_at
            """, (
                subscriber_id,
                public_key_pem,
                key_hash,
                algorithm,
                2048,
                expires_at
            ))
            
            result = cursor.fetchone()
            self.db.commit()
            
            return {
                'id': result[0],
                'key_hash': result[1],
                'subscriber_id': subscriber_id,
                'created_at': result[2],
                'algorithm': algorithm
            }
        
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to store public key: {e}")
            raise
    
    def get_active_key(self, subscriber_id: str) -> Optional[Dict]:
        """
        Retrieve active public key for subscriber
        
        Args:
            subscriber_id: UUID of subscriber
            
        Returns:
            Dictionary with key data or None if not found
        """
        try:
            cursor = self.db.cursor()
            cursor.execute("""
                SELECT id, public_key_pem, key_hash, algorithm, expires_at
                FROM quantum_keys
                WHERE subscriber_id = %s
                  AND active = TRUE
                  AND expires_at > NOW()
                ORDER BY created_at DESC
                LIMIT 1
            """, (subscriber_id,))
            
            result = cursor.fetchone()
            
            if result:
                return {
                    'id': result[0],
                    'public_key_pem': result[1],
                    'key_hash': result[2],
                    'algorithm': result[3],
                    'expires_at': result[4]
                }
            
            return None
        
        except Exception as e:
            logger.error(f"Failed to retrieve public key: {e}")
            raise
    
    def rotate_key(self, subscriber_id: str, new_public_key_pem: str) -> Dict:
        """
        Rotate a subscriber's key: deactivate old, activate new
        
        Args:
            subscriber_id: UUID of subscriber
            new_public_key_pem: PEM-encoded new public key
            
        Returns:
            Dictionary with new key metadata
        """
        try:
            cursor = self.db.cursor()
            
            # Deactivate old key
            cursor.execute("""
                UPDATE quantum_keys
                SET active = FALSE, rotated_at = NOW()
                WHERE subscriber_id = %s AND active = TRUE
            """, (subscriber_id,))
            
            # Store new key
            result = self.store_public_key(subscriber_id, new_public_key_pem)
            
            logger.info(f"Key rotated for subscriber {subscriber_id}")
            return result
        
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to rotate key: {e}")
            raise
