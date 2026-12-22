-- Runs the queries under test. It never had write access, so there is none to regain.
CREATE ROLE verisql_reader LOGIN;

REVOKE TEMPORARY ON DATABASE :"DBNAME" FROM PUBLIC;
