from alembic import op

revision = "0002"
down_revision = "0001"

# IF NOT EXISTS: 0001 builds from the current models on a fresh database.
COLUMNS = {
    "inboxes": {"website_url": "varchar NOT NULL DEFAULT ''",
                "greeting": "varchar NOT NULL DEFAULT 'Hi! How can we help?'",
                "theme_color": "varchar NOT NULL DEFAULT '#2563eb'",
                "form_enabled": "boolean NOT NULL DEFAULT false",
                "form_fields": "jsonb NOT NULL DEFAULT '[]'"},
    "conversations": {"answers": "jsonb NOT NULL DEFAULT '[]'",
                      "visitor": "jsonb NOT NULL DEFAULT '{}'"},
}

def upgrade():
    for table, columns in COLUMNS.items():
        for name, ddl in columns.items():
            op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {ddl}")

def downgrade():
    for table, columns in COLUMNS.items():
        for name in columns:
            op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {name}")
