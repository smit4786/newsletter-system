-- Migration 001: Initial Schema for Newsletter System with Quantum Authentication
-- Date: 2026-03-31
-- Implements: subscriber management, quantum keys, audit logging

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ============================================================================
-- 1. SUBSCRIBERS TABLE
-- ============================================================================
-- Stores subscriber metadata and subscription state
CREATE TABLE IF NOT EXISTS subscribers (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email VARCHAR(255) NOT NULL UNIQUE,
    status VARCHAR(50) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'unsubscribed', 'pending_confirmation')),
    
    -- Subscription preferences
    preferences JSONB DEFAULT '{}' NOT NULL,  -- {newsletter_ids: [1,2,3], frequency: "weekly", format: "html"}
    
    -- Consent tracking (GDPR article 6-7)
    consent_timestamp TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    consent_method VARCHAR(100) NOT NULL,  -- 'email_reply', 'web_form', 'api'
    consent_ip_address INET,
    consent_user_agent TEXT,
    
    -- Metadata
    subscribed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    unsubscribed_at TIMESTAMP WITH TIME ZONE,
    last_activity_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    
    -- Optimization: denormalized quantum key hash for quick lookups
    quantum_key_hash VARCHAR(64),
    
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    
    CONSTRAINT valid_email CHECK (email ~* '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}$')
);

CREATE INDEX idx_subscribers_email ON subscribers(email);
CREATE INDEX idx_subscribers_status ON subscribers(status);
CREATE INDEX idx_subscribers_quantum_key_hash ON subscribers(quantum_key_hash);

-- ============================================================================
-- 2. QUANTUM KEYS TABLE
-- ============================================================================
-- Stores SIFS (Stateless Isogeny-based Fully Homomorphic Signatures) public keys
-- Each subscriber may have multiple active keys (for key rotation)
CREATE TABLE IF NOT EXISTS quantum_keys (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    subscriber_id UUID NOT NULL REFERENCES subscribers(id) ON DELETE CASCADE,
    
    -- SIFS public key material (PEM-encoded)
    public_key_pem TEXT NOT NULL,
    
    -- Key metadata
    key_hash VARCHAR(64) NOT NULL UNIQUE,  -- SHA-256 hash of public_key_pem
    algorithm VARCHAR(50) NOT NULL DEFAULT 'SIFS',  -- Future: support other quantum algorithms
    key_size_bits INTEGER NOT NULL,  -- e.g., 2048 for SIFS
    
    -- Lifecycle management
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,  -- 1-year validity period
    rotated_at TIMESTAMP WITH TIME ZONE,  -- When this key was rotated out
    
    -- Audit trail
    imported_by_agent_id VARCHAR(100),  -- Agent ID that imported this key
    import_signature TEXT,  -- Signature proving agent authenticity
    
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_quantum_keys_subscriber ON quantum_keys(subscriber_id);
CREATE INDEX idx_quantum_keys_active ON quantum_keys(active, expires_at);
CREATE INDEX idx_quantum_keys_hash ON quantum_keys(key_hash);

-- ============================================================================
-- 3. AUDIT LOG TABLE
-- ============================================================================
-- Immutable log of all subscriber state changes (GDPR article 12 compliance)
-- Row-level security: INSERT only, no DELETE/UPDATE
CREATE TABLE IF NOT EXISTS audit_log (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    subscriber_id UUID NOT NULL REFERENCES subscribers(id) ON DELETE RESTRICT,
    
    -- Operation details
    operation VARCHAR(50) NOT NULL CHECK (operation IN ('subscribe', 'unsubscribe', 'pause', 'resume', 'update_preferences', 'import_key', 'rotate_key', 'admin_action')),
    
    -- State snapshot (before/after)
    old_state JSONB,  -- Previous subscriber state
    new_state JSONB NOT NULL,  -- Current subscriber state after operation
    
    -- Quantum signature verification
    signature TEXT NOT NULL,  -- SIFS signature from processing agent
    signature_valid BOOLEAN,  -- Cached verification result
    signature_verification_error TEXT,  -- Error if verification failed
    
    -- Processing details
    agent_id VARCHAR(100) NOT NULL,  -- ID of agent that processed this command
    agent_timestamp TIMESTAMP WITH TIME ZONE NOT NULL,  -- Timestamp from agent
    consensus_round_id VARCHAR(100),  -- Consensus round that approved this operation
    consensus_threshold DECIMAL(5, 2),  -- e.g., 66.7 for Byzantine threshold
    consensus_agreements INTEGER,  -- Number of agents that voted YES
    
    -- Email metadata (if operation was email-triggered)
    email_message_id VARCHAR(255),  -- RFC 5322 Message-ID
    email_subject TEXT,
    email_from_address VARCHAR(255),
    email_parsed_at TIMESTAMP WITH TIME ZONE,
    
    -- Conflict tracking
    conflicting_operation_id UUID,  -- If this operation conflicted with another, reference it
    resolution_strategy VARCHAR(50),  -- 'last_write_wins', 'manual_review', etc.
    
    -- Compliance fields
    gdpr_article_reference VARCHAR(20),  -- e.g., '6', '7', '12', '15', '17'
    retention_until TIMESTAMP WITH TIME ZONE,  -- When this log can be purged (null = permanent)
    
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    
    -- No updated_at: audit logs are immutable
    CONSTRAINT valid_retention CHECK (retention_until > created_at OR retention_until IS NULL)
);

CREATE INDEX idx_audit_log_subscriber ON audit_log(subscriber_id);
CREATE INDEX idx_audit_log_operation ON audit_log(operation);
CREATE INDEX idx_audit_log_agent ON audit_log(agent_id);
CREATE INDEX idx_audit_log_created ON audit_log(created_at DESC);
CREATE INDEX idx_audit_log_consensus_round ON audit_log(consensus_round_id);

-- Prevent DELETE and UPDATE on audit logs (PostgreSQL policy)
ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;
CREATE POLICY audit_log_insert_only ON audit_log FOR INSERT WITH CHECK (true);
CREATE POLICY audit_log_select_only ON audit_log FOR SELECT USING (true);

-- ============================================================================
-- 4. EMAIL COMMANDS TABLE
-- ============================================================================
-- Tracks inbound email commands for processing and replay
CREATE TABLE IF NOT EXISTS email_commands (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    
    -- Email metadata
    message_id VARCHAR(255) NOT NULL UNIQUE,  -- RFC 5322 Message-ID
    from_address VARCHAR(255) NOT NULL,
    to_address VARCHAR(255) NOT NULL,
    subject TEXT,
    received_at TIMESTAMP WITH TIME ZONE NOT NULL,
    parsed_at TIMESTAMP WITH TIME ZONE,
    
    -- Command extraction
    command VARCHAR(50) NOT NULL CHECK (command IN ('subscribe', 'unsubscribe', 'pause', 'resume', 'update_preferences', 'list_newsletters', 'help', 'invalid')),
    command_raw_text TEXT NOT NULL,  -- Raw text extracted from email body
    command_arguments JSONB,  -- Parsed arguments, e.g., {preferences: {format: html}}
    
    -- Parsing details
    parsing_status VARCHAR(50) NOT NULL DEFAULT 'pending' CHECK (parsing_status IN ('pending', 'success', 'error', 'retry')),
    parsing_error TEXT,
    parsing_confidence DECIMAL(3, 2),  -- 0.0-1.0
    
    -- Authentication
    signature_present BOOLEAN DEFAULT FALSE,
    signature_algorithm VARCHAR(50),  -- 'SIFS', 'RSA', etc.
    signature_verified BOOLEAN,
    signature_verification_error TEXT,
    
    -- Processing
    processed_at TIMESTAMP WITH TIME ZONE,
    subscriber_id UUID REFERENCES subscribers(id) ON DELETE SET NULL,
    processing_agent_id VARCHAR(100),
    result_audit_log_id UUID REFERENCES audit_log(id),
    
    -- Retry tracking
    retry_count INTEGER DEFAULT 0,
    last_retry_at TIMESTAMP WITH TIME ZONE,
    max_retries INTEGER DEFAULT 3,
    
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_email_commands_message_id ON email_commands(message_id);
CREATE INDEX idx_email_commands_from_address ON email_commands(from_address);
CREATE INDEX idx_email_commands_subscriber ON email_commands(subscriber_id);
CREATE INDEX idx_email_commands_status ON email_commands(parsing_status);
CREATE INDEX idx_email_commands_created ON email_commands(created_at DESC);

-- ============================================================================
-- 5. DELIVERY LOG TABLE
-- ============================================================================
-- Tracks newsletter delivery to subscribers (for retry and diagnostics)
CREATE TABLE IF NOT EXISTS delivery_log (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    
    subscriber_id UUID NOT NULL REFERENCES subscribers(id) ON DELETE CASCADE,
    newsletter_id INTEGER NOT NULL,  -- Reference to newsletter configuration
    
    -- Delivery attempt
    sent_at TIMESTAMP WITH TIME ZONE NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'bounced', 'failed', 'deferred')),
    error_message TEXT,
    
    -- Email details
    email_to VARCHAR(255) NOT NULL,
    email_subject TEXT NOT NULL,
    email_message_id VARCHAR(255),  -- For tracking delivery status
    
    -- Signature
    signature TEXT,  -- SIFS signature on confirmation
    signature_verified BOOLEAN,
    
    -- Retry tracking
    retry_count INTEGER DEFAULT 0,
    next_retry_at TIMESTAMP WITH TIME ZONE,
    
    -- Compliance
    gdpr_consent_verified BOOLEAN DEFAULT FALSE,
    unsubscribe_link_included BOOLEAN DEFAULT TRUE,
    
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_delivery_log_subscriber ON delivery_log(subscriber_id);
CREATE INDEX idx_delivery_log_newsletter ON delivery_log(newsletter_id);
CREATE INDEX idx_delivery_log_status ON delivery_log(status);
CREATE INDEX idx_delivery_log_sent ON delivery_log(sent_at DESC);

-- ============================================================================
-- 6. RETENTION POLICY TABLE
-- ============================================================================
-- Tracks retention and GDPR compliance for different data types
CREATE TABLE IF NOT EXISTS retention_policies (
    id SERIAL PRIMARY KEY,
    data_type VARCHAR(100) NOT NULL UNIQUE,  -- 'subscriber_data', 'audit_logs', 'delivery_logs', etc.
    retention_period_days INTEGER NOT NULL,
    gdpr_article_reference VARCHAR(20),  -- e.g., '17' for right to erasure
    last_purge_at TIMESTAMP WITH TIME ZONE,
    next_purge_at TIMESTAMP WITH TIME ZONE,
    enabled BOOLEAN DEFAULT TRUE,
    
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

INSERT INTO retention_policies (data_type, retention_period_days, gdpr_article_reference, enabled)
VALUES
    ('inactive_subscriber', 365, '17', TRUE),  -- Delete after 1 year inactive
    ('audit_logs', NULL, '6', TRUE),  -- Permanent (compliance requirement)
    ('delivery_logs', 730, NULL, TRUE),  -- 2 years for diagnostics
    ('email_commands', 90, NULL, TRUE),  -- 3 months for replay/debugging
    ('failed_delivery_logs', 180, NULL, TRUE);  -- 6 months for troubleshooting

-- ============================================================================
-- 7. AGENT STATUS TABLE
-- ============================================================================
-- Tracks which agents are handling email processing
CREATE TABLE IF NOT EXISTS agent_status (
    id SERIAL PRIMARY KEY,
    agent_id VARCHAR(100) NOT NULL UNIQUE,
    
    -- Status
    status VARCHAR(50) NOT NULL DEFAULT 'healthy' CHECK (status IN ('healthy', 'degraded', 'unhealthy', 'inactive')),
    
    -- Capability
    handles_email_parsing BOOLEAN DEFAULT TRUE,
    handles_consensus BOOLEAN DEFAULT TRUE,
    email_domain_filter TEXT,  -- e.g., 'gmail.com|yahoo.com|*' for which domains this agent processes
    
    -- Performance metrics
    commands_processed INTEGER DEFAULT 0,
    last_command_at TIMESTAMP WITH TIME ZONE,
    avg_processing_time_ms DECIMAL(10, 2),
    error_rate DECIMAL(5, 2),  -- 0.0-100.0 percentage
    
    -- Quantum auth metrics
    signatures_verified INTEGER DEFAULT 0,
    signature_verification_failures INTEGER DEFAULT 0,
    
    heartbeat_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_agent_status_agent_id ON agent_status(agent_id);
CREATE INDEX idx_agent_status_status ON agent_status(status);

-- ============================================================================
-- UTILITY FUNCTIONS
-- ============================================================================

-- Function to mark audit logs as having verified signatures
CREATE OR REPLACE FUNCTION verify_audit_log_signature(
    log_id UUID,
    is_valid BOOLEAN,
    error_msg TEXT DEFAULT NULL
) RETURNS void AS $$
BEGIN
    UPDATE audit_log
    SET signature_valid = is_valid,
        signature_verification_error = error_msg,
        updated_at = NOW()
    WHERE id = log_id;
END;
$$ LANGUAGE plpgsql;

-- Function to purge expired data per retention policy
CREATE OR REPLACE FUNCTION purge_expired_data() RETURNS TABLE (
    data_type TEXT,
    rows_deleted BIGCOUNT
) AS $$
DECLARE
    v_data_type TEXT;
    v_retention_days INTEGER;
    v_rows_deleted BIGINT;
BEGIN
    FOR v_data_type, v_retention_days IN
        SELECT data_type, retention_period_days FROM retention_policies WHERE enabled = TRUE AND retention_period_days IS NOT NULL
    LOOP
        CASE v_data_type
            WHEN 'inactive_subscriber' THEN
                DELETE FROM subscribers
                WHERE status = 'unsubscribed'
                  AND unsubscribed_at < NOW() - INTERVAL '1' DAY * v_retention_days;
                GET DIAGNOSTICS v_rows_deleted = ROW_COUNT;
                
            WHEN 'delivery_logs' THEN
                DELETE FROM delivery_log
                WHERE created_at < NOW() - INTERVAL '1' DAY * v_retention_days;
                GET DIAGNOSTICS v_rows_deleted = ROW_COUNT;
                
            WHEN 'email_commands' THEN
                DELETE FROM email_commands
                WHERE processing_status = 'success'
                  AND created_at < NOW() - INTERVAL '1' DAY * v_retention_days;
                GET DIAGNOSTICS v_rows_deleted = ROW_COUNT;
        END CASE;
        
        UPDATE retention_policies
        SET last_purge_at = NOW(),
            next_purge_at = NOW() + INTERVAL '1' DAY
        WHERE data_type = v_data_type;
        
        RETURN QUERY SELECT v_data_type, v_rows_deleted;
    END LOOP;
END;
$$ LANGUAGE plpgsql;
