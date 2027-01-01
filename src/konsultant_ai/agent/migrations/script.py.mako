"""${message}"""

import sqlalchemy as sa
from alembic import op

revision = "${up_revision}"
down_revision = ${repr(down_revision).replace("'", '"')}


def upgrade() -> None:
    # Columns and tables with the functions of Alembic, SQL by hand for the rest (decision 0030).
    # A new column of `hand_offs` needs the view `for_consultant` dropped and made again.
    ${upgrades if upgrades else "pass"}
