CREATE TABLE abstract_customer (
    id BIGSERIAL NOT NULL,
    send_methods JSONB,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now(),
    CONSTRAINT pk_abstract_customer PRIMARY KEY (id)
);

CREATE TABLE crm_customer (
    id BIGSERIAL NOT NULL,
    abstract_customer_id BIGINT NOT NULL,
    crm_id BIGINT NOT NULL,
    login TEXT,
    name TEXT,
    billing_type TEXT,
    is_robot BOOLEAN,
    is_nds BOOLEAN,
    system TEXT,
    host TEXT,
    api_value JSONB,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now(),
    CONSTRAINT pk_crm_customer PRIMARY KEY (id),
    CONSTRAINT uq_crm_customer_crm_id UNIQUE (crm_id),
    CONSTRAINT fk_crm_customer_abstract_customer_id_abstract_customer
        FOREIGN KEY (abstract_customer_id)
        REFERENCES abstract_customer (id) ON DELETE CASCADE
);

CREATE INDEX ix_crm_customer_abstract_customer_id ON crm_customer (abstract_customer_id);
CREATE INDEX ix_crm_customer_login ON crm_customer (login);
CREATE INDEX ix_crm_customer_name ON crm_customer (name);

CREATE TABLE crm_lead (
    id BIGSERIAL NOT NULL,
    abstract_customer_id BIGINT NOT NULL,
    crm_id BIGINT NOT NULL,
    login TEXT,
    name TEXT,
    api_value JSONB,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now(),
    CONSTRAINT pk_crm_lead PRIMARY KEY (id),
    CONSTRAINT uq_crm_lead_crm_id UNIQUE (crm_id),
    CONSTRAINT fk_crm_lead_abstract_customer_id_abstract_customer
        FOREIGN KEY (abstract_customer_id)
        REFERENCES abstract_customer (id) ON DELETE CASCADE
);

CREATE INDEX ix_crm_lead_abstract_customer_id ON crm_lead (abstract_customer_id);
CREATE INDEX ix_crm_lead_login ON crm_lead (login);
CREATE INDEX ix_crm_lead_name ON crm_lead (name);

CREATE TABLE crm_contact (
    id BIGSERIAL NOT NULL,
    crm_id BIGINT NOT NULL,
    name TEXT,
    phone TEXT,
    api_value JSONB,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now(),
    CONSTRAINT pk_crm_contact PRIMARY KEY (id),
    CONSTRAINT uq_crm_contact_crm_id UNIQUE (crm_id)
);

CREATE INDEX ix_crm_contact_name ON crm_contact (name);

CREATE TABLE crm_company (
    id BIGSERIAL NOT NULL,
    crm_id BIGINT NOT NULL,
    name TEXT,
    inn TEXT,
    api_value JSONB,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now(),
    CONSTRAINT pk_crm_company PRIMARY KEY (id),
    CONSTRAINT uq_crm_company_crm_id UNIQUE (crm_id)
);

CREATE INDEX ix_crm_company_name ON crm_company (name);

CREATE TABLE abstract_customer_contact (
    abstract_customer_id BIGINT NOT NULL,
    contact_id BIGINT NOT NULL,
    CONSTRAINT pk_abstract_customer_contact PRIMARY KEY (abstract_customer_id, contact_id),
    CONSTRAINT fk_abstract_customer_contact_abstract_customer_id_abstract_customer
        FOREIGN KEY (abstract_customer_id)
        REFERENCES abstract_customer (id) ON DELETE CASCADE,
    CONSTRAINT fk_abstract_customer_contact_contact_id_crm_contact
        FOREIGN KEY (contact_id)
        REFERENCES crm_contact (id) ON DELETE CASCADE
);

CREATE INDEX ix_abstract_customer_contact_contact_id
    ON abstract_customer_contact (contact_id);

CREATE TABLE abstract_customer_company (
    abstract_customer_id BIGINT NOT NULL,
    company_id BIGINT NOT NULL,
    CONSTRAINT pk_abstract_customer_company PRIMARY KEY (abstract_customer_id, company_id),
    CONSTRAINT fk_abstract_customer_company_abstract_customer_id_abstract_customer
        FOREIGN KEY (abstract_customer_id)
        REFERENCES abstract_customer (id) ON DELETE CASCADE,
    CONSTRAINT fk_abstract_customer_company_company_id_crm_company
        FOREIGN KEY (company_id)
        REFERENCES crm_company (id) ON DELETE CASCADE
);

CREATE INDEX ix_abstract_customer_company_company_id
    ON abstract_customer_company (company_id);
