"""Integrations register their adapters; the engine imports no platform implementation."""
from django.conf import settings

_adapters = {}


def register_adapter(platform, adapter):
    if platform in _adapters and _adapters[platform] is not adapter:
        raise ValueError(f"Duplicate adapter for {platform}")
    _adapters[platform] = adapter


def adapter_class(platform=None):
    name = platform or settings.POLICYKIT_RUNTIME_PLATFORM
    if name not in _adapters:
        raise ValueError(f"No runtime adapter registered for {name}")
    return _adapters[name]


def adapter_for(community, platform=None):
    if platform is not None and not has_adapter(platform.platform):
        platform = None
    cls = adapter_class(platform.platform if platform else None)
    return cls(community, platform=platform)


def has_adapter(platform):
    return platform in _adapters
