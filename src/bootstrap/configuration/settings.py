import os
from dataclasses import dataclass
from pathlib import Path

import dotenv

TRUTHY: frozenset[str] = frozenset({"true", "1", "yes", "on"})


@dataclass(frozen=True, slots=True)
class ProcessSettings:
    role: str
    environment: str
    configuration_directory: Path
    working_directory: Path | None = None
    sandbox_tool_access: bool = False
    deployment_environment: str = "unknown"

    @classmethod
    def for_role(cls, role: str) -> ProcessSettings:
        dotenv.load_dotenv()
        working_directory = os.getenv("WORKING_DIRECTORY")
        return cls(
            role=role,
            environment=os.getenv("APP_ENV", "debug"),
            configuration_directory=Path(os.getenv("CONFIGURATION_DIR", "./config")),
            working_directory=Path(working_directory) if working_directory else None,
            sandbox_tool_access=os.getenv("SANDBOX_TOOL_ACCESS", "").lower() in TRUTHY,
            deployment_environment=os.getenv("DEPLOYMENT_ENVIRONMENT", "unknown"),
        )
