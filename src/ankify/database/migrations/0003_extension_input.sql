-- What the Chrome extension of an app user uploaded. Personal texts.
CREATE TABLE extension_input (
    app_user_id uuid NOT NULL REFERENCES app_users (id) ON DELETE CASCADE,
    -- The random id of the extension in one browser.
    install_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('google-translate', 'text-input')),
    -- The uploaded JSON. The type json keeps every character. jsonb refuses some.
    content json NOT NULL,
    -- The items that the tool returned before and that are still in the content.
    returned_items json NOT NULL DEFAULT '[]',
    uploaded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (app_user_id, install_id, kind)
);
