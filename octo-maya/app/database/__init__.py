from .services import MongoDB

db = MongoDB()

__all__ = ["db", "MongoDB"]
