import importlib.machinery
import importlib.util
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def launcher(monkeypatch):
    path = Path(__file__).resolve().parents[1] / "deploy/local/mrml-local"
    loader = importlib.machinery.SourceFileLoader("local_launcher", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    monkeypatch.setattr(module, "LAUNCHER", path)
    monkeypatch.setattr(
        module, "sys", SimpleNamespace(flags=SimpleNamespace(isolated=1))
    )
    for key in tuple(os.environ):
        if key.startswith(("PG", "MRML_", "IG_", "PYTHON", "LD_")):
            monkeypatch.delenv(key)
    return module


@pytest.mark.parametrize(
    "args", [[], ["status", "--epic=OTHER"], ["issuer-check", "id"], ["ingest"]]
)
def test_launcher_rejects_unexpected_arguments(launcher, args):
    with pytest.raises(launcher.Refused, match="expected"):
        launcher.launch(args)


@pytest.mark.parametrize(
    "override",
    [
        "PYTHONPATH",
        "LD_PRELOAD",
        "PGSERVICE",
        "PGPASSWORD",
        "MRML_DATABASE_URL",
        "IG_API_KEY",
        "SUDO_ASKPASS",
        "BASH_ENV",
    ],
)
def test_launcher_rejects_environment_overrides(launcher, monkeypatch, override):
    monkeypatch.setenv(override, "synthetic")
    with pytest.raises(launcher.Refused, match="overrides"):
        launcher.launch(["issuer-check"])


@pytest.mark.parametrize(
    ("problem", "error"),
    [
        ("writable_parent", "unsafe deployment directory"),
        ("nonroot_parent", "unsafe deployment directory"),
        ("symlink_parent", "unsafe deployment directory"),
        ("writable_file", "unsafe deployment file"),
        ("symlink_file", "unsafe deployment file"),
        ("setuid_file", "unsafe deployment file"),
    ],
)
def test_protected_file_rejects_unsafe_modes_and_owners(
    launcher, monkeypatch, problem, error
):
    path = Path("/etc/mrml/runtime/pgpass")

    def metadata(candidate):
        owner = 0
        if candidate == path:
            mode = {
                "writable_file": stat.S_IFREG | 0o420,
                "symlink_file": stat.S_IFLNK | 0o777,
                "setuid_file": stat.S_IFREG | stat.S_ISUID | 0o755,
            }.get(problem, stat.S_IFREG | 0o400)
        elif candidate == path.parent:
            mode = {
                "writable_parent": stat.S_IFDIR | 0o770,
                "symlink_parent": stat.S_IFLNK | 0o777,
            }.get(problem, stat.S_IFDIR | 0o710)
            owner = 1000 if problem == "nonroot_parent" else 0
        else:
            mode = stat.S_IFDIR | 0o755
        return SimpleNamespace(st_mode=mode, st_uid=owner, st_nlink=1)

    monkeypatch.setattr(Path, "lstat", metadata)
    with pytest.raises(launcher.Refused, match=error):
        launcher.protected_file(path)


@pytest.mark.parametrize("mode", [0o600, 0o440, 0o444, None, 0o400])
def test_runner_refuses_missing_unsafe_or_empty_passfile(launcher, monkeypatch, mode):
    def protected_file(path, **_):
        if path == launcher.PASSFILE:
            if mode is None:
                raise FileNotFoundError
            return SimpleNamespace(st_mode=mode, st_size=int(mode != 0o400))
        return None

    monkeypatch.setattr(launcher, "protected_file", protected_file)
    monkeypatch.setattr(launcher, "require_uid", lambda _: 1000)
    with pytest.raises((launcher.Refused, FileNotFoundError)):
        launcher.launch(["status"])


def test_runner_executes_fixed_command_with_clean_environment(launcher, monkeypatch):
    invocation = []
    monkeypatch.setenv("HOME", "/developer")
    monkeypatch.setenv("PATH", "/developer/bin")
    monkeypatch.setenv("EXTRA_SECRET", "synthetic")
    monkeypatch.setattr(launcher, "require_uid", lambda _: 1000)
    monkeypatch.setattr(
        launcher,
        "protected_file",
        lambda *_, **__: SimpleNamespace(st_mode=0o400, st_size=1),
    )
    monkeypatch.setattr(launcher.os, "chdir", lambda _: None)
    monkeypatch.setattr(launcher.os, "umask", lambda _: None)
    monkeypatch.setattr(launcher.os, "closerange", lambda *_: None)
    monkeypatch.setattr(launcher.os, "execve", lambda *args: invocation.append(args))
    launcher.launch(["status"])
    executable, args, env = invocation[0]
    assert executable == launcher.PYTHON
    assert args[1:] == [
        "-I",
        "-m",
        "mrml.data.ig_ingest",
        "status",
        "--epic",
        "CS.D.EURUSD.CEEM.IP",
        "--variant",
        "demo",
    ]
    assert env == {
        "HOME": "/nonexistent",
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "MRML_DATABASE_URL": "postgresql+psycopg://mrml_runtime@127.0.0.1:5432/mrml",
        "PGPASSFILE": "/etc/mrml/runtime/pgpass",
    }


def test_issuer_rejects_redirected_descriptor(launcher, monkeypatch):
    monkeypatch.setattr(launcher, "protected_file", lambda _: None)
    monkeypatch.setattr(launcher, "require_uid", lambda _: 1000)
    monkeypatch.setattr(launcher.os, "isatty", lambda fd: fd != 0)
    with pytest.raises(launcher.Refused, match="interactive terminal"):
        launcher.launch(["issuer-check"])


def test_issuer_cannot_run_under_runner_identity(launcher, monkeypatch):
    monkeypatch.setattr(launcher, "protected_file", lambda _: None)
    monkeypatch.setattr(launcher.pwd, "getpwnam", lambda _: SimpleNamespace(pw_uid=102))
    monkeypatch.setattr(launcher.os, "getuid", lambda: 101)
    monkeypatch.setattr(launcher.os, "geteuid", lambda: 101)
    with pytest.raises(launcher.Refused, match="execution identity"):
        launcher.launch(["issuer-check"])


def test_issue_refuses_without_terminal_even_if_identity_matches(launcher, monkeypatch):
    monkeypatch.setattr(launcher, "protected_file", lambda _: None)
    monkeypatch.setattr(launcher, "require_uid", lambda _: 1000)
    monkeypatch.setattr(launcher.os, "isatty", lambda _: False)
    with pytest.raises(launcher.Refused, match="interactive terminal"):
        launcher.launch(["issue"])


def test_issuer_requires_configured_sudo_principal_and_command(
    launcher, monkeypatch, tmp_path
):
    config = tmp_path / "config.json"
    config.write_text('{"operator":"synthetic-operator","account":"synthetic-account"}')
    monkeypatch.setattr(launcher, "ISSUER_CONFIG", config)
    monkeypatch.setattr(
        launcher,
        "protected_file",
        lambda *args, **kwargs: SimpleNamespace(st_mode=0o440, st_gid=103, st_size=60),
    )
    users = {
        "mrml-issuer": SimpleNamespace(pw_uid=103, pw_gid=103),
        "mrml-runner": SimpleNamespace(pw_uid=102),
        "synthetic-operator": SimpleNamespace(pw_uid=104),
    }
    monkeypatch.setattr(launcher.pwd, "getpwnam", users.__getitem__)
    monkeypatch.setenv("SUDO_USER", "synthetic-operator")
    monkeypatch.setenv("SUDO_UID", "104")
    monkeypatch.setenv("SUDO_COMMAND", f"{launcher.LAUNCHER} issuer-check")
    with pytest.raises(launcher.Refused, match="configured operator launch"):
        launcher.issuer_environment(103)
    monkeypatch.setenv("SUDO_COMMAND", f"{launcher.LAUNCHER} issue")
    with pytest.raises(launcher.Refused, match="issuer passfile"):
        launcher.issuer_environment(103)
