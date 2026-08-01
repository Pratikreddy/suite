-- Human labels support confirmed Meeting speaker naming. This is one servant;
-- speaker mappings remain versioned inside the Meeting Child row.

CREATE TABLE suite_people (
    suite_person_id UUID PRIMARY KEY,
    display_name TEXT NOT NULL CHECK (btrim(display_name) <> ''),
    self_label TEXT NOT NULL DEFAULT '',
    aliases TEXT[] NOT NULL DEFAULT '{}'::text[],
    gender TEXT NOT NULL DEFAULT '',
    gender_source TEXT NOT NULL DEFAULT '' CHECK (
        (gender = '' AND gender_source = '')
        OR (gender <> '' AND gender_source IN ('user_provided', 'person_confirmed'))
    ),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    metadata suite_json_object NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ux_suite_people_name UNIQUE (display_name),
    CONSTRAINT suite_people_servant_only CHECK (
        NOT (metadata ? 'mother_registry_id')
        AND NOT (metadata ? 'row_type_registry_id')
        AND NOT (metadata ? 'palimpsest_id')
        AND NOT (metadata ? 'child_id')
    )
);

CREATE TRIGGER trg_suite_people_updated_at
BEFORE UPDATE ON suite_people
FOR EACH ROW EXECUTE FUNCTION suite_set_updated_at();

INSERT INTO suite_people(
    suite_person_id, display_name, self_label, aliases, gender, gender_source, metadata
) VALUES
    ('9f4b015a-87df-5eb2-93f6-1fc6c8b54cbd', 'Pratik', 'me', ARRAY['me'], '', '', '{"registered_by":"user"}'),
    ('773bebfd-b6b0-59d1-a8ff-5046572a2d09', 'Hem', '', ARRAY['sir','Hem sir'], '', '', '{"registered_by":"user"}'),
    ('bd1adac1-64b0-5c9a-9d7e-3d5c1d7d1ea6', 'Sudha', '', '{}', 'woman', 'user_provided', '{"registered_by":"user","automatic_gender_identity_allowed":false}'),
    ('d0ddf509-672d-5aa1-ab4a-4d1c05394bf7', 'Varun', '', '{}', '', '', '{"registered_by":"user"}'),
    ('ca8f5cf2-71fd-56b7-8fee-4d78d51de073', 'Ashwath', '', '{}', '', '', '{"registered_by":"user"}');
