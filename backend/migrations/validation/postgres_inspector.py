"""Read-only PostgreSQL 16 catalog adapter; no application imports."""
from types import MappingProxyType
from sqlalchemy import text

# Fixed public-schema scope. Owners, ACLs and RLS are separate controls.
QUERIES = MappingProxyType({
    "tables": """SELECT c.relname AS table_name, c.relkind::text AS relation_type
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p')""",
    "columns": """SELECT c.relname AS table_name, a.attname AS column_name,
        a.attnum AS ordinal_position, pg_catalog.format_type(a.atttypid,a.atttypmod) AS data_type,
        a.attnotnull AS not_null, pg_catalog.pg_get_expr(d.adbin,d.adrelid) AS default_expression,
        a.attidentity::text AS identity_type, a.attgenerated::text AS generated_type
        FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
        WHERE n.nspname='public' AND c.relkind IN ('r','p') AND a.attnum>0 AND NOT a.attisdropped""",
    "constraints": """SELECT c.relname AS table_name, k.conname AS constraint_name,
        k.contype::text AS constraint_type, pg_catalog.pg_get_constraintdef(k.oid) AS definition,
        k.convalidated AS validated, k.condeferrable AS deferrable, k.condeferred AS initially_deferred
        FROM pg_catalog.pg_constraint k JOIN pg_catalog.pg_class c ON c.oid=k.conrelid
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p')""",
    "indexes": """SELECT c.relname AS table_name, i.relname AS index_name,
        pg_catalog.pg_get_indexdef(i.oid) AS definition, x.indisprimary AS is_primary,
        x.indisunique AS is_unique, x.indisvalid AS is_valid, x.indisready AS is_ready
        FROM pg_catalog.pg_index x JOIN pg_catalog.pg_class c ON c.oid=x.indrelid
        JOIN pg_catalog.pg_class i ON i.oid=x.indexrelid
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p')""",
    "sequences": """SELECT schemaname, sequencename, data_type::text AS data_type,
        start_value, min_value, max_value, increment_by, cycle, cache_size
        FROM pg_catalog.pg_sequences WHERE schemaname='public'""",
    "sequence_dependencies": """SELECT s.relname AS sequence_name, t.relname AS table_name,
        a.attname AS column_name, d.deptype::text AS dependency_type
        FROM pg_catalog.pg_depend d JOIN pg_catalog.pg_class s ON s.oid=d.objid
        JOIN pg_catalog.pg_namespace ns ON ns.oid=s.relnamespace
        JOIN pg_catalog.pg_class t ON t.oid=d.refobjid
        JOIN pg_catalog.pg_namespace nt ON nt.oid=t.relnamespace
        JOIN pg_catalog.pg_attribute a ON a.attrelid=t.oid AND a.attnum=d.refobjsubid
        WHERE d.classid='pg_catalog.pg_class'::regclass
          AND d.refclassid='pg_catalog.pg_class'::regclass AND d.objsubid=0
          AND ns.nspname='public' AND nt.nspname='public' AND s.relkind='S' AND d.deptype IN ('a','i')""",
    "triggers": """SELECT c.relname AS table_name, t.tgname AS trigger_name,
        pg_catalog.pg_get_triggerdef(t.oid) AS definition
        FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND NOT t.tgisinternal""",
    "functions": """SELECT p.proname AS function_name, p.prokind::text AS function_kind,
        pg_catalog.pg_get_function_identity_arguments(p.oid) AS identity_arguments,
        p.prosecdef AS security_definer
        FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname='public'""",
    "extensions": """SELECT extname, extversion FROM pg_catalog.pg_extension""",
    "additional_relations": """SELECT n.nspname AS schema_name, c.relname AS relation_name,
        c.relkind::text AS relation_type FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('v','m','f','c')""",
})


class InspectorError(RuntimeError):
    """Sanitized connection or catalog error."""


class InspectorSecurityError(InspectorError):
    """Required database safety condition was not established."""


def inspect_schema(engine):
    """Return metadata from an explicitly supplied, caller-owned SQLAlchemy engine.

    No engine creation or URL handling here. The caller must enforce connection
    timeout and dispose of the engine. No user-provided SQL is accepted.
    """
    try:
        if engine.dialect.name != "postgresql":
            raise InspectorSecurityError("PostgreSQL required")
        with engine.connect() as conn:
            with conn.begin():
                conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
                conn.execute(text("SET LOCAL statement_timeout = '10s'"))
                conn.execute(text("SET LOCAL lock_timeout = '5s'"))
                conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
                checks = (
                    ("SHOW transaction_read_only", "on"),
                    ("SHOW transaction_isolation", "repeatable read"),
                    ("SHOW statement_timeout", "10s"),
                    ("SHOW lock_timeout", "5s"),
                    ("SHOW search_path", "pg_catalog, public"),
                )
                for sql, expected in checks:
                    if conn.execute(text(sql)).scalar_one() != expected:
                        raise InspectorSecurityError("Transaction guard failed")
                version = conn.execute(text("SHOW server_version_num")).scalar_one()
                if not isinstance(version, str) or not version.isdecimal() or int(version)//10000 != 16:
                    raise InspectorSecurityError("PostgreSQL 16 required")
                return {name: [dict(row) for row in conn.execute(text(sql)).mappings()]
                        for name, sql in QUERIES.items()}
    except InspectorSecurityError:
        raise
    except Exception:
        raise InspectorError("Catalog inspection failed") from None
