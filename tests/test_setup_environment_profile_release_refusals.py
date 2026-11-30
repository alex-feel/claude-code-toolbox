"""Unit tests for the refusals of the claude-code-binary key and the fixtures that keep the release channel away.

A run refuses, before any prompt, write or request, a claude-code-binary
value other than machine or profile and every profile-mode configuration it
cannot honor: a base run, a claude-code-version of another shape than
latest or X.Y.Z, a release older than 2.1.118, and an update control that
user-settings.env switches off. The checks read the resolved configuration
before user-settings is validated, so they accept whatever shape it holds.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment
from tests.conftest import UNIT_TEST_LATEST_RELEASE

BASE = 'claude-code-binary: profile needs an isolated profile'


def _config(**extra: Any) -> dict[str, Any]:
    return {'name': 'Own', 'claude-code-binary': 'profile', **extra}


class TestClaudeCodeBinaryErrors:
    """Only machine, profile and no value are accepted."""

    @pytest.mark.parametrize('value', ['machine', 'profile', None])
    def test_accepted(self, value: str | None) -> None:
        assert setup_environment.claude_code_binary_errors({'claude-code-binary': value}) == []

    def test_absent(self) -> None:
        assert setup_environment.claude_code_binary_errors({'name': 'Plain'}) == []

    @pytest.mark.parametrize('value', ['Profile', 'MACHINE', 'own', '', True, 1, ['profile']])
    def test_refused(self, value: object) -> None:
        assert setup_environment.claude_code_binary_errors({'claude-code-binary': value}) == [
            f'claude-code-binary must be machine or profile, got {value!r}',
        ]


class TestRunsProfileRelease:
    """A run is in profile mode only for the exact value profile."""

    @pytest.mark.parametrize(('value', 'expected'), [('profile', True), ('machine', False), (None, False)])
    def test_mode(self, value: str | None, expected: bool) -> None:
        assert setup_environment.runs_profile_release({'claude-code-binary': value}) is expected


class TestProfileReleaseRefusals:
    """A profile-mode configuration the run cannot honor is refused with every reason at once."""

    def test_machine_mode_is_never_refused(self) -> None:
        config = {'claude-code-binary': 'machine', 'claude-code-version': '1.0.0',
                  'user-settings': {'env': {'DISABLE_UPDATES': '0'}}}

        assert setup_environment.profile_release_refusals(config, isolated=False) == []

    def test_isolated_profile_mode_passes(self) -> None:
        assert setup_environment.profile_release_refusals(_config(), isolated=True) == []

    def test_base_run(self) -> None:
        refusals = setup_environment.profile_release_refusals(_config(), isolated=False)

        assert len(refusals) == 1
        assert refusals[0].startswith(BASE)
        assert '--command-names' in refusals[0]
        assert 'claude-code-binary: machine' in refusals[0]

    @pytest.mark.parametrize('version', ['latest', 'Latest', ' latest ', '', None, '2.1.118', '2.1.332', '3.0.0', '2.2.0'])
    def test_accepted_versions(self, version: str | None) -> None:
        assert setup_environment.profile_release_refusals(_config(**{'claude-code-version': version}), isolated=True) == []

    @pytest.mark.parametrize('version', ['2.1.117', '2.1.99', '2.0.200', '1.9.999', '0.0.0'])
    def test_releases_below_the_floor(self, version: str) -> None:
        refusals = setup_environment.profile_release_refusals(_config(**{'claude-code-version': version}), isolated=True)

        assert refusals == [(
            f'claude-code-version {version} is older than 2.1.118, the first Claude Code release that honors '
            "DISABLE_UPDATES, which keeps a profile's own release from updating itself; use 2.1.118 or a later "
            'release, latest, or claude-code-binary: machine'
        )]

    @pytest.mark.parametrize('version', ['2.1', 'v2.1.332', '2.1.332-beta.1', '2.1.332+build', 'stable', '2.1.332.1', 2.1])
    def test_versions_of_another_shape(self, version: object) -> None:
        refusals = setup_environment.profile_release_refusals(_config(**{'claude-code-version': version}), isolated=True)

        assert refusals == [(
            f"claude-code-version '{version}' is not a release claude-code-binary: profile can install; "
            'use latest or an exact release X.Y.Z, such as 2.1.332'
        )]

    @pytest.mark.parametrize(('key', 'value'), [
        ('DISABLE_UPDATES', '0'), ('DISABLE_AUTOUPDATER', 'false'), ('DISABLE_UPDATES', 'off'),
        ('DISABLE_UPDATES', ''), ('DISABLE_AUTOUPDATER', 0),
    ])
    def test_update_control_switched_off(self, key: str, value: object) -> None:
        config = _config(**{'user-settings': {'env': {key: value}}})

        assert setup_environment.profile_release_refusals(config, isolated=True) == [(
            f"user-settings.env.{key} is '{value}', which switches the control off, while claude-code-binary: "
            "profile needs it on so the profile's own release never updates itself; remove the entry, or set "
            'claude-code-binary: machine'
        )]

    @pytest.mark.parametrize('value', ['1', 'true', 'TRUE', ' yes ', 'on', None])
    def test_update_control_left_on(self, value: str | None) -> None:
        config = _config(**{'user-settings': {'env': {'DISABLE_UPDATES': value, 'DISABLE_AUTOUPDATER': value}}})

        assert setup_environment.profile_release_refusals(config, isolated=True) == []

    @pytest.mark.parametrize('user_settings', [None, 'text', [], {'env': None}, {'env': 'text'}, {'env': []}, {}])
    def test_user_settings_of_any_shape(self, user_settings: object) -> None:
        assert setup_environment.profile_release_refusals(_config(**{'user-settings': user_settings}), isolated=True) == []

    def test_every_reason_at_once(self) -> None:
        config = _config(**{
            'claude-code-version': '2.1.100',
            'user-settings': {'env': {'DISABLE_UPDATES': '0', 'DISABLE_AUTOUPDATER': 'no'}},
        })

        refusals = setup_environment.profile_release_refusals(config, isolated=False)

        assert [refusal.split(' ', 2)[0] for refusal in refusals] == [
            'claude-code-binary:', 'claude-code-version', 'user-settings.env.DISABLE_AUTOUPDATER',
            'user-settings.env.DISABLE_UPDATES',
        ]


class TestProfileReleaseBinary:
    """A profile runs its release from bin/ inside its own directory."""

    @pytest.mark.parametrize(('platform_name', 'name'), [('win32', 'claude.exe'), ('linux', 'claude'), ('darwin', 'claude')])
    def test_binary_path(self, monkeypatch: pytest.MonkeyPatch, platform_name: str, name: str) -> None:
        monkeypatch.setattr(setup_environment.sys, 'platform', platform_name)

        assert setup_environment.profile_release_binary(Path('profile')) == Path('profile') / 'bin' / name


class TestUnitTestFixtures:
    """tests/conftest.py keeps every unit test off the release bucket and off a profile's binary."""

    @pytest.mark.parametrize('module_name', ['setup_environment', 'scripts.setup_environment'])
    def test_channel_and_probe_are_replaced(self, module_name: str) -> None:
        module = pytest.importorskip(module_name)

        def _never(_path: str) -> bytes:
            pytest.fail('the replaced reader asked the channel')

        assert module.read_latest_release(_never) == UNIT_TEST_LATEST_RELEASE
        release = module.read_release_manifest('2.1.950', 'win32-x64', _never)
        assert (release.version, release.size) == ('2.1.950', 400_000_000)
        assert module.probe_profile_release(Path('nowhere') / 'claude') is None

    @pytest.mark.parametrize('module_name', ['setup_environment', 'scripts.setup_environment'])
    def test_release_bucket_request_fails_the_test(self, module_name: str) -> None:
        module = pytest.importorskip(module_name)
        opener = module.CertificateFallbackOpener()

        with pytest.raises(pytest.fail.Exception, match='reached the Claude Code release bucket'):
            opener.open(f'{module.CLAUDE_RELEASES_BASE_URL}/latest', timeout=1)
