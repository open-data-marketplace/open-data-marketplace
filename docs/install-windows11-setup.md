# Local installation on Windows 11 with WSL 2

Run PostgreSQL, the API and the Vue development server inside Ubuntu on WSL 2.
Open Marketplace from your Windows browser. [Microsoft WSL installation guide](https://learn.microsoft.com/en-us/windows/wsl/install)

## Prepare Ubuntu

In an administrator PowerShell terminal, run:

```powershell
wsl --install -d Ubuntu
wsl --list --verbose
```

Restart if prompted, complete Ubuntu setup and confirm it is listed with
version `2`. From this point, run application commands in the Ubuntu shell.
Place the Marketplace source directory in the Linux filesystem under your
Ubuntu home directory. This keeps dependency I/O and file watching local to WSL.

## Start PostgreSQL and check the tools

Install the tools in the Ubuntu environment using the
[prerequisite list](installation.md#prerequisites). Verify
`node --version`, `npm --version`, `uv --version` and `psql --version`
in that shell. A Windows install of a tool does not configure it in Ubuntu.

Start PostgreSQL with `sudo service postgresql start`, or use
`sudo systemctl start postgresql` if systemd is enabled. Check it with
`pg_isready` and create the local role and database from
`sudo -u postgres psql`. [PostgreSQL setup](installation.md#postgresql)

## Start Marketplace

From the Marketplace source directory in Ubuntu, run
`bash scripts/first-install.sh`. Open the printed client address from
Windows. If that address does not load, first check it inside Ubuntu with
`curl --fail http://127.0.0.1:8080/`. A successful Ubuntu request with a
failed Windows request points to WSL host forwarding or a port conflict on
Windows. Try another port using the guided setup flags. [Guided setup and first sign-in](installation.md#guided-first-install-ubuntu-and-macos)
