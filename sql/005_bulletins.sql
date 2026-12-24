-- Bulletins du jour, en français et en arabe, avec le résultat du contrôle des chiffres.
CREATE TABLE IF NOT EXISTS ops.bulletins (
    issued_on        date PRIMARY KEY,
    source           text NOT NULL CHECK (source IN ('mistral', 'modèle')),
    llm_model        text,
    attempts         integer NOT NULL,
    text_fr          text NOT NULL,
    text_ar          text NOT NULL,
    facts            jsonb NOT NULL,
    check_passed     boolean NOT NULL,
    rejected_numbers text[] NOT NULL DEFAULT '{}',
    created_at       timestamptz NOT NULL DEFAULT now()
);
