# Delivering with `push`

`efi-agent push` writes records directly to the handle system (ePIC). It is
the way AVefi PIDs were registered before the submission API existed. Use
[`submit`](submit.md) unless the AVefi team asks you to use `push`: `push`
only checks that records fit the schema, not the further rules the API
applies, has no queue, and needs the handle system credentials on your
computer.

```console
$ efi-agent push --journal tib-pids.json --profile tib-profile.json \
    --prefix 21.11155 records/*.json
```

## Configuration

`push` reads the credentials from `config/credentials.json` **in the current
working directory**. The file holds a list with one entry per prefix:

```json
[
  {
    "prefix": "21.11155",
    "base_url": "https://<epic-host>/<path>/handles/",
    "username": "...",
    "password": "..."
  }
]
```

`base_url` is the address of the ePIC API under which a PID is reached as
`<base_url><prefix>/<suffix>`. Ask the AVefi team for the values and keep
the file readable only for yourself.

With Docker (`docker-compose.efi-agent.yml`) the `config` directory of the
checkout is mounted read-only into the container, so the same file is used.

## Options

| Option | Meaning |
|---|---|
| `-j`, `--journal FILE` | PID journal, read before and rewritten after each input file |
| `-p`, `--profile FILE` | The data provider to record in `described_by` |
| `--prefix TEXT` | Handle prefix for new PIDs, e.g. `21.11155`; also selects the credentials |
| `--suffix TEXT` | Appended to each new PID as `-<suffix>` |

The profile is a small JSON file:

```json
{
  "has_issuer_id": "https://w3id.org/isil/DE-89",
  "has_issuer_name": "Technische Informationsbibliothek (TIB)"
}
```

## How it works

Each input file is processed on its own. Records are created or updated in
an order that makes sure a referenced record has a PID before the records
pointing to it are written; local identifiers in references are replaced by
the PIDs. Every completed operation is appended to the journal, which is
saved after each file and when an error stops the run. Running the command
again skips the operations already in the journal.

A file whose records point to local identifiers that are not in the same
file is skipped with the message `Skipped FILE due to incomplete data`.

## Moving from `push` to `submit`

The journal format is the same. Point `submit` at the journal `push` wrote
and records delivered before are updated instead of created again:

```console
$ efi-agent submit --journal tib-pids.json records/*.json
```
