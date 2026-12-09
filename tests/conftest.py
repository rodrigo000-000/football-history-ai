import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["DATA_DIR"] = _tmp
os.environ["ADMIN_PASSWORD"] = "test"
os.environ["SECRET_KEY"] = "kRJ2nC7W0ucUZ3xYb4nqk3QmQ0X9a0WcF0vO1bLzUjM="

from app.db import init_db  # noqa: E402

init_db()
