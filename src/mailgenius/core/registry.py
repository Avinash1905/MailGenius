"""Generic plugin registry and lightweight dependency injection container."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar, overload

from mailgenius.core.exceptions import DuplicateEntryError, NotFoundError

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class PluginDescriptor(Generic[T]):
    """Metadata wrapper stored for each registered plugin."""

    name: str
    item: T
    version: str = "1.0.0"
    description: str = ""
    tags: frozenset[str] = field(default_factory=frozenset)


class PluginRegistry(Generic[T]):
    """Thread-safe named registry for classifiers, parsers, and adapters."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace
        self._lock = threading.RLock()
        self._entries: dict[str, PluginDescriptor[T]] = {}

    def register(
        self,
        name: str,
        item: T,
        *,
        version: str = "1.0.0",
        description: str = "",
        tags: frozenset[str] | set[str] | tuple[str, ...] = (),
        replace: bool = False,
    ) -> T:
        key = name.strip().lower()
        if not key:
            raise ValueError(f"Plugin name in {self.namespace!r} cannot be empty")
        with self._lock:
            if key in self._entries and not replace:
                raise DuplicateEntryError(
                    f"Plugin {key!r} is already registered in {self.namespace!r}",
                    context={"namespace": self.namespace, "name": key},
                )
            self._entries[key] = PluginDescriptor(
                name=key,
                item=item,
                version=version,
                description=description,
                tags=frozenset(tag.lower() for tag in tags),
            )
        return item

    def plugin(
        self,
        name: str,
        *,
        version: str = "1.0.0",
        description: str = "",
        tags: frozenset[str] | set[str] | tuple[str, ...] = (),
        replace: bool = False,
    ) -> Callable[[T], T]:
        """Decorator registering a class or callable under ``name``."""

        def decorator(target: T) -> T:
            return self.register(
                name,
                target,
                version=version,
                description=description,
                tags=tags,
                replace=replace,
            )

        return decorator

    def get(self, name: str) -> T:
        return self.get_descriptor(name).item

    def get_descriptor(self, name: str) -> PluginDescriptor[T]:
        key = name.strip().lower()
        with self._lock:
            descriptor = self._entries.get(key)
        if descriptor is None:
            raise NotFoundError(
                f"Plugin {key!r} not found in {self.namespace!r}",
                context={"namespace": self.namespace, "name": key},
            )
        return descriptor

    def find_by_tag(self, tag: str) -> list[PluginDescriptor[T]]:
        target = tag.strip().lower()
        with self._lock:
            return [desc for desc in self._entries.values() if target in desc.tags]

    def unregister(self, name: str) -> bool:
        key = name.strip().lower()
        with self._lock:
            return self._entries.pop(key, None) is not None

    def names(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._entries))

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __contains__(self, name: object) -> bool:
        if not isinstance(name, str):
            return False
        with self._lock:
            return name.strip().lower() in self._entries

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def __iter__(self) -> Iterator[PluginDescriptor[T]]:
        with self._lock:
            snapshot = list(self._entries.values())
        return iter(snapshot)


@dataclass(slots=True)
class _Binding:
    factory: Callable[[Container], Any]
    singleton: bool
    resolved: bool = False
    instance: Any = None


class Container:
    """Minimal dependency-injection container with singleton and factory bindings."""

    def __init__(self, parent: Container | None = None) -> None:
        self._parent = parent
        self._lock = threading.RLock()
        self._bindings: dict[Any, _Binding] = {}
        self._resolving: set[Any] = set()

    def register_instance(self, token: type[T] | str, instance: T) -> T:
        with self._lock:
            self._bindings[token] = _Binding(
                factory=lambda _: instance,
                singleton=True,
                resolved=True,
                instance=instance,
            )
        return instance

    def register_factory(
        self,
        token: type[T] | str,
        factory: Callable[[Container], T],
        *,
        singleton: bool = True,
    ) -> None:
        with self._lock:
            self._bindings[token] = _Binding(factory=factory, singleton=singleton)

    @overload
    def resolve(self, token: type[T]) -> T: ...

    @overload
    def resolve(self, token: str) -> Any: ...

    def resolve(self, token: type[Any] | str) -> Any:
        with self._lock:
            binding = self._bindings.get(token)
            if binding is None:
                if self._parent is not None:
                    return self._parent.resolve(token)
                raise NotFoundError(
                    f"No binding registered for dependency {token!r}",
                    context={"token": repr(token)},
                )
            if binding.singleton and binding.resolved:
                return binding.instance
            if token in self._resolving:
                raise DuplicateEntryError(
                    f"Circular dependency detected while resolving {token!r}",
                    code="CIRCULAR_DEPENDENCY",
                )
            self._resolving.add(token)
            try:
                instance = binding.factory(self)
            finally:
                self._resolving.discard(token)
            if binding.singleton:
                binding.instance = instance
                binding.resolved = True
            return instance

    def create_child(self) -> Container:
        """Create a scoped child container delegating unresolved lookups upward."""
        return Container(parent=self)

    def has(self, token: type[Any] | str) -> bool:
        with self._lock:
            if token in self._bindings:
                return True
        return self._parent.has(token) if self._parent is not None else False
