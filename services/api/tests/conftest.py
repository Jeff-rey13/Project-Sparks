import os
import tempfile
from pathlib import Path

import pytest

_tmp = Path(tempfile.mkdtemp(prefix="sparks-test-"))
os.environ["NOONGUARD_DATA_DIR"] = str(_tmp)
os.environ["NOONGUARD_DB"] = str(_tmp / "test.duckdb")


@pytest.fixture(scope="session")
def generated():
    from app.data.generator import generate

    return generate(seed=42)


@pytest.fixture(scope="session")
def loaded():
    from app.pipeline.ingest import reset_sample

    return reset_sample(seed=42, write_files=False)


@pytest.fixture(scope="session")
def client(loaded):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)
