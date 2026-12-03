from alembic import context
from sqlalchemy import create_engine

from bagpipe.library.db import database_url
from bagpipe.library.models import Base

engine = create_engine(context.config.attributes.get("url") or database_url())
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
