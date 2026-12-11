import pytest
from unittest.mock import MagicMock
from fastapi.testclient import TestClient
from app.main import app
import app.core.supabase as supabase_module
import app.services.email_service as email_module

class MockMutationBuilder:
    """Respuesta de insert/update/delete en el cliente real: solo filtros y
    execute (sin select/single), y `data` siempre es una lista de filas."""

    def __init__(self, data=None, error=None):
        if data is None:
            data = []
        self._data = data if isinstance(data, list) else [data]
        self._error = error

    def eq(self, *args, **kwargs):
        return self

    def neq(self, *args, **kwargs):
        return self

    def is_(self, *args, **kwargs):
        return self

    def execute(self):
        if self._error:
            raise self._error
        mock_response = MagicMock()
        mock_response.data = self._data
        return mock_response


class MockQueryBuilder:
    def __init__(self, data=None, error=None):
        self._data = data if data is not None else []
        self._error = error

    def select(self, *args, **kwargs):
        return self

    def insert(self, *args, **kwargs):
        return MockMutationBuilder(self._data, self._error)

    def update(self, *args, **kwargs):
        return MockMutationBuilder(self._data, self._error)

    def delete(self, *args, **kwargs):
        return MockMutationBuilder(self._data, self._error)

    def eq(self, *args, **kwargs):
        return self

    def neq(self, *args, **kwargs):
        return self

    def is_(self, *args, **kwargs):
        return self

    def order(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def single(self):
        return self

    def maybe_single(self):
        return self

    def execute(self):
        if self._error:
            raise self._error
        mock_response = MagicMock()
        mock_response.data = self._data
        return mock_response


class MockStorageBucket:
    def __init__(self):
        pass

    def upload(self, path, file, file_options=None):
        return {"data": {"path": path}, "error": None}

    def get_public_url(self, path):
        return f"https://mock-supabase.co/storage/v1/object/public/{path}"


class MockSupabaseClient:
    def __init__(self):
        self.tables = {}
        self.storage_mock = MagicMock()
        self.storage_mock.from_ = MagicMock(return_value=MockStorageBucket())

    @property
    def storage(self):
        return self.storage_mock

    def from_(self, table_name: str):
        if table_name in self.tables:
            return self.tables[table_name]
        return MockQueryBuilder()

    def set_table_mock(self, table_name: str, builder: MockQueryBuilder):
        self.tables[table_name] = builder


@pytest.fixture
def mock_supabase(monkeypatch):
    client = MockSupabaseClient()
    monkeypatch.setattr(supabase_module, "supabase", client)
    return client


@pytest.fixture
def mock_email(monkeypatch):
    mock_send = MagicMock()
    async def fake_send(*args, **kwargs):
        return True
    mock_send.side_effect = fake_send
    monkeypatch.setattr(email_module.EmailService, "send_email", fake_send)
    return mock_send


@pytest.fixture
def client(mock_supabase, mock_email):
    return TestClient(app)


# ---- Autenticación (ADR-0014) ----
# Secreto solo de prueba (64 caracteres). Todas las pruebas parten de AUTH_REQUIRED=false, como el valor por defecto,
# aunque el backend/.env local diga otra cosa.
SECRETO_DE_PRUEBA = "secreto-de-prueba-solo-para-tests-" + "0123456789" * 3


@pytest.fixture(autouse=True)
def config_auth_de_prueba(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "JWT_SECRET", SECRETO_DE_PRUEBA)
    monkeypatch.setattr(settings, "JWT_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_EXPIRE_MINUTES", 300)
    monkeypatch.setattr(settings, "AUTH_REQUIRED", False)
    return settings


@pytest.fixture
def auth_requerida(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "AUTH_REQUIRED", True)


@pytest.fixture
def token_de():
    """token_de("medico", id_usuario, id_rol) -> encabezados con Authorization: Bearer."""
    from app.core.auth_jwt import crear_token

    def fabricar(rol: str, id_usuario: int, id_rol: int) -> dict:
        token, _ = crear_token(id_usuario, rol, id_rol)
        return {"Authorization": f"Bearer {token}"}

    return fabricar
