CREATE TABLE app_users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    -- For example "google".
    sign_in_provider text NOT NULL,
    -- The account id of the sign-in provider. It never changes, an email address can.
    provider_account_id text NOT NULL,
    email text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (sign_in_provider, provider_account_id)
);
