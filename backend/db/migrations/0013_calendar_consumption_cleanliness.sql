-- Calendar is a controlled Father consumption lane, not a view over every Father row.
-- Enhancement permission remains an independent, default-deny decision.

CREATE OR REPLACE FUNCTION suite_enforce_enhancement_policy()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    is_excluded BOOLEAN := NEW.child_table IN (
        'agentops', 'switchboard', 'finances', 'website_events'
    );
BEGIN
    NEW.rules := '{"enhancement_allowed":false,"allowed_consumption_lanes":[]}'::jsonb
        || NEW.rules;

    IF jsonb_typeof(NEW.rules -> 'enhancement_allowed') <> 'boolean'
       OR jsonb_typeof(NEW.rules -> 'allowed_consumption_lanes') <> 'array' THEN
        RAISE EXCEPTION 'Mother enhancement policy must be explicit and typed'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.registry_level <> 'row_type' OR is_excluded THEN
        NEW.rules := jsonb_set(NEW.rules, '{enhancement_allowed}', 'false'::jsonb, true);
    END IF;

    RETURN NEW;
END;
$$;

CREATE FUNCTION suite_validate_consumption_allowlist()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    allowed_count INTEGER;
    distinct_count INTEGER;
    valid_count INTEGER;
BEGIN
    IF NEW.registry_level <> 'consumption_lane'
       OR NOT (NEW.rules ? 'allowed_row_type_registry_ids') THEN
        RETURN NEW;
    END IF;
    IF jsonb_typeof(NEW.rules -> 'allowed_row_type_registry_ids') <> 'array' THEN
        RAISE EXCEPTION 'consumption row-type allowlist must be an array'
            USING ERRCODE = '23514';
    END IF;

    SELECT count(*), count(DISTINCT value)
    INTO allowed_count, distinct_count
    FROM jsonb_array_elements_text(NEW.rules -> 'allowed_row_type_registry_ids');
    IF allowed_count = 0 OR allowed_count <> distinct_count THEN
        RAISE EXCEPTION 'consumption row-type allowlist must be non-empty and unique'
            USING ERRCODE = '23514';
    END IF;

    SELECT count(*)
    INTO valid_count
    FROM jsonb_array_elements_text(NEW.rules -> 'allowed_row_type_registry_ids') item
    JOIN suite_data_registry registry
      ON registry.registry_id = item.value::uuid
     AND registry.registry_level = 'row_type'
     AND registry.is_active;
    IF valid_count <> allowed_count THEN
        RAISE EXCEPTION 'consumption allowlist contains an inactive or non-row-type Mother ID'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
EXCEPTION WHEN invalid_text_representation THEN
    RAISE EXCEPTION 'consumption allowlist contains a non-UUID Mother ID'
        USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER trg_suite_registry_consumption_allowlist
BEFORE INSERT OR UPDATE OF registry_level, rules
ON suite_data_registry
FOR EACH ROW EXECUTE FUNCTION suite_validate_consumption_allowlist();

DO $$
DECLARE
    approved_count INTEGER;
BEGIN
    SELECT count(*) INTO approved_count
    FROM suite_data_registry
    WHERE registry_level = 'row_type'
      AND is_active
      AND (child_table, row_type) IN (
          ('agentops', 'task'),
          ('agentops', 'decision'),
          ('agentops', 'note'),
          ('aichats', 'conversation'),
          ('meetings', 'meeting'),
          ('x', 'post'),
          ('website_events', 'event'),
          ('finances', 'transaction'),
          ('media', 'media'),
          ('maps', 'map'),
          ('charts', 'chart'),
          ('youtube', 'video'),
          ('notes', 'note'),
          ('gmail', 'message'),
          ('communications', 'message'),
          ('switchboard', 'control_event'),
          ('articles', 'article')
      );
    IF approved_count <> 17 THEN
        RAISE EXCEPTION 'Calendar requires all 17 explicitly approved Mother row types; found %',
            approved_count;
    END IF;
END;
$$;

INSERT INTO suite_data_registry(
    registry_id, registry_level, child_table, consumption_lane_id,
    data_id_column, identity_namespace, cardinality, privacy_default,
    description, rules
)
SELECT
    '1f129a8e-29d2-55a2-85aa-4028532eb834',
    'consumption_lane', 'palimpsest', 'on_this_day', 'palimpsest_id',
    '9b06d5ec-24a0-5c09-91a5-5d3bdcab204a', 'many', 'private',
    'Calendar and On This Day read only explicitly approved product units from Father.',
    jsonb_build_object(
        'reads', 'postgresql.palimpsest',
        'calendar_unit', 'one approved Father product projection',
        'unknown_timestamp_policy', 'report_at_source_lane_without_invention',
        'allowed_row_type_registry_ids', jsonb_agg(registry_id::text ORDER BY child_table, row_type),
        'enhancement_allowed', false,
        'allowed_consumption_lanes', jsonb_build_array()
    )
FROM suite_data_registry
WHERE registry_level = 'row_type'
  AND is_active
  AND (child_table, row_type) IN (
      ('agentops', 'task'), ('agentops', 'decision'), ('agentops', 'note'),
      ('aichats', 'conversation'), ('meetings', 'meeting'), ('x', 'post'),
      ('website_events', 'event'), ('finances', 'transaction'), ('media', 'media'),
      ('maps', 'map'), ('charts', 'chart'), ('youtube', 'video'), ('notes', 'note'),
      ('gmail', 'message'), ('communications', 'message'),
      ('switchboard', 'control_event'), ('articles', 'article')
  );
