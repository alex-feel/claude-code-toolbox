"""Unit tests for the update controls of a profile that runs its own Claude Code release.

apply_profile_release_settings() routes the controls of such a run into the
profile's own files only -- global-config (the profile's .claude.json) and
user-settings.env (its config.json) -- and never into os-env-variables;
while no profile of the machine's binary pins a version, it schedules the
OS-level deletions an unpinned run schedules. A value the configuration
declares wins with a warning. Step 16 of such a run sweeps none of the
profile's own files and still lists the stale copies other profiles hold,
and the listing of any run leaves out the directory of a profile whose
manifest records a release of its own. The plugin row of the summary names
the variable that turns plugin updates on, unless the configuration
declares it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment

CONTROLS = {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1'}
EXPORT_ITEM = 'launch.sh: export DISABLE_AUTOUPDATER=1 DISABLE_UPDATES=1 CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1'


def _apply(
    global_config: dict[str, Any] | None = None,
    user_settings: dict[str, Any] | None = None,
    os_env_variables: dict[str, str | None] | None = None,
    *,
    other_profile_pinned: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, str | None] | None, list[str], list[str]]:
    result = setup_environment.apply_profile_release_settings(
        global_config, user_settings, os_env_variables,
        other_profile_pinned=other_profile_pinned, runs='its own Claude Code release',
    )
    global_out, user_out, os_out, warnings, injected = result
    assert global_out is not None
    assert user_out is not None
    return global_out, user_out, os_out, warnings, injected


def _record(owner: str, path: Path) -> dict[str, str]:
    return {'version': '2.1.900', 'requested': '2.1.900', 'path': str(path), 'owner': owner, 'identity': 'id'}


def _profile(home: Path, name: str, *, manifest: dict[str, Any] | str | None) -> Path:
    """Create ~/.claude/NAME with the environment controls in settings.json, false controls in .claude.json."""
    directory = home / '.claude' / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'settings.json').write_text(json.dumps({'env': dict(CONTROLS)}), encoding='utf-8')
    (directory / '.claude.json').write_text(json.dumps({'autoUpdates': False}), encoding='utf-8')
    if isinstance(manifest, str):
        (directory / 'manifest.json').write_text(manifest, encoding='utf-8')
    elif manifest is not None:
        (directory / 'manifest.json').write_text(json.dumps({'name': name, **manifest}), encoding='utf-8')
    return directory


class TestRouting:
    """The controls go into the profile's own two files; the OS environment gets none of them."""

    def test_controls_go_to_global_config_and_user_settings_env(self) -> None:
        global_config, user_settings, os_env, warnings, injected = _apply(other_profile_pinned=True)

        assert global_config == {'autoUpdates': False, 'autoInstallIdeExtension': False, 'installMethod': 'native'}
        assert user_settings == {'env': CONTROLS}
        assert os_env is None
        assert warnings == []
        assert injected == [
            'global-config.autoUpdates: false',
            'global-config.autoInstallIdeExtension: false',
            'global-config.installMethod: native',
            'user-settings.env.DISABLE_AUTOUPDATER: "1"',
            'user-settings.env.DISABLE_UPDATES: "1"',
            'user-settings.env.CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL: "1"',
            EXPORT_ITEM,
        ]

    def test_existing_sections_keep_their_other_keys(self) -> None:
        global_config, user_settings, _, _, _ = _apply({'theme': 'dark'}, {'model': 'opus', 'env': {'A': 'b'}})

        assert global_config['theme'] == 'dark'
        assert user_settings['model'] == 'opus'
        assert user_settings['env'] == {'A': 'b', **CONTROLS}

    def test_nothing_pinned_schedules_the_os_deletions(self) -> None:
        _, _, os_env, _, _ = _apply(other_profile_pinned=False)

        assert os_env == dict.fromkeys(CONTROLS)

    def test_a_machine_pin_elsewhere_schedules_no_deletion(self) -> None:
        _, _, os_env, _, _ = _apply(os_env_variables={'PATH_EXTRA': 'x'}, other_profile_pinned=True)

        assert os_env == {'PATH_EXTRA': 'x'}

    def test_a_declared_os_variable_is_kept_as_declared(self) -> None:
        _, _, os_env, warnings, _ = _apply(os_env_variables={'DISABLE_UPDATES': '0'})

        assert os_env == {'DISABLE_UPDATES': '0', 'DISABLE_AUTOUPDATER': None, 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': None}
        assert warnings == []


class TestWarnButRespect:
    """A declared value wins; a contradicting one is warned about, a matching one is not."""

    @pytest.mark.parametrize('value', ['1', 'TRUE', ' yes ', 'on'])
    def test_enabled_spellings_match_silently(self, value: str) -> None:
        _, user_settings, _, warnings, injected = _apply(user_settings={'env': {'DISABLE_UPDATES': value}})

        assert user_settings['env']['DISABLE_UPDATES'] == value
        assert warnings == []
        assert 'user-settings.env.DISABLE_UPDATES: "1"' not in injected

    def test_falsy_ide_control_is_kept_with_a_warning(self) -> None:
        _, user_settings, _, warnings, _ = _apply(
            user_settings={'env': {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '0'}},
        )

        assert user_settings['env']['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] == '0'
        [warning] = warnings
        assert warning.startswith("User set user-settings.env.CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL to '0'")
        assert 'Respecting user value' in warning

    @pytest.mark.parametrize('key', list(CONTROLS))
    def test_null_control_is_kept_and_the_warning_names_the_launcher_export(self, key: str) -> None:
        _, user_settings, _, warnings, _ = _apply(user_settings={'env': {key: None}})

        assert user_settings['env'][key] is None
        [warning] = warnings
        assert f'User set user-settings.env.{key} to null' in warning
        assert 'config.json leaves it out' in warning
        assert f'launcher still exports {key}=1' in warning

    @pytest.mark.parametrize(
        ('key', 'value'),
        [('autoUpdates', True), ('autoInstallIdeExtension', True), ('installMethod', 'npm'), ('autoUpdates', None)],
    )
    def test_contradicting_global_config_value_is_kept_with_a_warning(self, key: str, value: object) -> None:
        global_config, _, _, warnings, injected = _apply(global_config={key: value})

        assert global_config[key] == value
        [warning] = warnings
        assert warning.startswith(f'User set global-config.{key} to {value!r}')
        assert 'Respecting user value' in warning
        assert not any(item.startswith(f'global-config.{key}:') for item in injected)

    @pytest.mark.parametrize(('key', 'value'), [('autoUpdates', False), ('installMethod', 'native')])
    def test_matching_global_config_value_is_silent(self, key: str, value: object) -> None:
        global_config, _, _, warnings, injected = _apply(global_config={key: value})

        assert global_config[key] == value
        assert warnings == []
        assert not any(item.startswith(f'global-config.{key}:') for item in injected)


class TestStaleListing:
    """A profile whose manifest records a release of its own holds its controls legitimately."""

    def test_own_release_profiles_are_left_out_and_machine_profiles_listed(self, tmp_path: Path) -> None:
        _profile(tmp_path, 'own', manifest={'claude_code_binary': _record('own', tmp_path / 'claude')})
        _profile(tmp_path, 'dep', manifest={'claude_code_binary': _record('src', tmp_path / 'claude')})
        _profile(tmp_path, 'mach', manifest={'claude_code_binary': None})
        _profile(tmp_path, 'bare', manifest=None)

        found = setup_environment.find_stale_controls_in_other_profiles(
            tmp_path, profile_dir=None, machine_pinned=False, user_declared_keys=frozenset(),
        )

        assert sorted({copy.profile for copy in found}) == ['bare', 'mach']

    def test_a_record_of_another_shape_is_left_out(self, tmp_path: Path) -> None:
        _profile(tmp_path, 'odd', manifest={'claude_code_binary': {'version': '2.1.900'}})
        _profile(tmp_path, 'mach', manifest={})

        found = setup_environment.find_stale_controls_in_other_profiles(
            tmp_path, profile_dir=None, machine_pinned=False, user_declared_keys=frozenset(),
        )

        assert {copy.profile for copy in found} == {'mach'}


class TestStep16OfAnOwnRelease:
    """Step 16 of an own-release run sweeps none of its files and lists the copies elsewhere."""

    def test_own_files_stay_and_other_copies_are_listed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        own = _profile(tmp_path, 'own', manifest={'claude_code_binary': _record('own', tmp_path / 'claude')})
        _profile(tmp_path, 'mach', manifest={})
        own_settings = (own / 'settings.json').read_bytes()
        own_claude_json = (own / '.claude.json').read_bytes()

        found = setup_environment._keep_profile_release_controls(
            machine_pinned=False, user_declared_keys=frozenset(), profile_dir=own, runs='its own Claude Code release',
        )

        assert (own / 'settings.json').read_bytes() == own_settings
        assert (own / '.claude.json').read_bytes() == own_claude_json
        assert {copy.profile for copy in found} == {'mach'}
        output = capsys.readouterr().out
        assert 'Step 16:' in output
        assert 'runs its own Claude Code release' in output

    def test_profiles_refreshed_after_the_run_are_not_listed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A content dependent the same command refreshes later settles its own files, so neither step lists it."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        own = _profile(tmp_path, 'own', manifest={'claude_code_binary': _record('own', tmp_path / 'claude')})
        _profile(tmp_path, 'Dep', manifest={})
        _profile(tmp_path, 'mach', manifest={})

        kept = setup_environment._keep_profile_release_controls(
            machine_pinned=False, user_declared_keys=frozenset(), profile_dir=own,
            runs='its own Claude Code release', refreshed=['dep'],
        )
        swept = setup_environment._run_stale_controls_cleanup(
            machine_pinned=False, user_declared_keys=frozenset(), profile_dir=own, refreshed=['dep'],
        )

        assert {copy.profile for copy in kept} == {'mach'}
        assert {copy.profile for copy in swept} == {'mach'}
        assert 'Dep' not in capsys.readouterr().out

    def test_control_the_machine_step_sweeps_the_same_files(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        mach = _profile(tmp_path, 'mach', manifest={})

        setup_environment._run_stale_controls_cleanup(
            machine_pinned=False, user_declared_keys=frozenset(), profile_dir=mach,
        )

        assert 'env' not in json.loads((mach / 'settings.json').read_text(encoding='utf-8'))
        assert 'autoUpdates' not in json.loads((mach / '.claude.json').read_text(encoding='utf-8'))


class TestPluginNote:
    """The plugin row names FORCE_AUTOUPDATE_PLUGINS unless the configuration declares it."""

    def test_row_names_the_variable_and_where_to_declare_it(self) -> None:
        note = setup_environment.profile_release_plugin_note(None, None)

        assert note is not None
        assert note.startswith("Plugins: no automatic updates in this profile's sessions")
        assert 'FORCE_AUTOUPDATE_PLUGINS' in note
        assert 'os-env-variables' in note

    @pytest.mark.parametrize(
        ('user_settings', 'os_env_variables'),
        [
            ({'env': {'FORCE_AUTOUPDATE_PLUGINS': '1'}}, None),
            (None, {'FORCE_AUTOUPDATE_PLUGINS': '1'}),
            (None, {'FORCE_AUTOUPDATE_PLUGINS': None}),
        ],
        ids=['user-settings', 'os-env-variables', 'null'],
    )
    def test_no_row_when_the_configuration_declares_the_variable(
        self, user_settings: dict[str, Any] | None, os_env_variables: dict[str, str | None] | None,
    ) -> None:
        assert setup_environment.profile_release_plugin_note(user_settings, os_env_variables) is None

    def test_row_when_only_other_variables_are_declared(self) -> None:
        note = setup_environment.profile_release_plugin_note({'env': {'A': '1'}, 'model': 'x'}, {'B': '2'})

        assert note is not None
