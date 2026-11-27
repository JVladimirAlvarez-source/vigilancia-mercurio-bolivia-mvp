CREATE TABLE patients_private (
    patient_id TEXT PRIMARY KEY NOT NULL,
    identity_json TEXT NOT NULL CHECK (json_valid(identity_json) AND json_type(identity_json) = 'object'),
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE cases (
    case_id TEXT PRIMARY KEY NOT NULL,
    patient_id TEXT NOT NULL REFERENCES patients_private(patient_id) ON DELETE RESTRICT,
    current_version INTEGER NOT NULL CHECK (current_version > 0),
    record_status TEXT NOT NULL CHECK (record_status IN ('draft', 'validated', 'archived')),
    created_at TEXT NOT NULL,
    FOREIGN KEY (case_id, current_version) REFERENCES case_versions(case_id, version)
        DEFERRABLE INITIALLY DEFERRED
) STRICT;

CREATE TABLE case_versions (
    case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE RESTRICT,
    version INTEGER NOT NULL CHECK (version > 0),
    record_status TEXT NOT NULL CHECK (record_status IN ('draft', 'validated', 'archived')),
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json) AND json_type(payload_json) = 'object'),
    field_status_json TEXT NOT NULL CHECK (json_valid(field_status_json) AND json_type(field_status_json) = 'object'),
    provenance_json TEXT NOT NULL CHECK (json_valid(provenance_json) AND json_type(provenance_json) = 'object'),
    representations_json TEXT NOT NULL CHECK (json_valid(representations_json) AND json_type(representations_json) = 'object'),
    updated_at TEXT NOT NULL,
    schema_version TEXT NOT NULL,
    PRIMARY KEY (case_id, version)
) STRICT;

CREATE TABLE case_private (
    case_id TEXT NOT NULL,
    case_version INTEGER NOT NULL,
    private_json TEXT NOT NULL CHECK (json_valid(private_json) AND json_type(private_json) = 'object'),
    PRIMARY KEY (case_id, case_version),
    FOREIGN KEY (case_id, case_version) REFERENCES case_versions(case_id, version) ON DELETE RESTRICT
) STRICT;

CREATE TABLE lab_samples (
    sample_id TEXT PRIMARY KEY NOT NULL,
    case_id TEXT NOT NULL,
    case_version INTEGER NOT NULL,
    matrix TEXT NOT NULL CHECK (matrix IN ('cabello', 'orina', 'sangre', 'cordon')),
    sample_date TEXT,
    sent_date TEXT CHECK (sent_date >= sample_date),
    hair_segment_cm REAL CHECK (matrix = 'cabello' AND hair_segment_cm BETWEEN 0 AND 1.7976931348623157e308
                                OR hair_segment_cm IS NULL),
    created_at TEXT NOT NULL,
    provenance_json TEXT NOT NULL CHECK (json_valid(provenance_json) AND json_type(provenance_json) = 'object'),
    supersedes_sample_id TEXT,
    UNIQUE (case_id, sample_id),
    FOREIGN KEY (case_id, case_version) REFERENCES case_versions(case_id, version) ON DELETE RESTRICT,
    FOREIGN KEY (case_id, supersedes_sample_id) REFERENCES lab_samples(case_id, sample_id) ON DELETE RESTRICT
) STRICT;

CREATE TABLE lab_results (
    result_id TEXT PRIMARY KEY NOT NULL,
    case_id TEXT NOT NULL,
    case_version INTEGER NOT NULL,
    sample_id TEXT NOT NULL,
    analyte TEXT NOT NULL CHECK (length(trim(analyte)) > 0),
    original_value REAL CHECK (original_value IS NULL OR (original_value BETWEEN 0 AND 1.7976931348623157e308 AND original_unit IS NOT NULL)),
    original_unit TEXT,
    canonical_value REAL CHECK (canonical_value BETWEEN 0 AND 1.7976931348623157e308),
    canonical_unit TEXT,
    conversion_rule TEXT,
    validated INTEGER CHECK (validated IN (0, 1) AND (validated = 0 OR original_value IS NOT NULL)),
    created_at TEXT NOT NULL,
    provenance_json TEXT NOT NULL CHECK (json_valid(provenance_json) AND json_type(provenance_json) = 'object'),
    supersedes_result_id TEXT,
    CHECK ((canonical_value IS NULL) = (canonical_unit IS NULL)
           AND (canonical_value IS NULL) = (conversion_rule IS NULL)),
    UNIQUE (case_id, result_id),
    UNIQUE (case_id, sample_id, result_id),
    FOREIGN KEY (case_id, case_version) REFERENCES case_versions(case_id, version) ON DELETE RESTRICT,
    FOREIGN KEY (case_id, sample_id) REFERENCES lab_samples(case_id, sample_id) ON DELETE RESTRICT,
    FOREIGN KEY (case_id, sample_id, supersedes_result_id)
        REFERENCES lab_results(case_id, sample_id, result_id) ON DELETE RESTRICT
) STRICT;

CREATE TABLE lab_panels (
    panel_id TEXT PRIMARY KEY NOT NULL,
    case_id TEXT NOT NULL,
    case_version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    provenance_json TEXT NOT NULL CHECK (json_valid(provenance_json) AND json_type(provenance_json) = 'object'),
    lab_hg_cabello_ug_g_result_id TEXT,
    lab_hg_orina_ug_g_cr_result_id TEXT,
    lab_hg_sangre_ug_l_result_id TEXT,
    lab_hg_orina_ug_g_result_id TEXT,
    lab_hg_cordon_ug_l_result_id TEXT,
    preanalytic_sample_id TEXT,
    UNIQUE (case_id, case_version, panel_id),
    FOREIGN KEY (case_id, case_version) REFERENCES case_versions(case_id, version) ON DELETE RESTRICT,
    FOREIGN KEY (case_id, lab_hg_cabello_ug_g_result_id) REFERENCES lab_results(case_id, result_id) ON DELETE RESTRICT,
    FOREIGN KEY (case_id, lab_hg_orina_ug_g_cr_result_id) REFERENCES lab_results(case_id, result_id) ON DELETE RESTRICT,
    FOREIGN KEY (case_id, lab_hg_sangre_ug_l_result_id) REFERENCES lab_results(case_id, result_id) ON DELETE RESTRICT,
    FOREIGN KEY (case_id, lab_hg_orina_ug_g_result_id) REFERENCES lab_results(case_id, result_id) ON DELETE RESTRICT,
    FOREIGN KEY (case_id, lab_hg_cordon_ug_l_result_id) REFERENCES lab_results(case_id, result_id) ON DELETE RESTRICT,
    FOREIGN KEY (case_id, preanalytic_sample_id) REFERENCES lab_samples(case_id, sample_id) ON DELETE RESTRICT
) STRICT;

CREATE TABLE predictions (
    prediction_id TEXT PRIMARY KEY NOT NULL,
    case_id TEXT NOT NULL,
    case_version INTEGER NOT NULL,
    panel_id TEXT,
    input_snapshot_json TEXT NOT NULL CHECK (json_valid(input_snapshot_json) AND json_type(input_snapshot_json) = 'object'),
    input_sha256 TEXT NOT NULL CHECK (length(input_sha256) = 64 AND input_sha256 NOT GLOB '*[^0-9a-f]*'),
    manifest_sha256 TEXT NOT NULL CHECK (length(manifest_sha256) = 64 AND manifest_sha256 NOT GLOB '*[^0-9a-f]*'),
    result_json TEXT NOT NULL CHECK (json_valid(result_json) AND json_type(result_json) = 'object'),
    created_at TEXT NOT NULL,
    FOREIGN KEY (case_id, case_version) REFERENCES case_versions(case_id, version) ON DELETE RESTRICT,
    FOREIGN KEY (case_id, case_version, panel_id) REFERENCES lab_panels(case_id, case_version, panel_id) ON DELETE RESTRICT
) STRICT;

CREATE TABLE territorial_data (
    geo_id TEXT PRIMARY KEY NOT NULL,
    case_id TEXT NOT NULL,
    case_version INTEGER NOT NULL,
    community_id TEXT NOT NULL CHECK (length(trim(community_id)) > 0),
    latitude REAL CHECK (latitude BETWEEN -90 AND 90),
    longitude REAL CHECK (longitude BETWEEN -180 AND 180),
    scope TEXT NOT NULL CHECK (scope IN ('community', 'facility')),
    source TEXT NOT NULL CHECK (length(trim(source)) > 0),
    accuracy_m REAL CHECK (accuracy_m BETWEEN 0 AND 1.7976931348623157e308),
    recorded_at TEXT NOT NULL,
    CHECK ((latitude IS NULL) = (longitude IS NULL)),
    UNIQUE (case_id, case_version, scope),
    FOREIGN KEY (case_id, case_version) REFERENCES case_versions(case_id, version) ON DELETE RESTRICT
) STRICT;

CREATE TABLE audit_log (
    event_id TEXT PRIMARY KEY NOT NULL,
    case_id TEXT NOT NULL,
    case_version INTEGER NOT NULL,
    action TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL CHECK (json_valid(metadata_json) AND json_type(metadata_json) = 'object'),
    FOREIGN KEY (case_id, case_version) REFERENCES case_versions(case_id, version) ON DELETE RESTRICT
) STRICT;

CREATE INDEX cases_patient ON cases(patient_id);
CREATE INDEX cases_status_created ON cases(record_status, created_at, case_id);
CREATE INDEX samples_version ON lab_samples(case_id, case_version);
CREATE INDEX results_version ON lab_results(case_id, case_version);
CREATE INDEX results_sample ON lab_results(sample_id, created_at);
CREATE INDEX predictions_version ON predictions(case_id, case_version, created_at);
CREATE INDEX territory_community ON territorial_data(scope, community_id);
CREATE INDEX audit_version ON audit_log(case_id, case_version, created_at);

CREATE TRIGGER cases_initial_version BEFORE INSERT ON cases WHEN NEW.current_version <> 1
BEGIN
    SELECT RAISE(ABORT, 'invalid_initial_version');
END;

CREATE TRIGGER case_versions_sequence BEFORE INSERT ON case_versions
WHEN NEW.version <> COALESCE((SELECT max(version) FROM case_versions WHERE case_id = NEW.case_id), 0) + 1
    OR NEW.version NOT IN (SELECT current_version FROM cases WHERE case_id = NEW.case_id AND record_status = NEW.record_status
                           UNION SELECT current_version + 1 FROM cases WHERE case_id = NEW.case_id)
BEGIN
    SELECT RAISE(ABORT, 'invalid_case_version');
END;

CREATE TRIGGER cases_version_update BEFORE UPDATE ON cases
WHEN NEW.case_id <> OLD.case_id OR NEW.patient_id <> OLD.patient_id OR NEW.created_at <> OLD.created_at
    OR NEW.current_version <> OLD.current_version + 1
    OR NOT EXISTS (SELECT 1 FROM case_versions WHERE case_id = OLD.case_id
                   AND version = NEW.current_version AND record_status = NEW.record_status)
BEGIN
    SELECT RAISE(ABORT, 'invalid_case_pointer');
END;
