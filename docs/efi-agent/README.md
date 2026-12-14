# efi-agent

`efi-agent` is the command line tool data providers use to register their
film records in AVefi. It reads AVefi records from JSON files, gets a
persistent identifier (PID) for each new record and updates the PIDs of
records that were delivered before.

The tool is part of this repository (`app/efi_agent/`). The separate
repository [AV-EFI/efi-agent](https://github.com/AV-EFI/efi-agent) holds an
older copy and is no longer developed.

## Contents

| Page | What it covers |
|---|---|
| [Preparing records](records.md) | File format, the three record types, local identifiers, checking files before delivery |
| [Delivering with `submit`](submit.md) | The recommended way: delivery through the AVefi API |
| [Delivering with `push`](push.md) | The older way: writing directly to the handle system |
| [The PID journal](journal.md) | What the journal records and why you must keep it |
| [Troubleshooting](troubleshooting.md) | Error messages and what to do about them |

## Which command to use

| Command | Use it when |
|---|---|
| `submit` | You deliver records. The AVefi API checks them, queues them and registers the PIDs. You only need the user name and password of your institution's handle. |
| `push` | You operate the handle system credentials yourself and the AVefi team asked you to write directly. No server-side checks or queue. |
| `move-out` | You want to set aside files with activities that have no agent before delivering. |

## Installation

`efi-agent` needs Python 3.11 or newer. The simplest way is
[uv](https://docs.astral.sh/uv/), which installs the tool into its own
environment:

```console
$ uv tool install git+https://github.com/AV-EFI/api.git
$ efi-agent --help
Usage: efi-agent [OPTIONS] COMMAND [ARGS]...

Commands:
  move-out  Sift through files and move some bogus ones out of the way.
  push      Push AVefi records to the handle system, updating or creating...
  submit    Submit AVefi records to the AVefi API, creating or updating...
```

Update later with `uv tool upgrade api`. With pip, use a virtual
environment:

```console
$ python3 -m venv efi-agent-env
$ efi-agent-env/bin/pip install "api @ git+https://github.com/AV-EFI/api.git"
$ efi-agent-env/bin/efi-agent --help
```

The package is called `api` because the tool ships with the AVefi API.

### With Docker

From a checkout of this repository:

```console
$ docker network create --opt mtu=1450 proxy-network   # once
$ docker compose -f docker-compose.efi-agent.yml build
$ docker compose -f docker-compose.efi-agent.yml run --rm efi-agent submit --help
```

The checkout is mounted at `/data`, which is also the working directory, so
input files and the journal are read and written relative to the checkout.

## Quick start

```console
$ export EFI_AGENT_API_URL=https://testbed.av-efi.net/rest/v1
$ export EFI_AGENT_USERNAME=21.11155/TIB
$ efi-agent submit --journal tib-pids-testbed.json --dry-run preview/ records/*.json
$ efi-agent submit --journal tib-pids-testbed.json records/*.json
Password:
```

Ask the AVefi team for the user name and password of your institution. The
first command checks the records and shows how they would be split without
sending anything; the second delivers them to the test environment. Once
that works, deliver to production with
`EFI_AGENT_API_URL=https://www.av-efi.net/rest/v1` and a journal of its own,
e.g. `tib-pids.json`. Keep the journal: it is the only record of which
local identifier got which PID (see [The PID journal](journal.md)).

## Checking records without efi-agent

The checks `efi-agent` runs before sending come from the `avefi-validate`
tool in [av-efi-schema](https://github.com/AV-EFI/av-efi-schema). It is
installed together with `efi-agent` and can be used on its own:

```console
$ avefi-validate records/*.json
```
