CREATE TABLE daily_usage (
    -- A calendar day in UTC.
    day date NOT NULL,
    app_user_id uuid NOT NULL REFERENCES app_users (id) ON DELETE CASCADE,
    notes integer NOT NULL,
    -- Characters as the TTS provider bills them.
    tts_characters bigint NOT NULL,
    PRIMARY KEY (day, app_user_id)
);
