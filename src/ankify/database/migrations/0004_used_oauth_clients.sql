-- The MCP clients with which an app user signed in at least one time. Everybody can
-- register a client. The server deletes registrations that are not in this table.
CREATE TABLE used_oauth_clients (
    client_id text PRIMARY KEY,
    first_used_at timestamptz NOT NULL DEFAULT now()
);
