from alembic import op
from app.models import Event

revision = "0003"
down_revision = "0002"

def upgrade():
    Event.__table__.create(op.get_bind(), checkfirst=True)
    op.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS last_replier_id uuid")

def downgrade():
    op.drop_table("conversation_events")
    op.drop_column("conversations", "last_replier_id")
