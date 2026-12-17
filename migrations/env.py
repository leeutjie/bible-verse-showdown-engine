import os

from alembic import context
from sqlmodel import SQLModel, create_engine

from verse_showdown import models  # noqa: F401

database_url = os.environ["VERSE_DATABASE_URL"]

if context.is_offline_mode():
    context.configure(url=database_url, target_metadata=SQLModel.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=SQLModel.metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
