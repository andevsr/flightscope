
DROP TABLE IF EXISTS flight_delay_cause;
DROP TABLE IF EXISTS flight;
DROP TABLE IF EXISTS date_dim;
DROP TABLE IF EXISTS aircraft;
DROP TABLE IF EXISTS cancellation_code;
DROP TABLE IF EXISTS delay_cause_type;
DROP TABLE IF EXISTS airline;
DROP TABLE IF EXISTS airport;

CREATE TABLE airline (
    carrier_code VARCHAR(8)   NOT NULL,
    name         VARCHAR(120) NOT NULL,
    PRIMARY KEY (carrier_code)
) ENGINE=InnoDB;

CREATE TABLE airport (
    airport_code VARCHAR(8) NOT NULL,
    name         VARCHAR(160) DEFAULT NULL,
    city         VARCHAR(120) DEFAULT NULL,
    state        VARCHAR(20)  DEFAULT NULL,
    latitude     DECIMAL(9,6) DEFAULT NULL,
    longitude    DECIMAL(9,6) DEFAULT NULL,
    PRIMARY KEY (airport_code)
) ENGINE=InnoDB;

CREATE TABLE aircraft (
    tail_number VARCHAR(16) NOT NULL,
    PRIMARY KEY (tail_number)
) ENGINE=InnoDB;

CREATE TABLE date_dim (
    flight_date  DATE     NOT NULL,
    year         SMALLINT NOT NULL,
    month        TINYINT  NOT NULL,
    day_of_month TINYINT  NOT NULL,
    day_of_week  TINYINT  NOT NULL,   -- 0 = Sunday ... 6 = Saturday
    is_holiday   TINYINT  NOT NULL DEFAULT 0,
    PRIMARY KEY (flight_date)
) ENGINE=InnoDB;

CREATE TABLE cancellation_code (
    code        CHAR(1)     NOT NULL,
    description VARCHAR(60) NOT NULL,
    PRIMARY KEY (code)
) ENGINE=InnoDB;

CREATE TABLE delay_cause_type (
    cause_code  VARCHAR(20) NOT NULL,
    description VARCHAR(60) NOT NULL,
    PRIMARY KEY (cause_code)
) ENGINE=InnoDB;

CREATE TABLE flight (
    flight_id           BIGINT   NOT NULL,
    flight_date         DATE     NOT NULL,
    reporting_airline   VARCHAR(8) NOT NULL,
    tail_number         VARCHAR(16) DEFAULT NULL,
    origin              VARCHAR(8) NOT NULL,
    dest                VARCHAR(8) NOT NULL,
    flight_number       INT      DEFAULT NULL,
    crs_dep_time        SMALLINT DEFAULT NULL,   -- hhmm
    dep_time            SMALLINT DEFAULT NULL,
    dep_delay           SMALLINT DEFAULT NULL,   -- minutes
    dep_delay_minutes   SMALLINT DEFAULT NULL,   -- early set to 0
    arr_time            SMALLINT DEFAULT NULL,
    arr_delay           SMALLINT DEFAULT NULL,
    cancelled           TINYINT  NOT NULL DEFAULT 0,
    cancellation_code   CHAR(1)  DEFAULT NULL,
    diverted            TINYINT  NOT NULL DEFAULT 0,
    air_time            SMALLINT DEFAULT NULL,
    taxi_out            SMALLINT DEFAULT NULL,
    taxi_in             SMALLINT DEFAULT NULL,
    distance            SMALLINT DEFAULT NULL,
    PRIMARY KEY (flight_id),
    KEY idx_flight_date (flight_date),
    KEY idx_airline (reporting_airline),
    KEY idx_origin (origin),
    KEY idx_dest (dest),
    CONSTRAINT fk_flight_date    FOREIGN KEY (flight_date)       REFERENCES date_dim (flight_date),
    CONSTRAINT fk_flight_airline FOREIGN KEY (reporting_airline) REFERENCES airline (carrier_code),
    CONSTRAINT fk_flight_origin  FOREIGN KEY (origin)            REFERENCES airport (airport_code),
    CONSTRAINT fk_flight_dest    FOREIGN KEY (dest)              REFERENCES airport (airport_code),
    CONSTRAINT fk_flight_tail    FOREIGN KEY (tail_number)       REFERENCES aircraft (tail_number),
    CONSTRAINT fk_flight_cancel  FOREIGN KEY (cancellation_code) REFERENCES cancellation_code (code)
) ENGINE=InnoDB;

CREATE TABLE flight_delay_cause (
    flight_id     BIGINT      NOT NULL,
    cause_code    VARCHAR(20) NOT NULL,
    delay_minutes SMALLINT    NOT NULL,
    PRIMARY KEY (flight_id, cause_code),
    KEY idx_cause (cause_code),
    CONSTRAINT fk_fdc_flight FOREIGN KEY (flight_id)  REFERENCES flight (flight_id),
    CONSTRAINT fk_fdc_type   FOREIGN KEY (cause_code) REFERENCES delay_cause_type (cause_code)
) ENGINE=InnoDB;
