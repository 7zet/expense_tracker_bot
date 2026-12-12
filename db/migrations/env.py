from alembic import context

from config import load_config
from db.migrate import engine

url = context.config.attributes.get("url") or load_config().database_url
with engine(url).connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
