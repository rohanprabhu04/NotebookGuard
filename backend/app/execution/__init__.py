"""Trusted execution controller package (Owner: Member 4)."""

from .container_manager import (
    ContainerRunOutcome,
    StagedResource,
    run_notebook_container,
    sweep_orphan_containers,
    validate_staged_relative_path,
)
from .controller import execute_version
from .environment_manager import (
    ProfileSpec,
    SandboxUnavailableError,
    clear_environment_cache,
    get_environment,
    get_profile_spec,
)
from .result_collector import (
    ExpectedCodeCell,
    UntrustedOutputError,
    cleanup_stale_artifact_staging,
    collect_execution_outputs,
)

__all__ = [
    "ContainerRunOutcome",
    "ExpectedCodeCell",
    "ProfileSpec",
    "SandboxUnavailableError",
    "StagedResource",
    "UntrustedOutputError",
    "cleanup_stale_artifact_staging",
    "clear_environment_cache",
    "collect_execution_outputs",
    "execute_version",
    "get_environment",
    "get_profile_spec",
    "run_notebook_container",
    "sweep_orphan_containers",
    "validate_staged_relative_path",
]
