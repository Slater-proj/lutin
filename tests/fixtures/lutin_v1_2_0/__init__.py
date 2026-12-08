"""The store of Lutin 1.2.0, to check that 1.x still opens a database migrated by V2 (docs/v2/MIGRATION_AND_ROLLBACK.md,
section 5). `store.py` is the file of the v1.2.0 tag, byte for byte (tests/test_schema_migrations.py checks it against the
tag when git has it); `core` and `i18n` are the two names it reads from the rest of Lutin, reduced to what it needs."""
