-- Runs the queries under test. It never had write access, so there is none to regain.
CREATE ROLE verisql_reader LOGIN;

-- PostgreSQL lets every login do these unless told otherwise.
REVOKE TEMPORARY ON DATABASE :"DBNAME" FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION lo_creat(integer), lo_create(oid), lo_from_bytea(oid, bytea) FROM PUBLIC;
