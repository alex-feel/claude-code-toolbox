"""Unit tests for the installer's target mode (CLAUDE_CODE_TOOLBOX_INSTALL_DIR).

Target mode installs the exact release CLAUDE_CODE_TOOLBOX_VERSION names
into one directory, after the same machine preparation the regular install
does, and never installs into ~/.local/bin. These tests replace every
network, process and machine-wide call; tests/e2e/test_installer_target_mode.py
runs the installer for real.
"""

import errno
import sys
from pathlib import Path
from unittest.mock import MagicMock
from unittest.mock import call
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))

import install_claude

RELEASE = '2.1.900'
PLATFORM_INFO = ('win32-x64', 'claude.exe') if sys.platform == 'win32' else ('linux-x64', 'claude')
BINARY_NAME = PLATFORM_INFO[1]


class TestTargetModeRefusal:
    """Only an exact release version and a method other than npm can be installed into a directory."""

    @pytest.mark.parametrize('method', ['auto', 'native', 'AUTO'])
    def test_exact_release_is_accepted(self, method: str) -> None:
        assert install_claude._target_mode_refusal(RELEASE, method.lower()) is None

    @pytest.mark.parametrize(
        'version', ['latest', 'stable', '', '2.1', 'v2.1.900', '2.1.900-beta.1', '2.1.900 '],
    )
    def test_anything_but_an_exact_release_is_refused(self, version: str) -> None:
        refusal = install_claude._target_mode_refusal(version, 'auto')

        assert refusal is not None
        assert 'CLAUDE_CODE_TOOLBOX_VERSION' in refusal
        assert 'CLAUDE_CODE_TOOLBOX_INSTALL_DIR' in refusal

    def test_npm_is_refused(self) -> None:
        refusal = install_claude._target_mode_refusal(RELEASE, 'npm')

        assert refusal is not None
        assert 'CLAUDE_CODE_TOOLBOX_INSTALL_METHOD' in refusal
        assert 'CLAUDE_CODE_TOOLBOX_INSTALL_DIR' in refusal


def _write_release(_version: str, target: Path) -> bool:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'release')
    return True


class TestInstallClaudeIntoDirectory:
    """The directory's binary ends up reporting the release; the .old sweep runs every time."""

    @pytest.fixture(autouse=True)
    def platform_info(self) -> object:
        with patch.object(install_claude, '_get_gcs_platform_path', return_value=PLATFORM_INFO) as mocked:
            yield mocked

    @pytest.fixture
    def sweep(self) -> object:
        with patch.object(install_claude, '_cleanup_old_claude_files') as mocked:
            yield mocked

    def test_present_release_is_kept(self, tmp_path: Path, sweep: MagicMock) -> None:
        (tmp_path / BINARY_NAME).write_bytes(b'release')
        with (
            patch.object(install_claude, '_probe_claude_version', return_value=(RELEASE, False)) as probe,
            patch.object(install_claude, '_download_claude_direct_from_gcs') as download,
        ):
            assert install_claude.install_claude_into_directory(RELEASE, tmp_path) is True

        download.assert_not_called()
        probe.assert_called_once_with(str(tmp_path / BINARY_NAME))
        sweep.assert_called_once_with(tmp_path)

    def test_missing_binary_is_downloaded_without_probing_first(self, tmp_path: Path, sweep: MagicMock) -> None:
        with (
            patch.object(install_claude, '_probe_claude_version', return_value=(RELEASE, False)) as probe,
            patch.object(install_claude, '_download_claude_direct_from_gcs', side_effect=_write_release) as download,
        ):
            assert install_claude.install_claude_into_directory(RELEASE, tmp_path) is True

        download.assert_called_once_with(RELEASE, tmp_path / BINARY_NAME)
        # Only the downloaded binary is probed: a probe of a missing file logs an error
        probe.assert_called_once_with(str(tmp_path / BINARY_NAME))
        sweep.assert_called_once_with(tmp_path)

    @pytest.mark.skipif(sys.platform == 'win32', reason='Windows has no executable bit')
    def test_downloaded_binary_is_made_executable(self, tmp_path: Path) -> None:
        with (
            patch.object(install_claude, '_probe_claude_version', return_value=(RELEASE, False)),
            patch.object(install_claude, '_download_claude_direct_from_gcs', side_effect=_write_release),
        ):
            assert install_claude.install_claude_into_directory(RELEASE, tmp_path) is True

        assert (tmp_path / BINARY_NAME).stat().st_mode & 0o777 == 0o755

    def test_other_release_is_replaced(self, tmp_path: Path, sweep: MagicMock) -> None:
        (tmp_path / BINARY_NAME).write_bytes(b'older release')
        with (
            patch.object(install_claude, '_probe_claude_version', side_effect=[('2.1.899', False), (RELEASE, False)]),
            patch.object(install_claude, '_download_claude_direct_from_gcs', side_effect=_write_release) as download,
        ):
            assert install_claude.install_claude_into_directory(RELEASE, tmp_path) is True

        download.assert_called_once_with(RELEASE, tmp_path / BINARY_NAME)
        sweep.assert_called_once_with(tmp_path)

    def test_failed_download_fails_and_still_sweeps(self, tmp_path: Path, sweep: MagicMock) -> None:
        with (
            patch.object(install_claude, '_probe_claude_version') as probe,
            patch.object(install_claude, '_download_claude_direct_from_gcs', return_value=False),
        ):
            assert install_claude.install_claude_into_directory(RELEASE, tmp_path) is False

        probe.assert_not_called()
        sweep.assert_called_once_with(tmp_path)

    @pytest.mark.parametrize(
        'probe_result', [('2.1.899', False), (None, False), (None, True)], ids=['other-version', 'no-version', 'corrupt'],
    )
    def test_binary_that_does_not_report_the_release_fails(
        self, tmp_path: Path, probe_result: tuple[str | None, bool],
    ) -> None:
        with (
            patch.object(install_claude, '_probe_claude_version', return_value=probe_result),
            patch.object(install_claude, '_download_claude_direct_from_gcs', side_effect=_write_release),
        ):
            assert install_claude.install_claude_into_directory(RELEASE, tmp_path) is False

    def test_unsupported_architecture_installs_nothing(self, tmp_path: Path, platform_info: MagicMock) -> None:
        platform_info.return_value = None
        with patch.object(install_claude, '_download_claude_direct_from_gcs') as download:
            assert install_claude.install_claude_into_directory(RELEASE, tmp_path) is False

        download.assert_not_called()


class TestRenameRunningFileAside:
    """A running binary moves to the first .old name nothing holds."""

    def test_moves_to_old(self, tmp_path: Path) -> None:
        target = tmp_path / 'claude.exe'
        target.write_bytes(b'running release')

        moved = install_claude._rename_running_file_aside(target)

        assert moved == tmp_path / 'claude.exe.old'
        assert moved.read_bytes() == b'running release'
        assert not target.exists()

    def test_held_old_names_are_skipped(self, tmp_path: Path) -> None:
        target = tmp_path / 'claude.exe'
        target.write_bytes(b'running release')
        held = [tmp_path / 'claude.exe.old', tmp_path / 'claude.exe.old.1']
        for path in held:
            path.write_bytes(b'still running')
        real_unlink = Path.unlink

        def unlink(self: Path, missing_ok: bool = False) -> None:
            if self in held:
                raise PermissionError(13, 'Access is denied', str(self))
            real_unlink(self, missing_ok=missing_ok)

        with patch('sys.platform', 'win32'), patch.object(Path, 'unlink', unlink):
            moved = install_claude._rename_running_file_aside(target)

        assert moved == tmp_path / 'claude.exe.old.2'
        assert moved.read_bytes() == b'running release'
        assert [path.read_bytes() for path in held] == [b'still running', b'still running']

    def test_failed_rename_raises(self, tmp_path: Path) -> None:
        target = tmp_path / 'claude.exe'
        target.write_bytes(b'running release')

        with (
            patch.object(Path, 'rename', side_effect=PermissionError('Access is denied')),
            pytest.raises(PermissionError, match='Access is denied'),
        ):
            install_claude._rename_running_file_aside(target)


class _AccessDeniedError(PermissionError):
    """PermissionError carrying winerror 5 (ERROR_ACCESS_DENIED).

    Windows raises it when a replace targets an executable a session runs
    from, its message worded in the display language. A class attribute
    stands in for the Windows-only instance attribute so the test runs on
    every platform.
    """

    winerror = 5


class TestRunningReleaseIsRenamedAside:
    """A release a session runs from moves aside whatever language Windows words the refusal in."""

    def test_translated_refusal_renames_the_running_release_aside(self, tmp_path: Path) -> None:
        target = tmp_path / 'claude.exe'
        target.write_bytes(b'running release')
        real_replace = Path.replace

        def urlretrieve(_url: str, filename: str) -> None:
            Path(filename).write_bytes(b'new release' * 200)

        def replace(self: Path, destination: Path) -> Path:
            if destination == target and target.exists():
                raise _AccessDeniedError(errno.EACCES, 'Отказано в доступе', str(self))
            return real_replace(self, destination)

        with (
            patch('sys.platform', 'win32'),
            patch.object(install_claude, '_get_gcs_platform_path', return_value=('win32-x64', 'claude.exe')),
            patch.object(install_claude, 'urlretrieve', urlretrieve),
            patch.object(install_claude, '_verify_gcs_download_integrity', return_value=True),
            patch.object(install_claude, '_probe_claude_version', side_effect=[('2.1.899', False), (RELEASE, False)]),
            patch.object(install_claude, '_cleanup_old_claude_files') as sweep,
            patch.object(Path, 'replace', replace),
        ):
            assert install_claude.install_claude_into_directory(RELEASE, tmp_path) is True

        assert target.read_bytes() == b'new release' * 200
        assert (tmp_path / 'claude.exe.old').read_bytes() == b'running release'
        sweep.assert_called_once_with(tmp_path)


class TestDownloadUsesTheReleasesBaseUrl:
    """The release download and its manifest come from CLAUDE_RELEASES_BASE_URL."""

    def test_binary_url(self, tmp_path: Path) -> None:
        urls: list[str] = []

        def urlretrieve(url: str, filename: str) -> None:
            urls.append(url)
            Path(filename).write_bytes(b'x' * 2000)

        with (
            patch.object(install_claude, 'CLAUDE_RELEASES_BASE_URL', 'http://127.0.0.1:9/releases'),
            patch.object(install_claude, '_get_gcs_platform_path', return_value=PLATFORM_INFO),
            patch.object(install_claude, 'urlretrieve', urlretrieve),
            patch.object(install_claude, '_verify_gcs_download_integrity', return_value=True) as verify,
        ):
            assert install_claude._download_claude_direct_from_gcs(RELEASE, tmp_path / BINARY_NAME) is True

        assert urls == [f'http://127.0.0.1:9/releases/{RELEASE}/{PLATFORM_INFO[0]}/{BINARY_NAME}']
        assert verify.call_args.args[2] == 'http://127.0.0.1:9/releases'


@pytest.fixture
def machine_steps() -> object:
    """Replace every step main() can run with mocks attached to one parent, so their order is visible."""
    parent = MagicMock()
    names = [
        'ensure_git_bash_windows', 'set_windows_env_var', 'configure_powershell_policy', 'update_path',
        'ensure_local_bin_in_path_windows', '_ensure_local_bin_in_path_unix', 'ensure_nodejs', 'ensure_claude',
        'install_claude_into_directory',
    ]
    patchers = [patch.object(install_claude, name, getattr(parent, name)) for name in names]
    for patcher in patchers:
        patcher.start()
    parent.ensure_git_bash_windows.return_value = r'C:\Git\bin\bash.exe'
    parent.install_claude_into_directory.return_value = True
    yield parent
    for patcher in patchers:
        patcher.stop()


def _run_main(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> int:
    for name in ('CLAUDE_CODE_TOOLBOX_INSTALL_DIR', 'CLAUDE_CODE_TOOLBOX_VERSION', 'CLAUDE_CODE_TOOLBOX_INSTALL_METHOD'):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, 'argv', ['install_claude.py'])
    try:
        install_claude.main()
    except SystemExit as exit_request:
        return int(exit_request.code or 0)
    return 0


class TestMainTargetMode:
    """main() takes the target-mode branch whenever CLAUDE_CODE_TOOLBOX_INSTALL_DIR is set."""

    def test_windows_prepares_the_machine_then_installs_into_the_directory(
        self, tmp_path: Path, machine_steps: MagicMock, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        with patch('platform.system', return_value='Windows'), patch('install_claude.shutil.which', return_value='bash'):
            code = _run_main(
                monkeypatch, {'CLAUDE_CODE_TOOLBOX_INSTALL_DIR': str(tmp_path), 'CLAUDE_CODE_TOOLBOX_VERSION': RELEASE},
            )

        assert code == 0
        assert machine_steps.mock_calls == [
            call.ensure_git_bash_windows(),
            call.configure_powershell_policy(),
            call.ensure_local_bin_in_path_windows(),
            call.install_claude_into_directory(RELEASE, tmp_path),
        ]

    def test_git_bash_off_path_is_recorded_in_the_toolbox_variable(
        self, tmp_path: Path, machine_steps: MagicMock, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        with patch('platform.system', return_value='Windows'), patch('install_claude.shutil.which', return_value=None):
            code = _run_main(
                monkeypatch, {'CLAUDE_CODE_TOOLBOX_INSTALL_DIR': str(tmp_path), 'CLAUDE_CODE_TOOLBOX_VERSION': RELEASE},
            )

        assert code == 0
        machine_steps.set_windows_env_var.assert_called_once_with('CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH', r'C:\Git\bin\bash.exe')

    def test_linux_puts_local_bin_on_path_then_installs(
        self, tmp_path: Path, machine_steps: MagicMock, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        with patch('platform.system', return_value='Linux'), patch('os.geteuid', return_value=1000, create=True):
            code = _run_main(
                monkeypatch, {'CLAUDE_CODE_TOOLBOX_INSTALL_DIR': str(tmp_path), 'CLAUDE_CODE_TOOLBOX_VERSION': RELEASE},
            )

        assert code == 0
        assert machine_steps.mock_calls == [
            call._ensure_local_bin_in_path_unix(),
            call.install_claude_into_directory(RELEASE, tmp_path),
        ]

    def test_root_is_refused_before_target_mode(
        self, tmp_path: Path, machine_steps: MagicMock, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.delenv('CLAUDE_CODE_TOOLBOX_ALLOW_ROOT', raising=False)
        with (
            patch('platform.system', return_value='Linux'),
            patch('os.geteuid', return_value=0, create=True),
            patch.object(install_claude, '_run_target_mode') as target_mode,
        ):
            code = _run_main(
                monkeypatch, {'CLAUDE_CODE_TOOLBOX_INSTALL_DIR': str(tmp_path), 'CLAUDE_CODE_TOOLBOX_VERSION': RELEASE},
            )

        assert code == 1
        target_mode.assert_not_called()
        assert machine_steps.mock_calls == []
        assert 'This script should NOT be run as root or with sudo' in capsys.readouterr().err

    def test_allowed_root_reaches_target_mode(
        self, tmp_path: Path, machine_steps: MagicMock, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        with patch('platform.system', return_value='Linux'), patch('os.geteuid', return_value=0, create=True):
            code = _run_main(monkeypatch, {
                'CLAUDE_CODE_TOOLBOX_INSTALL_DIR': str(tmp_path), 'CLAUDE_CODE_TOOLBOX_VERSION': RELEASE,
                'CLAUDE_CODE_TOOLBOX_ALLOW_ROOT': '1',
            })

        assert code == 0
        assert machine_steps.mock_calls == [
            call._ensure_local_bin_in_path_unix(),
            call.install_claude_into_directory(RELEASE, tmp_path),
        ]

    def test_refusal_exits_before_any_step(
        self, tmp_path: Path, machine_steps: MagicMock, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        with patch('platform.system', return_value='Windows'):
            code = _run_main(
                monkeypatch, {'CLAUDE_CODE_TOOLBOX_INSTALL_DIR': str(tmp_path), 'CLAUDE_CODE_TOOLBOX_VERSION': 'latest'},
            )

        assert code == 1
        assert machine_steps.mock_calls == []
        assert 'CLAUDE_CODE_TOOLBOX_VERSION' in capsys.readouterr().err

    def test_failed_install_exits_1(
        self, tmp_path: Path, machine_steps: MagicMock, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        machine_steps.install_claude_into_directory.return_value = False
        with patch('platform.system', return_value='Windows'), patch('install_claude.shutil.which', return_value='bash'):
            code = _run_main(
                monkeypatch, {'CLAUDE_CODE_TOOLBOX_INSTALL_DIR': str(tmp_path), 'CLAUDE_CODE_TOOLBOX_VERSION': RELEASE},
            )

        assert code == 1

    def test_empty_directory_variable_runs_the_regular_install(
        self, machine_steps: MagicMock, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        machine_steps.ensure_claude.return_value = True
        with (
            patch('platform.system', return_value='Linux'),
            patch('os.geteuid', return_value=1000, create=True),
            patch.object(install_claude, 'is_admin', return_value=False),
        ):
            code = _run_main(monkeypatch, {'CLAUDE_CODE_TOOLBOX_INSTALL_DIR': ''})

        assert code == 0
        machine_steps.ensure_claude.assert_called_once_with()
        machine_steps.install_claude_into_directory.assert_not_called()
