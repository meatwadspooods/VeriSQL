CREATE SCHEMA demo;

CREATE TABLE demo.holdings (
    account_id integer NOT NULL,
    asset_id   integer NOT NULL,
    units      integer NOT NULL,
    PRIMARY KEY (account_id, asset_id)
);

GRANT USAGE ON SCHEMA demo TO verisql_reader;
GRANT SELECT ON demo.holdings TO verisql_reader;
