CREATE TABLE institution_details (
    institution_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    district TEXT NOT NULL,
    institution_type TEXT NOT NULL,
    academic_year TEXT NOT NULL,
    institution_status TEXT NOT NULL,
    data_classification TEXT NOT NULL
        CHECK (data_classification = 'FICTIONAL_DEMO_DATA'),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (institution_id) REFERENCES institutions (institution_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT
);

CREATE TABLE auth_users (
    user_id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('GOVERNMENT_ADMIN', 'COLLEGE_ADMIN')),
    password_hash TEXT NOT NULL CHECK (
        password_hash GLOB 'scrypt:*' OR password_hash GLOB 'pbkdf2:*'
    ),
    institution_id TEXT,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (role = 'GOVERNMENT_ADMIN' AND institution_id IS NULL)
        OR (role = 'COLLEGE_ADMIN' AND institution_id IS NOT NULL)
    ),
    FOREIGN KEY (institution_id) REFERENCES institutions (institution_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT
);

CREATE TABLE dataset_import_batches (
    batch_id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    source_sha256 TEXT NOT NULL UNIQUE CHECK (
        length(source_sha256) = 64 AND source_sha256 NOT GLOB '*[^0-9a-fA-F]*'
    ),
    import_status TEXT NOT NULL DEFAULT 'DRY_RUN'
        CHECK (import_status IN ('DRY_RUN', 'APPLIED', 'FAILED')),
    expected_institutions INTEGER NOT NULL DEFAULT 0 CHECK (expected_institutions >= 0),
    expected_students INTEGER NOT NULL DEFAULT 0 CHECK (expected_students >= 0),
    inserted_institutions INTEGER NOT NULL DEFAULT 0 CHECK (inserted_institutions >= 0),
    inserted_students INTEGER NOT NULL DEFAULT 0 CHECK (inserted_students >= 0),
    skipped_rows INTEGER NOT NULL DEFAULT 0 CHECK (skipped_rows >= 0),
    conflict_rows INTEGER NOT NULL DEFAULT 0 CHECK (conflict_rows >= 0),
    created_by_user_id TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT,
    FOREIGN KEY (created_by_user_id) REFERENCES auth_users (user_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT
);

CREATE TABLE server_sessions (
    session_token_hash TEXT PRIMARY KEY CHECK (
        length(session_token_hash) = 64 AND session_token_hash NOT GLOB '*[^0-9a-f]*'
    ),
    csrf_token_hash TEXT NOT NULL CHECK (
        length(csrf_token_hash) = 64 AND csrf_token_hash NOT GLOB '*[^0-9a-f]*'
    ),
    user_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TEXT,
    FOREIGN KEY (user_id) REFERENCES auth_users (user_id)
        ON UPDATE RESTRICT ON DELETE CASCADE
);

CREATE TABLE dataset_student_records (
    simulated_apaar_id TEXT PRIMARY KEY CHECK (
        length(simulated_apaar_id) = 12 AND simulated_apaar_id NOT GLOB '*[^0-9]*'
    ),
    student_name TEXT NOT NULL,
    admission_number TEXT NOT NULL,
    academic_year TEXT NOT NULL,
    roll_number TEXT NOT NULL,
    registration_number TEXT NOT NULL,
    degree TEXT NOT NULL,
    department TEXT NOT NULL,
    semester INTEGER NOT NULL CHECK (semester > 0),
    course_name TEXT NOT NULL,
    institution_id TEXT NOT NULL,
    college_name TEXT NOT NULL,
    state TEXT NOT NULL,
    phone_number TEXT NOT NULL CHECK (
        length(phone_number) = 10
        AND phone_number GLOB '5?????????'
        AND phone_number NOT GLOB '*[^0-9]*'
    ),
    gender TEXT NOT NULL,
    date_of_birth TEXT NOT NULL,
    enrolment_status TEXT NOT NULL,
    enrolment_start_date TEXT NOT NULL,
    enrolment_end_date TEXT,
    seat_category TEXT NOT NULL,
    data_classification TEXT NOT NULL
        CHECK (data_classification = 'FICTIONAL_DEMO_DATA'),
    dataset_batch_id TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (enrolment_end_date IS NULL OR enrolment_end_date >= enrolment_start_date),
    UNIQUE (institution_id, admission_number),
    UNIQUE (institution_id, roll_number),
    UNIQUE (institution_id, registration_number),
    FOREIGN KEY (institution_id) REFERENCES institutions (institution_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (dataset_batch_id) REFERENCES dataset_import_batches (batch_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT
);

CREATE TABLE correction_requests (
    correction_id TEXT PRIMARY KEY,
    simulated_apaar_id TEXT NOT NULL,
    requested_by_user_id TEXT NOT NULL,
    reviewed_by_user_id TEXT,
    field_name TEXT NOT NULL,
    old_value TEXT NOT NULL,
    proposed_value TEXT NOT NULL,
    reason TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (review_status IN ('PENDING', 'APPROVED', 'REJECTED')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at TEXT,
    CHECK (reviewed_by_user_id IS NULL OR reviewed_by_user_id <> requested_by_user_id),
    CHECK (
        (review_status = 'PENDING' AND reviewed_by_user_id IS NULL AND reviewed_at IS NULL)
        OR (review_status IN ('APPROVED', 'REJECTED')
            AND reviewed_by_user_id IS NOT NULL AND reviewed_at IS NOT NULL)
    ),
    FOREIGN KEY (simulated_apaar_id) REFERENCES dataset_student_records (simulated_apaar_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (requested_by_user_id) REFERENCES auth_users (user_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (reviewed_by_user_id) REFERENCES auth_users (user_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT
);

CREATE TABLE student_profile_audit (
    audit_id TEXT PRIMARY KEY,
    simulated_apaar_id TEXT NOT NULL,
    correction_id TEXT,
    actor_user_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('CORRECTION_APPROVED', 'CORRECTION_REJECTED')),
    field_name TEXT NOT NULL,
    old_value TEXT NOT NULL,
    new_value TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (simulated_apaar_id) REFERENCES dataset_student_records (simulated_apaar_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (correction_id) REFERENCES correction_requests (correction_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (actor_user_id) REFERENCES auth_users (user_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT
);

CREATE TABLE auth_audit_events (
    event_id TEXT PRIMARY KEY,
    user_id TEXT,
    username TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK (
        event_type IN ('LOGIN_SUCCESS', 'LOGIN_FAILURE', 'LOGOUT', 'SESSION_EXPIRED')
    ),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES auth_users (user_id)
        ON UPDATE RESTRICT ON DELETE SET NULL
);

CREATE INDEX idx_institution_details_state
    ON institution_details (state, institution_id);
CREATE INDEX idx_auth_users_role_institution
    ON auth_users (role, institution_id, is_active);
CREATE INDEX idx_dataset_batches_status_created
    ON dataset_import_batches (import_status, created_at);
CREATE INDEX idx_dataset_students_institution_year
    ON dataset_student_records (institution_id, academic_year);
CREATE INDEX idx_dataset_students_state_status
    ON dataset_student_records (state, enrolment_status);
CREATE INDEX idx_dataset_students_batch
    ON dataset_student_records (dataset_batch_id);
CREATE INDEX idx_server_sessions_user_expiry
    ON server_sessions (user_id, expires_at);
CREATE INDEX idx_auth_audit_user_created
    ON auth_audit_events (user_id, created_at);
CREATE INDEX idx_correction_requests_status_created
    ON correction_requests (review_status, created_at);
CREATE INDEX idx_correction_requests_student
    ON correction_requests (simulated_apaar_id, review_status);
CREATE INDEX idx_student_profile_audit_student_created
    ON student_profile_audit (simulated_apaar_id, created_at);