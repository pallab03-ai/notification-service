"""Architecture-skeleton verification tests.

These tests confirm that the Phase 1 architecture skeleton is
correctly wired: every package imports, every abstract class
refuses instantiation, every Protocol exists, concrete subclasses
work, and no module accidentally imports Phase 2 dependencies
(SQLAlchemy, Alembic, Redis, Celery, Firebase).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest


# ---------------------------------------------------------------------------
# Package import tests
# ---------------------------------------------------------------------------


class TestPackageImports:
    @pytest.mark.parametrize(
        "module_name",
        [
            "app.models",
            "app.schemas",
            "app.repositories",
            "app.services",
            "app.workers",
            "app.database",
            "app.utils",
            "app.interfaces",
        ],
    )
    def test_package_imports(self, module_name: str) -> None:
        __import__(module_name)


class TestNoPhase2Dependencies:
    """Phase 1 must not import libraries that belong to Phase 2+."""

    @pytest.mark.parametrize(
        "forbidden",
        [
            "sqlalchemy",
            "alembic",
            "redis",
            "celery",
            "firebase_admin",
            "jose",
            "passlib",
        ],
    )
    def test_no_forbidden_dependency_imported(self, forbidden: str) -> None:
        import app.models
        import app.repositories
        import app.services
        import app.workers
        import app.database
        import app.interfaces
        import app.schemas
        import app.utils

        modules = [
            app.models,
            app.repositories,
            app.services,
            app.workers,
            app.database,
            app.interfaces,
            app.schemas,
            app.utils,
        ]
        for module in modules:
            assert not hasattr(module, forbidden), (
                f"Module {module.__name__} must not import '{forbidden}' "
                "in Phase 1."
            )


# ---------------------------------------------------------------------------
# Abstract base class tests
# ---------------------------------------------------------------------------


class TestAbstractBases:
    def test_model_base_cannot_be_instantiated(self) -> None:
        from app.models.base import ModelBase

        with pytest.raises(TypeError):
            ModelBase()  # type: ignore[abstract]

    def test_repository_base_cannot_be_instantiated(self) -> None:
        from app.repositories.base import BaseRepository

        with pytest.raises(TypeError):
            BaseRepository()  # type: ignore[abstract]

    def test_service_base_cannot_be_instantiated(self) -> None:
        from app.services.base import BaseService

        with pytest.raises(TypeError):
            BaseService()  # type: ignore[abstract]

    def test_worker_base_rejects_empty_name(self) -> None:
        from app.workers.base import BaseWorker

        # Build a concrete subclass that delegates ``__init__`` so we can
        # exercise the empty-name validation without first having to
        # satisfy the abstract methods.
        class StubWorker(BaseWorker):
            async def run(self) -> None:  # type: ignore[override]
                pass

            async def stop(self) -> None:  # type: ignore[override]
                pass

            async def health(self) -> bool:  # type: ignore[override]
                return True

        with pytest.raises(ValueError):
            StubWorker("")

    def test_schema_base_inherits_basemodel(self) -> None:
        from app.schemas.base import SchemaBase
        from pydantic import BaseModel

        assert issubclass(SchemaBase, BaseModel)


# ---------------------------------------------------------------------------
# Protocol / interface tests
# ---------------------------------------------------------------------------


class TestProtocols:
    def test_repository_protocol_importable(self) -> None:
        from app.interfaces.repository import Repository

        assert Repository is not None

    def test_service_protocol_importable(self) -> None:
        from app.interfaces.service import Service

        assert Service is not None

    def test_worker_protocol_importable(self) -> None:
        from app.interfaces.worker import Worker

        assert Worker is not None

    def test_repository_is_runtime_checkable(self) -> None:
        from app.interfaces.repository import Repository

        class Fake:
            async def get(self, id: Any) -> Any: return None
            async def get_by_id(self, id: Any) -> Any: return None
            async def list(self, *, skip: int = 0, limit: int = 100) -> list[Any]: return []
            async def create(self, obj: Any) -> Any: return obj
            async def update(self, id: Any, obj: Any) -> Any: return obj
            async def delete(self, id: Any) -> bool: return True

        assert isinstance(Fake(), Repository)

    def test_service_is_runtime_checkable(self) -> None:
        from app.interfaces.service import Service

        class Fake:
            async def execute(self, *args: Any, **kwargs: Any) -> Any: return None

        assert isinstance(Fake(), Service)

    def test_worker_is_runtime_checkable(self) -> None:
        from app.interfaces.worker import Worker

        class Fake:
            async def run(self) -> None: pass
            async def stop(self) -> None: pass
            async def health(self) -> bool: return True

        assert isinstance(Fake(), Worker)


# ---------------------------------------------------------------------------
# Exception hierarchy tests
# ---------------------------------------------------------------------------


class TestExceptionHierarchy:
    @pytest.mark.parametrize(
        "exc_name",
        [
            "BaseApplicationException",
            "ValidationException",
            "RepositoryException",
            "ServiceException",
            "WorkerException",
            "ConfigurationException",
        ],
    )
    def test_exception_defined(self, exc_name: str) -> None:
        module = __import__("app.utils.exceptions", fromlist=[exc_name])
        assert hasattr(module, exc_name)

    def test_all_inherit_from_base(self) -> None:
        from app.utils.exceptions import (
            BaseApplicationException,
            ConfigurationException,
            RepositoryException,
            ServiceException,
            ValidationException,
            WorkerException,
        )

        for cls in (
            ValidationException,
            RepositoryException,
            ServiceException,
            WorkerException,
            ConfigurationException,
        ):
            assert issubclass(cls, BaseApplicationException)

    def test_exception_carries_code_and_message(self) -> None:
        from app.utils.exceptions import ValidationException

        exc = ValidationException("bad input", code="bad_input")
        assert exc.message == "bad input"
        assert exc.code == "bad_input"
        assert str(exc) == "bad input"

    def test_exception_default_code_is_class_name(self) -> None:
        from app.utils.exceptions import ValidationException

        exc = ValidationException("oops")
        assert exc.code == "ValidationException"


# ---------------------------------------------------------------------------
# Enum tests
# ---------------------------------------------------------------------------


class TestEnums:
    def test_app_environment_members(self) -> None:
        from app.utils.enums import AppEnvironment

        assert AppEnvironment.DEVELOPMENT.value == "development"
        assert AppEnvironment.TESTING.value == "testing"
        assert AppEnvironment.PRODUCTION.value == "production"
        assert AppEnvironment.STAGING.value == "staging"

    def test_worker_status_members(self) -> None:
        from app.utils.enums import WorkerStatus

        assert WorkerStatus.IDLE.value == "idle"
        assert WorkerStatus.RUNNING.value == "running"
        assert WorkerStatus.STOPPED.value == "stopped"
        assert WorkerStatus.ERRORED.value == "errored"

    def test_notification_status_members(self) -> None:
        from app.utils.enums import NotificationStatus

        assert NotificationStatus.PENDING.value == "pending"
        assert NotificationStatus.QUEUED.value == "queued"
        assert NotificationStatus.SENDING.value == "sending"
        assert NotificationStatus.DELIVERED.value == "delivered"
        assert NotificationStatus.FAILED.value == "failed"
        assert NotificationStatus.CANCELLED.value == "cancelled"


# ---------------------------------------------------------------------------
# Type alias tests
# ---------------------------------------------------------------------------


class TestTypeAliases:
    def test_uuid_alias_is_stdlib_uuid(self) -> None:
        from app.utils.types import UUID
        from uuid import UUID as PyUUID

        assert UUID is PyUUID

    def test_id_alias_is_union(self) -> None:
        from app.utils.types import ID

        assert ID is not None

    def test_timestamp_alias_is_datetime(self) -> None:
        from app.utils.types import Timestamp
        from datetime import datetime as PyDatetime

        assert Timestamp is PyDatetime

    def test_json_alias_accepts_primitives(self) -> None:
        # The alias is purely structural; the test is a smoke check.
        from app.utils.types import JSON

        assert JSON is not None


# ---------------------------------------------------------------------------
# Concrete-subclass instantiation tests
# ---------------------------------------------------------------------------


class TestConcreteSubclasses:
    def test_concrete_repository_subclass_works(self) -> None:
        from app.repositories.base import BaseRepository
        from app.models.base import ModelBase
        from app.utils.types import ID

        class FakeModel(ModelBase):
            @property
            def id(self) -> Any:  # type: ignore[override]
                return 1

            @property
            def created_at(self) -> datetime:  # type: ignore[override]
                return datetime.now(timezone.utc)

            @property
            def updated_at(self) -> datetime:  # type: ignore[override]
                return datetime.now(timezone.utc)

        class FakeRepository(BaseRepository[FakeModel]):
            async def get(self, id: ID) -> FakeModel | None:  # type: ignore[override]
                return None

            async def get_by_id(self, id: ID) -> FakeModel | None:  # type: ignore[override]
                return None

            async def list(self, *, skip: int = 0, limit: int = 100) -> list[FakeModel]:  # type: ignore[override]
                return []

            async def create(self, obj: FakeModel) -> FakeModel:  # type: ignore[override]
                return obj

            async def update(self, id: ID, obj: FakeModel) -> FakeModel:  # type: ignore[override]
                return obj

            async def delete(self, id: ID) -> bool:  # type: ignore[override]
                return True

        # Module 2.6 turned BaseRepository into a concrete
        # class: instantiating now requires a session and a
        # model class. The previous Phase 1.5 contract
        # (``BaseRepository()`` was an abstract type) has been
        # retired.
        from unittest.mock import AsyncMock

        from sqlalchemy.ext.asyncio import AsyncSession

        repo = FakeRepository(AsyncMock(spec=AsyncSession), FakeModel)
        assert repo is not None

    def test_concrete_worker_subclass_works(self) -> None:
        from app.utils.enums import WorkerStatus
        from app.workers.base import BaseWorker

        class FakeWorker(BaseWorker):
            async def run(self) -> None:  # type: ignore[override]
                self._set_status(WorkerStatus.RUNNING)

            async def stop(self) -> None:  # type: ignore[override]
                self._set_status(WorkerStatus.STOPPED)

            async def health(self) -> bool:  # type: ignore[override]
                return self._status == WorkerStatus.RUNNING

        w = FakeWorker("test-worker")
        assert w.name == "test-worker"
        assert w.status == WorkerStatus.IDLE
        assert "<FakeWorker" in repr(w)

    def test_concrete_model_subclass_works(self) -> None:
        from app.models.base import ModelBase

        class FakeModel(ModelBase):
            @property
            def id(self) -> Any:  # type: ignore[override]
                return 42

            @property
            def created_at(self) -> datetime:  # type: ignore[override]
                return datetime.now(timezone.utc)

            @property
            def updated_at(self) -> datetime:  # type: ignore[override]
                return datetime.now(timezone.utc)

        m = FakeModel()
        assert "FakeModel" in repr(m)

    def test_service_base_accepts_optional_repository(self) -> None:
        from app.services.base import BaseService

        class FakeService(BaseService[Any]):
            async def execute(self, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
                return None

        # A service without a repository is allowed.
        svc = FakeService()
        assert svc.repository is None

        repo_stub: Any = object()
        svc2 = FakeService(repository=repo_stub)
        assert svc2.repository is repo_stub


# ---------------------------------------------------------------------------
# Cross-package consistency
# ---------------------------------------------------------------------------


class TestCrossPackageConsistency:
    def test_all_bases_are_abstract(self) -> None:
        # Module 2.6 retired the abstract ``BaseRepository``
        # placeholder: the class is now a concrete,
        # SQLAlchemy-backed implementation. ``ModelBase``,
        # ``BaseService`` and ``BaseWorker`` are still
        # abstract; ``BaseRepository`` no longer is.
        from app.models.base import ModelBase
        from app.services.base import BaseService
        from app.workers.base import BaseWorker

        for cls in (ModelBase, BaseService, BaseWorker):
            assert cls.__abstractmethods__, (
                f"{cls.__name__} should declare abstract methods"
            )

    def test_responses_module_still_works(self) -> None:
        # Module 1.4's response factories must remain importable.
        from app.utils.responses import created_response, failure_response, success_response
        from app.schemas.response import APIResponse
        from app.schemas.errors import ErrorCode, ErrorDetail, ErrorPayload

        env = success_response(data={"x": 1})
        assert env.success is True
        assert ErrorCode.VALIDATION_ERROR == "validation_error"
        assert ErrorDetail(code="x", message="y").field is None
        assert ErrorPayload().errors == []
        assert failure_response().success is False
        assert created_response().success is True
        assert isinstance(env, APIResponse)
