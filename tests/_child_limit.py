"""Test-only time limit for a child process that must not block."""

# This limit only ends a child that blocks for ever, for example on a FIFO without a
# writer. It also covers the start of Python, so a busy computer must not reach it.
CHILD_LIMIT_SECONDS = 60
