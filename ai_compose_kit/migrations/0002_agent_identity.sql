CREATE TABLE ai_compose_kit.agent_identity (
    instance_id uuid PRIMARY KEY,
    application text COLLATE "C" NOT NULL CHECK (octet_length(application) BETWEEN 1 AND 512),
    request_ref text COLLATE "C" NOT NULL CHECK (octet_length(request_ref) BETWEEN 1 AND 512),
    candidate_version text COLLATE "C" NOT NULL CHECK (octet_length(candidate_version) BETWEEN 1 AND 512),
    definition_id text COLLATE "C" NOT NULL,
    revision integer NOT NULL,
    private_ref text COLLATE "C" NOT NULL UNIQUE CHECK (octet_length(private_ref) BETWEEN 1 AND 512),
    UNIQUE (application, request_ref),
    FOREIGN KEY (definition_id, revision)
        REFERENCES ai_compose_kit.agent_definition_revision (definition_id, revision)
);
