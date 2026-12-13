CREATE TABLE ai_compose_kit.agent_definition_revision (
    definition_id text COLLATE "C" NOT NULL,
    revision integer NOT NULL,
    bundle bytea NOT NULL,
    CONSTRAINT agent_definition_revision_pk PRIMARY KEY (definition_id, revision),
    CONSTRAINT agent_definition_revision_id_check CHECK (definition_id ~ '^ack-[a-z][a-z0-9-]{0,58}$'),
    CONSTRAINT agent_definition_revision_positive_check CHECK (revision > 0),
    CONSTRAINT agent_definition_revision_bundle_size_check CHECK (octet_length(bundle) BETWEEN 1 AND 262144)
);
