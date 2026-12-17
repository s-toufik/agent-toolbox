from pycraftcore.logger.enum import LogLevel

import bootstrap.di.base_di as base_di_module
from bootstrap.di.base_di import BaseDI
from tests.support.null_telemetry import NullTelemetryProvider


def test_configuration_loads_the_real_tree(make_settings) -> None:
    di = BaseDI(make_settings())

    assert di._configuration.connector.mcp("self").transport == "streamable_http"


def test_loading_the_configuration_applies_its_log_level_first(make_settings, monkeypatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    applied: list[str] = []
    monkeypatch.setattr(base_di_module, "configure_logging", applied.append)
    di = BaseDI(make_settings())

    _ = di._configuration

    assert applied == [LogLevel.WARNING]


def test_telemetry_names_the_service_after_the_application(make_settings) -> None:
    di = BaseDI(make_settings(role="toolbox"))

    provider = di._telemetry_provider

    assert isinstance(provider, NullTelemetryProvider)
    assert provider.service_name == "agent-toolbox"


async def test_shutdown_telemetry_is_a_no_op_when_never_constructed(make_settings) -> None:
    di = BaseDI(make_settings())

    await di._shutdown_telemetry()


async def test_shutdown_telemetry_shuts_down_and_evicts_the_cached_provider(make_settings) -> None:
    di = BaseDI(make_settings())
    provider = di._telemetry_provider
    assert isinstance(provider, NullTelemetryProvider)
    assert "_telemetry_provider" in di.__dict__

    await di._shutdown_telemetry()

    assert provider.is_shut_down
    assert "_telemetry_provider" not in di.__dict__
