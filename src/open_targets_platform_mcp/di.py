"""DI mechanism: a small key-value container and an async provider marker."""

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from types import TracebackType
from typing import TypeVar, cast

from fastmcp.server.context import Context
from fastmcp.server.dependencies import get_context
from uncalled_for import Provider, get_signature
from uncalled_for.frames import current_frame

_T = TypeVar("_T")


class Container:
    """Resolve dependency keys to materialized implementations.

    Bindings hold instances, factory classes, or async factory functions.
    An instance binding returns the same implementation on every resolve;
    a factory binding is materialized on the first successful resolve and
    the resource is shared by every later resolve, including concurrent ones:
    each key has a lock, so two tasks that race to resolve it call the
    factory once. A failed materialization is not cached, so the next resolve
    retries. A factory class resolves its Inject()-marked parameters
    recursively from the container; an async factory function takes no
    arguments.
    """

    def __init__(self) -> None:
        """Initialize empty default, override, and materialized maps."""
        self._defaults: dict[type[object], object] = {}
        self._overrides: dict[type[object], object] = {}
        self._materialized: dict[type[object], object] = {}
        self._locks: dict[type[object], asyncio.Lock] = {}
        self._building: ContextVar[tuple[type[object], ...]] = ContextVar("container_building", default=())

    def bind_default(
        self,
        key: type[_T],
        impl: _T | type[_T] | Callable[[], Awaitable[_T]],
    ) -> None:
        """Bind the production implementation, class, or async factory."""
        self._defaults[key] = impl

    def override(
        self,
        key: type[_T],
        impl: _T | type[_T] | Callable[[], Awaitable[_T]],
    ) -> None:
        """Replace the binding until reset() restores the defaults."""
        self._overrides[key] = impl

    def reset(self) -> None:
        """Drop all overrides and materialized resources."""
        self._overrides.clear()
        self._materialized.clear()

    async def resolve(self, key: type[_T]) -> _T:
        """Return the implementation bound to a key, materialized once.

        An instance binding is returned unchanged; a factory class or
        async factory function is materialized on the first successful
        resolve, and the resource is shared by every later resolve.
        """
        impl = self._overrides.get(key)
        if impl is None:
            impl = self._defaults.get(key)
        if impl is None:
            msg = f"No binding for key {key!r}"
            raise LookupError(msg)
        if isinstance(impl, type) or inspect.iscoroutinefunction(impl):
            return cast("_T", await self._materialize(key, impl))
        return cast("_T", impl)

    async def _materialize(self, key: type[object], factory: object) -> object:
        """Return a factory binding's materialization, creating it if absent.

        The check runs twice: once to answer from the cache without taking the
        lock, and again under the key's lock, so a task that lost the race
        reads the instance the winner cached instead of calling the factory
        again. A factory class is constructed with its Inject()-marked
        parameters resolved from this container; an async factory function is
        called with no arguments. A failure caches nothing, so the next resolve
        retries.
        """
        if key in self._materialized:
            return self._materialized[key]
        chain = self._building.get()
        if key in chain:
            raise _cycle_error(key, chain)
        async with self._locks.setdefault(key, asyncio.Lock()):
            if key in self._materialized:
                return self._materialized[key]
            if isinstance(factory, type):
                materialized = await self._construct(key, factory)
            else:
                materialized = await cast("Callable[[], Awaitable[object]]", factory)()
            self._materialized[key] = materialized
            return materialized

    async def _construct(self, key: type[object], cls: type[object]) -> object:
        """Build an instance of a factory class, injecting marked parameters.

        Each parameter whose default is an Inject() marker is resolved from
        this container using the parameter's plain type annotation;
        parameters without the marker pass through untouched. The chain of
        keys under construction lives in a task-local context, so concurrent
        resolutions never observe each other's chains.
        """
        chain = self._building.get()
        if key in chain:
            raise _cycle_error(key, chain)
        token = self._building.set((*chain, key))
        try:
            kwargs: dict[str, object] = {}
            for name, parameter in inspect.signature(cls.__init__).parameters.items():
                if name == "self" or not isinstance(parameter.default, _InjectMarker):
                    continue
                annotation = parameter.annotation
                if not isinstance(annotation, type):
                    msg = (
                        f"Inject() on parameter {name!r} of "
                        f"{cls.__qualname__} requires a plain type "
                        f"annotation; found {annotation!r}"
                    )
                    raise TypeError(msg)
                kwargs[name] = await self.resolve(cast("type[object]", annotation))
            return cls(**kwargs)
        finally:
            self._building.reset(token)


def _cycle_error(key: type[object], chain: tuple[type[object], ...]) -> TypeError:
    """Return the error naming a dependency chain that closes on *key*."""
    names = " -> ".join([*(kind.__name__ for kind in chain), key.__name__])
    return TypeError(f"Circular dependency while constructing {names}")


def _container_from_context(ctx: Context) -> Container:
    """Return the container the server lifespan published under "container".

    FastMCP types the lifespan context as a mapping of arbitrary values, so
    the isinstance check pins the published value to a real Container.
    """
    value = ctx.lifespan_context.get("container")
    if not isinstance(value, Container):
        msg = "The server lifespan did not publish a Container; serve the app through create_server()"
        raise TypeError(msg)
    return value


class _InjectMarker(Provider[object]):
    """Keyless dependency marker bound to a parameter's annotated type."""

    def __init__(self, key: type[object] | None = None) -> None:
        """Hold the key whose implementation the container resolves.

        The key stays None until the marker binds to a parameter's annotation.
        """
        self._key = key

    def _bind_to_annotation(self, name: str) -> "_InjectMarker":
        """Return a copy bound to the annotated type of parameter *name*."""
        try:
            frame = current_frame()
        except RuntimeError:
            # Outside a resolution frame no parameter annotation is available;
            # dependency scanners that only inspect the marker keep it unbound.
            return self
        annotation = get_signature(frame.function).parameters[name].annotation
        if not isinstance(annotation, type):
            msg = (
                f"Inject() on parameter {name!r} of "
                f"{frame.function.__qualname__} requires a plain type "
                f"annotation; found {annotation!r}"
            )
            raise TypeError(msg)
        return _InjectMarker(annotation)

    def for_parameter(self, name: str) -> "_InjectMarker":
        """Bind the marker to the annotated type of parameter *name*."""
        if self._key is not None:
            return self
        return self._bind_to_annotation(name)

    def bind_to_parameter(self, name: str, value: object) -> "_InjectMarker":  # noqa: ARG002
        """Bind the marker to the annotated type of parameter *name*."""
        if self._key is not None:
            return self
        return self._bind_to_annotation(name)

    async def __aenter__(self) -> object:
        """Resolve the bound key from the served server's container."""
        if self._key is None:
            msg = (
                "This Inject() marker is unbound. Declare it as the default "
                "of a parameter with a plain type annotation, for example "
                "`executor: GraphQLTransportService = Inject()`."
            )
            raise RuntimeError(msg)
        try:
            ctx = get_context()
        except RuntimeError as err:
            # get_context() raises RuntimeError when no request is being served.
            msg = "Inject() resolves inside a served request; no active FastMCP context"
            raise RuntimeError(msg) from err
        return await _container_from_context(ctx).resolve(self._key)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Leave teardown to the container and the server lifespan."""


def Inject() -> _T:  # noqa: N802
    """Declare a container-resolved dependency for the annotated parameter.

    The static return type adopts the parameter's annotation (bidirectional
    inference), so `executor: GraphQLTransportService = Inject()` type-checks
    as the real type; at runtime the marker resolves the container binding.
    """
    return cast("_T", _InjectMarker())
