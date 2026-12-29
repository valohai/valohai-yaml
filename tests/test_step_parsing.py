import pytest

from valohai_yaml.objs import Config, Step
from valohai_yaml.objs.input import DownloadIntent, Input, KeepDirectories


def test_parse_inputs(example2_config):
    config = example2_config
    step = config.steps["run training"]
    assert step.ignore_purged_data is None
    assert "ignore-purged-data" not in step.serialize()
    assert len(step.inputs) == 5
    assert len([inp.description for inp in step.inputs.values() if inp.description]) == 4


def test_parse_input_defaults(example3_config):
    config = example3_config
    step = config.steps["batch inference"]
    assert len(step.inputs) == 2
    assert step.inputs["model"].default == "s3://foo/model.pb"
    assert isinstance(step.inputs["images"].default, list) and len(step.inputs["images"].default) == 2


def test_parse(example1_config):
    config = example1_config
    # test that we can access a step by name
    step = config.steps["run training"]

    # test that we parsed all params
    parameters = step.parameters
    assert len(parameters) == 9
    # test that we can access them by name
    assert parameters["seed"].default == 1
    assert parameters["decoder-spec"].default == "gauss"
    # test that their order is preserved
    assert list(parameters) == [
        "num-epochs",
        "seed",
        "labeled-samples",
        "unlabeled-samples",
        "encoder-layers",
        "denoising-cost-x",
        "decoder-spec",
        "sql-query",
        "output-alias",
    ]

    # test that `get_step_by` works
    assert step == config.get_step_by(index=0)
    assert step == config.get_step_by(name="run training")
    assert step == config.get_step_by(image="busybox")
    assert step == config.get_step_by(**{"upload-store": "my-store"})
    assert not config.get_step_by(image="bdfaweq")
    assert not config.get_step_by()


def test_boolean_param_parse(boolean_param_config):
    step = boolean_param_config.steps["test"]
    assert step.parameters["case-insensitive"].optional
    assert step.parameters["case-insensitive"].choices == [True, False]
    assert step.parameters["defaults-to-true"].optional
    assert step.parameters["defaults-to-true"].choices == [True, False]
    assert step.build_command({"case-insensitive": True}) == ["foo --case-insensitive"]
    assert step.build_command({"case-insensitive": False}) == ["foo"]
    assert step.build_command({"defaults-to-true": True}) == ["foo --defaults-to-true"]
    assert step.build_command({"defaults-to-true": False}) == ["foo"]
    assert step.build_command({}) == ["foo"]


def test_boolean_pass_as_param_parse(boolean_param_pass_as_config):
    step = boolean_param_pass_as_config.steps["test"]
    # "naughty" has `pass-false-as` so it's always emitted unless explicitly true
    assert step.build_command({"case-insensitive": True}) == [
        "foo --ignore-case",
    ]
    assert step.build_command({"case-insensitive": False}) == [
        "foo --case-sensitive",
    ]
    assert step.build_command({"nice": True, "naughty": True}) == [
        "foo --behave-nice",
    ]
    assert step.build_command({"nice": False, "naughty": True}) == [
        "foo",
    ]
    # None values should be omitted, use boolean values to bring parameters in use.
    assert step.build_command({}) == ["foo"]


def test_optional_default_param_parse(optional_default_param_config):
    step = optional_default_param_config.steps["test"]
    assert step.parameters["varA"].optional
    assert step.parameters["varA"].default == 123
    assert step.parameters["varB"].optional
    assert not step.parameters["varB"].default
    assert not step.parameters["varC"].optional
    assert step.parameters["varC"].default == 456
    assert not step.parameters["varD"].optional
    assert not step.parameters["varD"].default

    assert step.build_command({"varA": 666}) == ["foo --varA=666 --varC=456"]
    assert step.build_command({"varB": 666}) == ["foo --varA=123 --varB=666 --varC=456"]
    assert step.build_command({}) == ["foo --varA=123 --varC=456"]


def test_mount_parse(mount_config):
    step = mount_config.steps["test"]
    assert {m.source for m in step.mounts} == {
        "/foo",
        "/baz",
        "hal.local:/dave",
    }
    nfs_mount = next((m for m in step.mounts if m.type == "nfs"), None)
    assert nfs_mount.options == {"hot": True, "superhot": False}


def test_cache_volumes_parse(step_with_cache_volumes):
    one_volume_step = step_with_cache_volumes.steps["attach-one"]
    assert one_volume_step.cache_volumes == ["pvc-1"]
    two_volumes_step = step_with_cache_volumes.steps["attach-two"]
    assert two_volumes_step.cache_volumes == ["pvc-1", "pvc-2"]


def test_parse_environment_variables(example3_config):
    config = example3_config
    step = config.steps["batch inference"]
    assert {ev.name: ev.default for ev in step.environment_variables.values()} == {
        "foo": "bar",
        "baz": "850",
    }
    assert step.environment_variables["foo"].optional
    assert not step.environment_variables["baz"].optional


def test_parse_environment(example3_config):
    config = example3_config
    step = config.steps["batch inference"]
    assert step.environment == "g2.superduperlarge"


def test_parse_step_description(example1_config):
    config = example1_config
    step = config.steps["run training"]
    assert "Also, if hangs" in step.description
    assert step.description.count("\n") == 3  # it keeps newlines


def test_input_extras(input_extras_config):
    config = input_extras_config
    step = config.steps["example"]
    assert step.ignore_purged_data is True
    assert step.inputs["model"].keep_directories == KeepDirectories.NONE
    assert step.inputs["model"].filename == "model.pb"
    assert step.inputs["model"].download == DownloadIntent.ALWAYS
    assert step.inputs["foos"].keep_directories == KeepDirectories.FULL
    assert step.inputs["bars"].keep_directories == KeepDirectories.SUFFIX
    assert step.inputs["larges"].download == DownloadIntent.ON_DEMAND


@pytest.mark.parametrize(
    "value, expected",
    [(kd, kd) for kd in KeepDirectories]
    + [
        ("full", KeepDirectories.FULL),  # type: ignore[list-item]
        (False, KeepDirectories.NONE),  # type: ignore[list-item]
        (True, KeepDirectories.FULL),  # type: ignore[list-item]
        ("suffix", KeepDirectories.SUFFIX),  # type: ignore[list-item]
    ],
)
def test_input_keep_directories(value, expected):
    assert Input(name="foo", keep_directories=value).keep_directories == expected


def test_timeouts(timeouts_config):
    assert timeouts_config.steps["short-time-limit"].time_limit.total_seconds() == 300
    assert timeouts_config.steps["short-time-limit"].no_output_timeout is None
    assert timeouts_config.steps["big-no-output-timeout"].time_limit is None
    assert timeouts_config.steps["big-no-output-timeout"].no_output_timeout.total_seconds() == 86400
    assert timeouts_config.steps["human-readable-time-limit"].time_limit.total_seconds() == 5405
    assert timeouts_config.steps["human-readable-time-limit"].no_output_timeout.total_seconds() == 86400 * 2  # 48h


def test_bling(example1_config: Config) -> None:
    assert example1_config.steps["run training"].category == "Training"
    assert example1_config.steps["run training"].icon == "https://valohai.com/assets/img/valohai-logo.svg"


def test_widget(example1_config: Config) -> None:
    parameters = example1_config.steps["run training"].parameters
    assert parameters["sql-query"].widget and parameters["sql-query"].widget.type == "sql"
    widget = parameters["output-alias"].widget
    assert widget and widget.type == "datumalias"
    assert widget and widget.settings and widget.settings["width"] == 123
    assert parameters["decoder-spec"].widget is None


@pytest.mark.parametrize(
    "value, expected",
    [
        *[(dp, dp) for dp in DownloadIntent],
        ("always", DownloadIntent.ALWAYS),
        ("on-demand", DownloadIntent.ON_DEMAND),
        (None, DownloadIntent.ALWAYS),
    ],
)
def test_download_policy(value, expected):
    assert Input(name="foo", download=value).download == expected


def test_environment_variable_group(environment_variable_group_example_config: Config) -> None:
    step = environment_variable_group_example_config.steps["Print the environment"]
    assert step.environment_variable_groups == ["aaa"]
    step2 = Step(
        name="yes",
        image="hello",
        command="",
        environment_variable_groups=["356845b3-f298-4386-b6ae-1f45ab72f637"],
    )
    assert step.merge_with(step2).environment_variable_groups == [
        "aaa",
        "356845b3-f298-4386-b6ae-1f45ab72f637",
    ]


def test_tags(tags_config: Config) -> None:
    step = tags_config.steps["train"]
    assert step.tags == ["training", "team-vision"]
    assert tags_config.steps["evaluate"].tags == []
    step2 = Step(name="yes", image="hello", command="", tags=["team-vision", "nightly"])
    assert step.merge_with(step2).tags == ["training", "team-vision", "nightly"]
