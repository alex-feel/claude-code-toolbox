# Contributing to Claude Code Toolbox

Thank you for your interest in contributing to the Claude Code Toolbox! We appreciate your help in improving our installation scripts, sub-agents, slash commands, and documentation.

## Code of Conduct

By participating in this project, you agree to maintain a respectful and inclusive environment for all contributors.

## Commit Conventions

We follow the [Conventional Commits](https://www.conventionalcommits.org/) specification to maintain a clear and consistent commit history.

### Commit Message Format

```text
type: description

[optional body]

[optional footer]
```

### Commit Types

Below are the conventional commit types we use. These types are used by Release Please to automatically:
- Generate CHANGELOG.md entries
- Create release PRs
- Bump version numbers according to semantic versioning

**Version Bump Rules:**
- `feat`: Triggers a minor version bump (0.x.0)
- `fix`: Triggers a patch version bump (0.0.x)
- `feat!` or `fix!` or `BREAKING CHANGE:`: Triggers a major version bump (x.0.0)
- Other types (`chore`, `docs`, `ci`, `test`): No version bump but may appear in changelog

#### feat
For new features or functionality:
- No scopes needed
- Example: `feat: add automatic Node.js version detection`
- Example: `feat: implement Linux installation script`
- Example: `feat: add performance-optimizer sub-agent`
- Example: `feat: create debug slash command`

#### fix
For bug fixes or reverting previous commits:
- No scopes needed
- Example: `fix: resolve Git Bash detection on Windows 11`
- Example: `fix: handle spaces in installation paths`
- Example: `fix: correct Node.js version comparison logic`
- Example: `fix: restore PowerShell execution policy after install`

#### chore
For maintenance tasks and infrastructure:
- No scopes needed
- Example: `chore: update PowerShell script analyzer rules`
- Example: `chore: reorganize agent templates directory`
- Example: `chore: update release workflow`
- Example: `chore: bump minimum Node.js version to 18`

#### docs
For documentation improvements:
- No scopes needed
- Example: `docs: update installation instructions for Windows`
- Example: `docs: add troubleshooting guide for proxy setups`
- Example: `docs: clarify sub-agent frontmatter fields`
- Example: `docs: add new slash commands`

#### ci
For changes to CI/CD configuration files and pipelines:
- No scopes needed
- Example: `ci: add GitHub Actions lint workflow`
- Example: `ci: configure release automation`
- Example: `ci: add PowerShell script validation`
- Example: `ci: update security scanning configuration`

#### test
For test-related changes:
- No scopes needed
- Example: `test: add installation script unit tests`
- Example: `test: implement sub-agent validation tests`
- Example: `test: cover edge cases in path detection`
- Example: `test: add cross-platform compatibility tests`

### Example Commit Messages

```text
feat: add automatic Git Bash installation for Windows

- Detect existing Git installation
- Install via winget or direct download
- Configure CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH environment variable
- Verify installation with claude doctor
```

```text
fix: handle corporate proxy authentication

Resolve installation failures behind corporate proxies by:
- Supporting authenticated proxy settings
- Using system proxy configuration
- Providing fallback download methods
```

```text
docs: add macOS installation guide

- Document Homebrew installation method
- Include manual installation steps
- Add troubleshooting section for common issues
```

## How to Contribute

### Reporting Issues

1. Check existing issues to avoid duplicates
2. Use issue templates when available
3. Include:
   - Clear description of the problem
   - Steps to reproduce
   - Expected vs actual behavior
   - System information (OS, versions)
   - Error messages and logs

### Submitting Pull Requests

1. **Fork** the repository and create a feature branch from `main`
2. Make your changes following our guidelines
3. Test thoroughly on relevant platforms
4. Commit with clear messages following our conventions
5. Push to your fork
6. Open a Pull Request with a clear description

## Development Setup

### Pre-commit Hooks

This project uses pre-commit hooks to ensure code quality. Pre-commit is automatically installed as a dev dependency when you set up the project:

```bash
# Create and activate virtual environment
uv venv
# Activate the venv as shown by uv output (platform-specific)

# Install all dependencies including pre-commit
uv sync

# Install the git hooks
uv run pre-commit install

# Run manually on all files
uv run pre-commit run --all-files
```

**Configured hooks:**
- **Ruff**: Python linting with `--fix` for auto-correction
- **ty**: Python type checking
- **Markdownlint**: Markdown formatting and style checking
- **PSScriptAnalyzer**: PowerShell script analysis (Windows only)
- **Shellcheck**: Shell script linting
- **Commitizen**: Commit message format validation
- **JSON/YAML validators**: Syntax checking
- **File formatting**: End-of-file fixing, trailing whitespace removal

## Development Guidelines

### PowerShell Scripts (Windows)

1. **Compatibility**: Target PowerShell 5.1 minimum
2. **Error Handling**: Use proper try-catch blocks
3. **Logging**: Use consistent Write-Info/Ok/Warn/Err functions
4. **Testing**: Test on Windows 10 and 11
5. **Linting**: Must pass PSScriptAnalyzer checks
6. **Documentation**: Include clear comments and usage examples

### Shell Scripts (Linux/macOS)

1. **Compatibility**: Target bash 4.0+
2. **Portability**: Test on multiple distributions/versions
3. **Error Handling**: Use `set -euo pipefail`
4. **Style**: Follow Google Shell Style Guide
5. **Linting**: Must pass shellcheck with `--severity=warning`
6. **Cross-platform**: Consider differences between Linux and macOS

### Python Scripts

1. **Compatibility**: Python 3.12 (managed by uv)
2. **Style**: Must pass all pre-commit hooks (Ruff, ty)
3. **Error Handling**: Comprehensive try-except blocks
4. **Cross-platform**: Test on Windows, Linux, and macOS
5. **Dependencies**: Use uv for package management

### General Guidelines

1. **Security First**
   - Never hardcode secrets or API keys
   - Validate all inputs
   - Use HTTPS for downloads
   - Implement proper error handling

2. **User Experience**
   - Clear, informative messages
   - Graceful fallbacks
   - Minimal user interaction required
   - Support common edge cases

3. **Code Quality**
   - Self-documenting code
   - Consistent formatting
   - Modular functions
   - Avoid code duplication

## Testing

### Python Tests

**ALWAYS run the full test suite after making ANY change that is not documentation-only (see below):**

```bash
# Run all tests on four workers (REQUIRED before committing)
uv run pytest -n 4 --dist loadfile --max-worker-restart 0 --timeout 300 --junitxml=.pytest_cache/full-run.xml

# After a four-worker run that tripped a time limit: re-run its unsettled test files in one process
uv run python tests/rerun_unsettled.py --timeout 300

# Run all tests in one process, where four workers are too many for the machine
uv run pytest --timeout 300

# Run with coverage report
uv run pytest --cov=scripts

# Run specific test files
uv run pytest tests/test_setup_environment.py
uv run pytest tests/test_install_claude.py

# Run tests matching a pattern
uv run pytest -k "test_colors"

# Run tests with verbose output
uv run pytest -v
```

A four-worker run that loses a worker, or fails a test with a message that names a time limit, means the machine lacks the resources for four workers. Run `uv run python tests/rerun_unsettled.py --timeout 300` then: it reads `.pytest_cache/full-run.xml`, which the four-worker command writes, and runs again, in one process, every test file that holds a test the four-worker run did not pass or skip. Its result decides, as long as nothing changed since the four-worker run. On a machine that always lacks the resources, run all tests in one process from the start.

A documentation-only change, one that touches only `README.md`, `CONTRIBUTING.md`, `CLAUDE.md`, `SECURITY.md` or files under `docs/`, needs no full run, because no test reads those files except `tests/test_readme_front_page.py`, which reads `README.md`. Run `uv run pytest tests/test_readme_front_page.py` when `README.md` changed, then the pre-commit hooks. CI runs every test on the pull request.

**If any tests fail, they MUST be fixed before proceeding. The codebase must maintain 100% test pass rate at all times.**

### Code Quality & Linting

**CRITICAL: Always use pre-commit for code quality checks. DO NOT use `ruff format` or `ruff check --fix` directly.**

```bash
# Run all pre-commit hooks (this is the CORRECT way to validate code)
uv run pre-commit run --all-files

# Run specific pre-commit hooks
uv run pre-commit run ruff-check       # Linting + autofix
uv run pre-commit run ty               # Type checking
uv run pre-commit run shellcheck       # Shell script linting
uv run pre-commit run markdownlint     # Markdown linting
uv run pre-commit run psscriptanalyzer # PowerShell linting (Windows only)
```

### Before Submitting

Test your changes:

1. **Run Python Tests** (MANDATORY; a documentation-only change runs what [Python Tests](#python-tests) names for it instead)
   ```bash
   uv run pytest -n 4 --dist loadfile --max-worker-restart 0 --timeout 300 --junitxml=.pytest_cache/full-run.xml
   ```

2. **Run Pre-commit Hooks**
   ```bash
   uv run pre-commit run --all-files
   ```

3. **Test Installation Scripts**
   ```powershell
   # Windows - test bootstrap scripts
   .\scripts\windows\install-claude-windows.ps1
   .\scripts\windows\setup-environment.ps1

   # Linux/macOS - test bootstrap scripts
   bash scripts/linux/install-claude-linux.sh
   bash scripts/linux/setup-environment.sh
   ```

4. **Components**
   - Test in Claude Code
   - Verify functionality works as expected
   - Check tool permissions and configurations

5. **Documentation**
   - Run markdownlint via pre-commit: `uv run pre-commit run markdownlint`
   - Check for broken links
   - Verify code examples work
   - Ensure formatting is correct

## Project Structure

```text
claude-code-toolbox/
├── scripts/
│   ├── install_claude.py            # Cross-platform Claude installer
│   ├── setup_environment.py         # Cross-platform environment setup
│   ├── windows/                     # Windows bootstrap scripts
│   │   ├── install-claude-windows.ps1 # Claude installation script
│   │   └── setup-environment.ps1    # Environment setup script
│   ├── linux/                       # Linux bootstrap scripts
│   │   ├── install-claude-linux.sh  # Claude installation script
│   │   └── setup-environment.sh     # Environment setup script
│   ├── macos/                       # macOS bootstrap scripts
│   │   ├── install-claude-macos.sh  # Claude installation script
│   │   └── setup-environment.sh     # Environment setup script
│   └── hooks/                       # Git hooks and validators
├── tests/                           # Test suite
│   ├── test_install_claude.py       # Tests for installer
│   └── test_setup_environment.py    # Tests for environment setup
├── docs/                            # Technical documentation
├── .github/                         # GitHub workflows and templates
│   └── workflows/
│       ├── lint.yml                 # Linting and validation
│       └── release-please.yml       # Automated releases
├── pyproject.toml                   # Python project configuration
├── .pre-commit-config.yaml          # Pre-commit hook configuration
├── release-please-config.json       # Release automation config
├── .release-please-manifest.json   # Version tracking
├── CLAUDE.md                        # Claude Code instructions
├── README.md                        # User documentation
└── CONTRIBUTING.md                  # This file
```

## Adding New Features

1. **Discuss First**: Open an issue for significant changes
2. **Design**: Document the approach in the issue
3. **Implement**: Follow coding guidelines
4. **Test**: Include test scenarios and ensure all tests pass
5. **Document**: Update relevant documentation
6. **Submit**: Create a pull request

## CRITICAL: Testing Workflow After Code Changes

**Testing is MANDATORY after ANY code changes:**

1. Make your code changes
2. Run the full test suite (see [Python Tests](#python-tests)) to check all tests pass
3. Fix any failing tests immediately
4. Run `uv run pre-commit run --all-files` for code quality validation
5. Only commit when ALL tests pass and all pre-commit hooks pass

**Never skip the test suite. Even small changes can have unexpected impacts.**

## Documentation Requirements

- Update README.md for user-facing changes
- Add/update docs/ for detailed technical documentation
- Include inline comments for complex logic
- Update CLAUDE.md if changing development workflows

## Important: Version Management

- **DO NOT manually edit CHANGELOG.md** - automatically generated by Release Please
- **DO NOT manually edit the `version` field in pyproject.toml or CITATION.cff** - automatically updated by Release Please
- **DO NOT manually edit .release-please-manifest.json** - managed by Release Please
- Use conventional commits to trigger automatic versioning and changelog updates

## Pull Request Process

1. Run tests: the full test suite, or what a documentation-only change runs instead, see [Python Tests](#python-tests) (MUST pass 100%)
2. Run pre-commit hooks: `uv run pre-commit run --all-files`
3. Update documentation as needed
4. Use conventional commits for automatic changelog generation
5. Push to your fork and open PR
6. Wait for CI checks to pass:
   - Pre-commit validation (Ubuntu)
   - PSScriptAnalyzer (Windows)
   - Security scanning (Trivy)
   - Tests, E2E tests and the package smoke test (Linux and Windows, plus macOS when the PR changes `scripts/` outside the Windows and Linux bootstrap scripts, `tests/` or packaging)
7. Request review from maintainers
8. Address review feedback
9. Squash commits if requested
10. Merge after approval

**Release Please Workflow**:

1. After merging PRs to main, Release Please automatically:
   - Creates/updates a release PR with:
     - Generated CHANGELOG.md entries from commit messages
     - Bumped version in pyproject.toml and CITATION.cff
     - Updated .release-please-manifest.json
   - The release PR title shows the new version number

2. When the release PR is merged:
   - A GitHub release is created with the changelog
   - A git tag is created for the version
   - The main branch contains the updated version files

3. Version bump logic:
   - `feat`: minor bump (0.x.0)
   - `fix`: patch bump (0.0.x)
   - Breaking changes: major bump (x.0.0)
   - Other types: no version change

## Review Process

1. Automated checks must pass:
   - Pre-commit hooks (Ruff, markdownlint, shellcheck, etc.)
   - PSScriptAnalyzer for PowerShell
   - Trivy security scanning
   - Commitizen validation
   - Tests, E2E tests and the package smoke test (see Test & Coverage below)
2. Code review by maintainers
3. Testing in relevant environments
4. Documentation review
5. Final approval and merge

## CI/CD Pipeline

### GitHub Actions Workflows

1. **Lint and Validate** (`lint.yml`):
   - Triggers on pull requests
   - Runs pre-commit hooks on Ubuntu
   - Runs PSScriptAnalyzer on Windows
   - Performs security scanning with Trivy
   - Skips Release Please PRs

2. **Test & Coverage** (`test.yml`):
   - Triggers on pull requests and on manual runs (`workflow_dispatch`)
   - Runs the unit tests, the install-script import check, the E2E tests and the package smoke test on Linux and Windows
   - Adds macOS when the PR changes `scripts/` outside `scripts/windows/` and `scripts/linux/`, `tests/`, `pyproject.toml`, `uv.lock`, `.python-version` or `test.yml` itself
   - Runs only the package smoke test on Release Please PRs, on all three platforms; a manual run tests every platform
   - Ends with a Test Summary that lists each job's result and platforms and fails when a job failed or was cancelled

3. **Release Please** (`release-please.yml`):
   - Triggers on pushes to main
   - Automatically creates release PRs
   - Generates CHANGELOG.md from commits
   - Bumps version numbers
   - Creates GitHub releases

## Questions?

- [Open a question](https://github.com/alex-feel/claude-code-toolbox/issues/new?template=question.yml) for general questions
- Check [existing issues](https://github.com/alex-feel/claude-code-toolbox/issues) for answers
- Refer to [documentation](https://github.com/alex-feel/claude-code-toolbox#readme) first
- Contact maintainers if needed

## License

By contributing, you agree that your contributions will be licensed under the MIT License.

Thank you for contributing to Claude Code Toolbox!
