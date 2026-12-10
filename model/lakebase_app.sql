-- Lakebase app-native schema (governed nettable rules, admins, audit). Lead-owned contract.
-- Applied idempotently by the setup job (src/setup/lakebase_setup.py) as the project owner; the app SP gets DML.
-- Placeholder {schema} is replaced with the configured app schema (default erpinv_app).

CREATE SCHEMA IF NOT EXISTS {schema};

-- Authoritative current rules: one row per source × holding type × stock status.
CREATE TABLE IF NOT EXISTS {schema}.nettable_rule (
  source_system  text        NOT NULL,
  holding_type   text        NOT NULL CHECK (holding_type IN ('CUSTOMER_CONSIGNMENT','INTERNAL')),
  stock_status   text        NOT NULL,
  is_nettable    boolean     NOT NULL,
  rationale      text        NOT NULL,
  rule_version   integer     NOT NULL,
  updated_by     text        NOT NULL,
  updated_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (source_system, holding_type, stock_status)
);

-- One row per approved version (version 1 = seeded defaults).
CREATE TABLE IF NOT EXISTS {schema}.rule_version (
  rule_version  integer     PRIMARY KEY,
  approved_by   text        NOT NULL,
  approved_at   timestamptz NOT NULL DEFAULT now(),
  request_id    bigint,
  summary       text        NOT NULL
);

CREATE TABLE IF NOT EXISTS {schema}.rule_change_request (
  request_id              bigserial   PRIMARY KEY,
  source_system           text        NOT NULL,
  holding_type            text        NOT NULL,
  stock_status            text        NOT NULL,
  proposed_is_nettable    boolean     NOT NULL,
  current_is_nettable     boolean     NOT NULL,
  base_rule_version       integer     NOT NULL,
  reason                  text        NOT NULL CHECK (length(reason) >= 10),
  status                  text        NOT NULL DEFAULT 'PENDING'
                          CHECK (status IN ('PENDING','APPROVED','REJECTED','STALE','WITHDRAWN')),
  requested_by            text        NOT NULL,
  requested_at            timestamptz NOT NULL DEFAULT now(),
  decided_by              text,
  decided_at              timestamptz,
  decision_comment        text,
  impact_json             jsonb,
  resulting_rule_version  integer
);
-- At most one open proposal per rule key.
CREATE UNIQUE INDEX IF NOT EXISTS rule_change_request_one_pending
  ON {schema}.rule_change_request (source_system, holding_type, stock_status) WHERE status = 'PENDING';
-- A version is produced by at most one request.
CREATE UNIQUE INDEX IF NOT EXISTS rule_change_request_one_version
  ON {schema}.rule_change_request (resulting_rule_version) WHERE resulting_rule_version IS NOT NULL;

CREATE TABLE IF NOT EXISTS {schema}.app_admin (
  email          text        PRIMARY KEY,
  granted_by     text        NOT NULL,
  granted_at     timestamptz NOT NULL DEFAULT now(),
  reason         text        NOT NULL,
  revoked_by     text,
  revoked_at     timestamptz,
  revoke_reason  text
);

CREATE TABLE IF NOT EXISTS {schema}.audit_event (
  event_id  bigserial   PRIMARY KEY,
  event_ts  timestamptz NOT NULL DEFAULT now(),
  actor     text        NOT NULL,
  action    text        NOT NULL,
  target    text,
  detail    jsonb
);
CREATE INDEX IF NOT EXISTS audit_event_ts ON {schema}.audit_event (event_ts DESC);
