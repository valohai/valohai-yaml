from __future__ import annotations

import copy
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

from valohai_yaml.commands import build_command
from valohai_yaml.objs.base import Item
from valohai_yaml.objs.environment_variable import EnvironmentVariable
from valohai_yaml.objs.input import Input
from valohai_yaml.objs.mount import Mount
from valohai_yaml.objs.parameter import Parameter, ValueType
from valohai_yaml.objs.parameter_map import ParameterMap
from valohai_yaml.objs.utils import (
    check_type_and_dictify,
    check_type_and_listify,
    consume_array_of,
    serialize_into,
)
from valohai_yaml.objs.workload_resources import WorkloadResources
from valohai_yaml.utils.duration import parse_duration
from valohai_yaml.utils.lint import lint_expression, lint_iterables
from valohai_yaml.utils.merge import merge_dicts, merge_simple

if TYPE_CHECKING:
    import datetime
    from collections.abc import Iterable

    from valohai_yaml.lint import LintResult
    from valohai_yaml.types import LintContext, SerializedDict


class Step(Item):
    """Represents an execution step definition."""

    # Fields that describe the step itself rather than how to run it,
    # that are never read by the backend from the API.
    METADATA_FIELDS = frozenset(
        {
            "cache_volumes",
            "category",
            "description",
            "icon",
            "name",
            "outputs",
            "resources",
            "source_path",
        },
    )

    def __init__(
        self,
        *,
        name: str,
        image: str,
        command: list[str] | str,
        parameters: Iterable[Parameter] = (),
        inputs: Iterable[Input] = (),
        outputs: Iterable[Any] = (),
        mounts: Iterable[Mount] = (),
        cache_volumes: Iterable[str] = (),
        environment_variables: Iterable[EnvironmentVariable] = (),
        environment_variable_groups: Iterable[str] = (),
        environment: str | None = None,
        autorestart: bool | None = None,  # tri-state; None means "not set in the config"
        ignore_purged_data: bool | None = None,
        runtime_config_preset: str | None = None,  # preset ID or slug
        description: str | None = None,
        upload_store: str | None = None,
        time_limit: datetime.timedelta | None = None,
        no_output_timeout: datetime.timedelta | None = None,
        icon: str | None = None,
        category: str | None = None,
        source_path: str | None = None,
        resources: WorkloadResources | None = None,
        stop_condition: str | None = None,
        tags: Iterable[str] | None = None,
    ) -> None:
        self.name = name
        self.image = image
        self.command = command
        self.source_path = source_path
        self.description = description
        self.environment = str(environment) if environment else None
        self.autorestart = autorestart
        self.ignore_purged_data = ignore_purged_data
        self.runtime_config_preset = str(runtime_config_preset) if runtime_config_preset else None
        self.icon = str(icon) if icon else None
        self.category = str(category) if category else None
        self.upload_store = str(upload_store) if upload_store else None

        self.outputs = list(outputs)  # TODO: Improve handling
        self.mounts = check_type_and_listify(mounts, Mount)
        self.cache_volumes = [str(cv) for cv in cache_volumes if cv]
        self.inputs = check_type_and_dictify(inputs, Input, "name")
        self.parameters = check_type_and_dictify(parameters, Parameter, "name")
        self.environment_variables = check_type_and_dictify(
            environment_variables,
            EnvironmentVariable,
            "name",
        )
        self.environment_variable_groups = [str(evg) for evg in environment_variable_groups if evg]

        self.time_limit = time_limit
        self.no_output_timeout = no_output_timeout
        self.resources = resources if resources else WorkloadResources.parse({})
        self.stop_condition = stop_condition
        self.tags = [str(tag) for tag in tags or ()]

    @classmethod
    def parse(cls, data: SerializedDict) -> Step:
        kwargs = parse_common_step_properties(data)
        kwargs["cache_volumes"] = kwargs.pop("cache-volumes", ())
        kwargs["ignore_purged_data"] = kwargs.pop("ignore-purged-data", None)
        kwargs["time_limit"] = parse_duration(kwargs.pop("time-limit", None))
        kwargs["no_output_timeout"] = parse_duration(
            kwargs.pop("no-output-timeout", None),
        )
        kwargs["source_path"] = kwargs.pop("source-path", None)
        kwargs["stop_condition"] = kwargs.pop("stop-condition", None)
        kwargs["upload_store"] = kwargs.pop("upload-store", None)
        kwargs["resources"] = WorkloadResources.parse(kwargs.pop("resources", {}))
        kwargs["environment_variable_groups"] = kwargs.pop("environment-variable-groups", ())
        inst = cls(**kwargs)
        inst._original_data = data
        return inst

    def serialize(self) -> OrderedDict:  # type: ignore[type-arg]
        val = OrderedDict(
            [
                ("name", self.name),
                ("image", self.image),
                ("command", self.command),
            ],
        )

        # Some keys need their value structure preserved
        keys_not_to_flatten = ["resources"]

        for key, source in [
            ("parameters", self.parameters),
            ("inputs", self.inputs),
            ("mounts", self.mounts),
            ("cache-volumes", self.cache_volumes),
            ("outputs", self.outputs),
            ("environment", self.environment),
            ("autorestart", self.autorestart),
            ("ignore-purged-data", self.ignore_purged_data),
            ("runtime-config-preset", self.runtime_config_preset),
            ("environment-variables", self.environment_variables),
            ("environment-variable-groups", self.environment_variable_groups),
            ("description", self.description),
            (
                "time-limit",
                int(self.time_limit.total_seconds()) if self.time_limit else None,
            ),
            (
                "no-output-timeout",
                int(self.no_output_timeout.total_seconds()) if self.no_output_timeout else None,
            ),
            ("icon", self.icon),
            ("category", self.category),
            ("source-path", self.source_path),
            ("resources", self.resources.get_data() or None),
            ("stop-condition", self.stop_condition),
            ("upload-store", self.upload_store),
            ("tags", self.tags),
        ]:
            serialize_into(
                val,
                key,
                source,
                flatten_dicts=(key not in keys_not_to_flatten),
                elide_empty_iterables=True,
            )
        return val

    def get_parameter_defaults(self, include_flags: bool = True) -> dict[str, Any]:
        """Get a dict mapping parameter names to their defaults (if set)."""
        return {
            name: parameter.default
            for (name, parameter) in self.parameters.items()
            if parameter.default is not None and (include_flags or parameter.type != "flag")
        }

    def build_command(
        self,
        parameter_values: dict[str, ValueType | None],
        command: list[str] | str | None = None,
    ) -> list[str]:
        """
        Build the command for this step using the given parameter values.

        Even if the original configuration only declared a single `command`,
        this function will return a list of shell commands.  It is the caller's
        responsibility to concatenate them, likely using the semicolon or
        double ampersands.

        It is also possible to override the `command`.

        :param parameter_values: Parameter values to augment any parameter defaults.
        :param command: Overriding command; leave falsy to not override.
        :return: list of commands
        """
        command = command or self.command

        # merge defaults with passed values
        # ignore flag default values as they are special
        # undefined flag will remain undefined regardless of default value
        values = dict(
            self.get_parameter_defaults(include_flags=False),
            **parameter_values,
        )
        special = {}
        if self.source_path is not None:
            special["source-path"] = self.source_path

        parameter_map = ParameterMap(parameters=self.parameters, values=values)
        return build_command(command, parameter_map, special_interpolations=special)

    def lint(self, lint_result: LintResult, context: LintContext) -> None:
        context = dict(context, step=self, object_type="step")

        lint_iterables(
            lint_result,
            context,
            (
                self.parameters,
                self.inputs,
                self.mounts,
                self.environment_variables,
                self.outputs,
            ),
        )
        lint_expression(lint_result, context, "stop-condition", self.stop_condition)

        if self.runtime_config_preset and not self.environment:
            lint_result.add_error(
                f'Step "{self.name}", missing "environment". '
                f"When specifying a runtime config preset, you must also specify an environment.",
            )

    @classmethod
    def default_merge(cls, a: Step, b: Step) -> Step:
        result = merge_simple(a, b)
        result.parameters = merge_dicts(
            a.parameters,
            b.parameters,
            merger=merge_simple,
            copier=copy.deepcopy,
        )
        result.inputs = merge_dicts(
            a.inputs,
            b.inputs,
            merger=merge_simple,
            copier=copy.deepcopy,
        )
        result.outputs = a.outputs[:] + b.outputs[:]  # TODO: Improve handling
        result.environment_variables = merge_dicts(
            a.environment_variables,
            b.environment_variables,
            merger=merge_simple,
            copier=copy.deepcopy,
        )
        result.environment_variable_groups = a.environment_variable_groups + b.environment_variable_groups
        result.cache_volumes = a.cache_volumes + b.cache_volumes
        result.tags = list(dict.fromkeys(a.tags + b.tags))
        return result


def parse_common_step_properties(data: SerializedDict) -> dict[str, Any]:
    """Parse common properties in step and override objects."""
    kwargs = data.copy()
    kwargs["parameters"] = consume_array_of(kwargs, "parameters", Parameter)
    kwargs["inputs"] = consume_array_of(kwargs, "inputs", Input)
    kwargs["mounts"] = consume_array_of(kwargs, "mounts", Mount)
    kwargs["environment_variables"] = consume_array_of(
        kwargs,
        "environment-variables",
        EnvironmentVariable,
    )
    if "runtime-config-preset" in kwargs:
        kwargs["runtime_config_preset"] = kwargs.pop("runtime-config-preset")
    return kwargs
