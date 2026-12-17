from pycraftcore.file_handler.adapter import Handler

from agent_toolbox.adapter.outbound.file.reader_tool import ReadFile
from agent_toolbox.adapter.outbound.file.writer_tool import WriteFile
from agent_toolbox.application.port.outbound.tool_port import Tool
from agent_toolbox.domain.model.working_directory import WorkingDirectory


class InternalToolsDI:
    def __init__(self, working_directory: WorkingDirectory | None) -> None:
        self._working_directory = working_directory

    def tools(self) -> tuple[Tool, ...]:
        return (
            ReadFile(Handler, self._working_directory),
            WriteFile(Handler, self._working_directory),
        )
