from django.db import migrations


def create_immutable_entry_triggers(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        schema_editor.execute(
            "DROP TRIGGER IF EXISTS ledger_entry_no_update;"
        )
        schema_editor.execute(
            "DROP TRIGGER IF EXISTS ledger_entry_no_delete;"
        )
        schema_editor.execute(
            """
            CREATE TRIGGER ledger_entry_no_update
            BEFORE UPDATE ON ledger_ledgerentry
            BEGIN
                SELECT RAISE(ABORT, 'ledger entries are immutable');
            END;
            """
        )
        schema_editor.execute(
            """
            CREATE TRIGGER ledger_entry_no_delete
            BEFORE DELETE ON ledger_ledgerentry
            BEGIN
                SELECT RAISE(ABORT, 'ledger entries are immutable');
            END;
            """
        )
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            """
            CREATE OR REPLACE FUNCTION ledger_reject_entry_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'ledger entries are immutable';
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        schema_editor.execute(
            """
            DROP TRIGGER IF EXISTS ledger_entry_no_update_or_delete
            ON ledger_ledgerentry;
            """
        )
        schema_editor.execute(
            """
            CREATE TRIGGER ledger_entry_no_update_or_delete
            BEFORE UPDATE OR DELETE ON ledger_ledgerentry
            FOR EACH ROW EXECUTE FUNCTION ledger_reject_entry_mutation();
            """
        )


def drop_immutable_entry_triggers(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        schema_editor.execute("DROP TRIGGER IF EXISTS ledger_entry_no_update;")
        schema_editor.execute("DROP TRIGGER IF EXISTS ledger_entry_no_delete;")
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "DROP TRIGGER IF EXISTS ledger_entry_no_update_or_delete "
            "ON ledger_ledgerentry;"
        )
        schema_editor.execute(
            "DROP FUNCTION IF EXISTS ledger_reject_entry_mutation();"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0003_remove_ledgerentry_ledger_entry_nonzero_amount_and_more"),
    ]

    operations = [
        migrations.RunPython(
            create_immutable_entry_triggers,
            reverse_code=drop_immutable_entry_triggers,
        ),
    ]
