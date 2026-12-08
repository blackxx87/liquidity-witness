from contextlib import contextmanager

from witness.visitors import Visitors


@contextmanager
def watch_space():
    visitors = Visitors()
    try:
        with visitors.use(visitors.visit(None)):
            yield
    finally:
        visitors.close()
