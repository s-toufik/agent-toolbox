import asyncio
from functools import cached_property

from pycraftcore.application_configuration import ApplicationConfiguration
from pycraftcore.application_configuration.model import AsgiServer, TelemetryConnector
from pycraftcore.logger import configure_logging
from pycraftcore.logger.adapter import StandardLogger
from pycraftcore.logger.port import Logger
from pycraftcore.telemetry.adapter import OpenTelemetryProvider
from pycraftcore.telemetry.port import TelemetryProvider

from bootstrap.application.application_metadata import APPLICATION_NAME
from bootstrap.configuration.application_configuration import SetApplicationConfiguration
from bootstrap.configuration.server_parameters import ServerParameters
from bootstrap.configuration.settings import ProcessSettings
from bootstrap.constant import SERVER_NAME


class BaseDI:
    def __init__(self, settings: ProcessSettings) -> None:
        self._settings = settings

    @cached_property
    def _configuration(self) -> ApplicationConfiguration:
        configuration = SetApplicationConfiguration(self._settings, self._logging)()
        configure_logging(configuration.log)
        return configuration

    @cached_property
    def _server(self) -> AsgiServer:
        return self._configuration.server.asgi(SERVER_NAME)

    @cached_property
    def _server_parameters(self) -> ServerParameters:
        return ServerParameters.of(self._server)

    @cached_property
    def _logging(self) -> Logger:
        return StandardLogger()

    @cached_property
    def _telemetry_provider(self) -> TelemetryProvider:
        connector: TelemetryConnector = self._configuration.connector.telemetry("open_telemetry")
        return OpenTelemetryProvider(
            service_name=APPLICATION_NAME,
            environment=self._configuration.env,
            otlp_endpoint=connector.endpoint,
        )

    async def _shutdown_telemetry(self) -> None:
        provider = self.__dict__.pop("_telemetry_provider", None)
        if provider is not None:
            await asyncio.to_thread(provider.shutdown)
