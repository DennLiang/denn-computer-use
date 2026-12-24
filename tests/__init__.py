import os
import tempfile

# Keep session persistence out of the user's home during the test run.
os.environ.setdefault("DENN_STATE_DIR", tempfile.mkdtemp(prefix="denn-test-state-"))