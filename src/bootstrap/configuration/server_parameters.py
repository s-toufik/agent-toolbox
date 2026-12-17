from dataclasses import dataclass

from pycraftcore.application_configuration.model import AsgiServer
from pycraftcore.oidc import ResourceServerSettings


@dataclass(frozen=True, slots=True)
class ServerParameters:
    resource_server: ResourceServerSettings
    allowed_hosts: tuple[str, ...] = ()

    @classmethod
    def of(cls, server: AsgiServer) -> ServerParameters:
        hosts: str = str(server.parameters.get("allowed_hosts") or "")
        return cls(
            resource_server=ResourceServerSettings.of(server.parameters["resource_server"]),
            allowed_hosts=tuple(host.strip() for host in hosts.split(",") if host.strip()),
        )
