"""SkillWeaver practice on the webarena-shopping store, as a Harbor installed agent.

``-a sw_practice:SkillWeaverPracticeAgent`` with this directory and the shared adapter directory on
PYTHONPATH. It is PenguinAgent (the shared adapter, unchanged) with a different run step:

- install: PenguinAgent's own install (the CLI from the bundle, the one model entry, the throw-away
  data root), then the SkillWeaver plugin package, checked against its SHA-256, and practice.sh;
- run: practice.sh starts the server, installs the plugin on the server, creates the controller
  agent with the plugin and the browser, sends the practice request (the task instruction) and,
  once the controller has shown its plan, the go-ahead in the same Session; then it collects the
  cost, every agent's Traces, the controller's practice records, and the Target's Agent State and
  snapshots (H1 = v1, final = the last one) under /logs/agent/practice/.

The environment is the benchmark's own (a fresh store, the customer signed in, the Agent's network
limited to the store and the model API), so practice runs on a store nobody else uses and that is
discarded afterwards, and the Target cannot fetch WebArena's answers from the Internet.
"""
from __future__ import annotations

import hashlib
import shlex
import tempfile
from pathlib import Path
from typing import Any

from harbor.agents.installed.base import with_prompt_template
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from pydantic import Field

from penguin_agent.agent import INSTRUCTION_PATH, PREFIX, PenguinAgent, PenguinOptions

HERE = Path(__file__).resolve().parent
GO_AHEAD = (
    "Go ahead with exactly the plan you showed: practice only, no Benchmark, the iterations, "
    "site and runtime stated in my request. Run every iteration to the end without asking again, "
    "then give the final report."
)


class PracticeOptions(PenguinOptions):
    plugin_package: str = Field(description="Host path of the plugin's release tarball (npm pack output).")
    plugin_sha256: str = Field(description="Expected SHA-256 of plugin_package; a mismatch stops the install.")
    controller_id: str = Field(default="sw_controller", description="Agent that runs the SkillWeaver Skill.")
    go_ahead: str = Field(default=GO_AHEAD, description="Second message of the Session, after the plan.")
    plan_timeout: str = Field(default="30m", description="`penguin run --timeout` for the first message.")
    preflight: bool = Field(
        default=False,
        description="Set everything up and record it, then stop before the first model call.",
    )


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class SkillWeaverPracticeAgent(PenguinAgent):
    """PenguinAgent whose run step is SkillWeaver's practice loop (see the module docstring)."""

    options_model = PracticeOptions
    options: PracticeOptions

    @staticmethod
    def name() -> str:
        return "skillweaver-practice"

    async def install(self, environment: BaseEnvironment) -> None:
        await super().install(environment)
        package = Path(self.options.plugin_package).expanduser()
        if not package.is_file():
            raise ValueError(f"plugin_package {package} is not a file")
        digest = _sha256(package)
        if digest != self.options.plugin_sha256:
            raise ValueError(f"plugin_package SHA-256 {digest} != expected {self.options.plugin_sha256}")
        await environment.upload_file(package, str(PREFIX / "plugin.tgz"))
        await environment.upload_file(HERE / "practice.sh", str(PREFIX / "practice.sh"))
        logs = self.environment_logs_dir
        await self.exec_as_root(
            environment,
            command=(
                f"rm -rf {PREFIX}/plugin && mkdir -p {PREFIX}/plugin {logs}/practice && "
                f"tar -xzf {PREFIX}/plugin.tgz -C {PREFIX}/plugin --no-same-owner && "
                f"chmod -R a+rX {PREFIX}/plugin && chmod 755 {PREFIX}/practice.sh && "
                f"printf '%s\\n' {shlex.quote(digest + '  ' + package.name)} > {logs}/practice/plugin-sha256.txt"
            ),
        )

    @with_prompt_template
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        provider, model_id = self._model_ref()
        opts = self.options
        with tempfile.TemporaryDirectory(prefix="sw-practice-") as tmp:
            for name, text in (("instruction.md", instruction), ("go-ahead.md", opts.go_ahead)):
                local = Path(tmp) / name
                local.write_text(text, encoding="utf-8")
                await environment.upload_file(local, str(PREFIX / name))
        await self.exec_as_root(environment, command=f"chmod 644 {INSTRUCTION_PATH} {PREFIX}/go-ahead.md")
        run_timeout = self.run_timeout_sec()
        env: dict[str, Any] = {
            "PENGUIN_HOME": str(PREFIX / "home"),
            "PENGUIN_LANG": "en",
            "PENGUIN_UPDATE_CHECK": "off",
            "PB_PREFIX": str(PREFIX),
            "PB_LOGS": str(self.environment_logs_dir),
            "PB_PROJECT": opts.project_id,
            "PB_CONTROLLER": opts.controller_id,
            "PB_PROVIDER": provider,
            "PB_MODEL": model_id,
            "PB_THINKING": opts.thinking,
            "PB_TIMEOUT": "" if run_timeout is None else str(run_timeout),
            "PB_PLAN_TIMEOUT": opts.plan_timeout,
            "PB_ABORT_WAIT": str(opts.abort_wait_sec),
            "PB_PREFLIGHT": "1" if opts.preflight else "",
        }
        await self.exec_as_agent(environment, command=f"bash {PREFIX}/practice.sh", env=env)
