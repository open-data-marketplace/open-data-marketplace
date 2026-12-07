# Local installation on macOS

Use these platform notes before following the [local installation guide](installation.md).

## Install the prerequisites

If Homebrew is your package manager, install the tools and add the versioned
Node.js and PostgreSQL commands to the current shell.

```bash
brew install node@24 postgresql@16 uv
export PATH="$(brew --prefix node@24)/bin:$(brew --prefix postgresql@16)/bin:$PATH"
node --version
uv --version
psql --version
```

Use the package manager's shell setup instructions to keep the commands
available in new terminals. uv can supply Python 3.12, or use an existing
approved interpreter. [Homebrew installation](https://brew.sh/) · [Python with uv](https://docs.astral.sh/uv/guides/install-python/)

## Start PostgreSQL

```bash
brew services start postgresql@16
psql -d postgres
```

The Homebrew cluster commonly uses your macOS login as its database
administrator. If `psql` cannot connect, check `brew services list` and
`pg_isready`. Create the application role and database in this administrator
session. [PostgreSQL setup](installation.md#postgresql)

## Start Marketplace

In Terminal, change to the Marketplace source directory and run
`bash scripts/first-install.sh`. The installer prints the addresses and
where to find its logs. For alternate ports and first sign-in, follow
the [guided setup](installation.md#guided-first-install-ubuntu-and-macos).
