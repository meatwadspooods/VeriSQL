CREATE SCHEMA demo;

CREATE TABLE demo.holdings (
    account_id integer NOT NULL,
    asset_id   integer NOT NULL,
    units      integer NOT NULL,
    PRIMARY KEY (account_id, asset_id)
);
