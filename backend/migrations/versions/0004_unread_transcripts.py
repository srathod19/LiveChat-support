from alembic import op
from app.models import Transcript

revision = "0004"
down_revision = "0003"

def upgrade():
    op.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS staff_read_seq integer NOT NULL DEFAULT 0")
    Transcript.__table__.create(op.get_bind(), checkfirst=True)

def downgrade():
    op.drop_table("transcripts")
    op.drop_column("conversations", "staff_read_seq")
