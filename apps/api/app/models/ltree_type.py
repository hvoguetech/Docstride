"""Custom SQLAlchemy type for PostgreSQL ltree."""

from sqlalchemy import types


class LtreeType(types.UserDefinedType):
    """SQLAlchemy type for PostgreSQL ltree extension."""

    cache_ok = True

    def get_col_spec(self):
        return "LTREE"

    def bind_processor(self, dialect):
        def process(value):
            return value
        return process

    def result_processor(self, dialect, coltype):
        def process(value):
            return value
        return process


# Alias for easy import
LTREE = LtreeType