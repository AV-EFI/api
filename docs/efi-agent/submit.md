# Delivering with `submit`

`efi-agent submit` sends records to the AVefi API. The API checks them,
queues them and registers or updates the PIDs in the handle system on your
behalf. Your computer needs no handle system configuration.

```console
$ efi-agent submit --journal tib-pids.json records/*.json
```

## Access

| Setting | Option | Environment variable |
|---|---|---|
| API address, including `/rest/v1` | `--api-url` | `EFI_AGENT_API_URL` |
| User name: the handle of your institution, e.g. `21.11155/TIB` | `-u`, `--username` | `EFI_AGENT_USERNAME` |
| Password of that handle | – | `EFI_AGENT_PASSWORD` |

The password cannot be given as an option, because options end up in the
shell history and in the process list. If `EFI_AGENT_PASSWORD` is not set,
`submit` asks for it. The AVefi team gives you the credentials; the data
provider recorded with your PIDs is taken from the account.

There are two APIs:

| API | Address for `--api-url` | Use |
|---|---|---|
| Test environment | `https://testbed.av-efi.net/rest/v1` | Try out a delivery before the real one |
| Production | `https://www.av-efi.net/rest/v1` | Deliver records that are published in AVefi |

The address must start with `https://`. `submit` refuses `http://`
addresses, because the password would otherwise travel unencrypted; only a
test server on your own computer (`localhost`) may use `http://`.

Use a separate journal for each API. PIDs registered in the test
environment are not valid in production, and a journal that mixes both
would turn new records into updates of PIDs that do not exist there.

## What happens

1. **Read** all input files and the journal. Records whose local identifier
   already has a PID in the journal are turned into updates of that PID.
2. **Check** the records with the same rules the API uses. If anything is
   wrong, nothing is sent and the problems are listed (at most 20).
3. **Split** the delivery into submissions. Records that point to each other
   by local identifiers always stay together; the groups are packed into
   submissions of at most 2000 records and 10 MiB.
4. **Submit** up to four submissions at a time. When your institution has
   too many submissions waiting at the API, `submit` waits and tries again.
5. **Follow** each submission until the API has finished it, then copy the
   new and updated PIDs into the journal.

```mermaid
sequenceDiagram
    autonumber
    participant A as efi-agent
    participant API as AVefi API
    participant H as Handle system
    A->>A: Read files and journal, check records, split into submissions
    loop Each submission, up to 4 waiting at a time
        A->>API: POST /rest/v1/submissions
        alt Accepted
            API-->>A: 202 with token
        else Invalid records
            API-->>A: 422 with diagnostics
        else Queue of the institution full
            API-->>A: 409, efi-agent waits and tries again
        end
    end
    API->>H: Create or update PIDs (in the background)
    loop Until succeeded or failed
        A->>API: GET /rest/v1/submissions/{token}
    end
    A->>API: GET /rest/v1/submissions/{token}/journal
    A->>A: Add PIDs to the journal, save the state file
```

Progress is written to the terminal:

```text
INFO app.efi_agent.submit: Read 9 records, 0 of them already have a PID in the journal
INFO app.efi_agent.submit: Split into 1 submissions
INFO app.efi_agent.submit: Submission 1 accepted: 9 records, token 3f0c…
INFO app.efi_agent.submit: Submission 1 succeeded, 9 journal entries
```

The command exits with 0 when every submission succeeded and with 1
otherwise.

## Trying it out first

`--dry-run DIR` runs steps 1 to 3 and writes each submission to `DIR`
(`submission-0001.json`, …) instead of sending it. No credentials are
needed.

```console
$ efi-agent submit --journal tib-pids.json --dry-run preview/ records/*.json
```

## Interrupted runs and repeated deliveries

`submit` keeps a state file next to the journal (`tib-pids.json.state.json`,
or `--state FILE`). It records each submission with its token and status.
Run the **same command** again and it

- collects the results of submissions the API was still working on,
- sends submissions again that failed or were rejected,
- skips submissions that already succeeded.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> queued: accepted (202)
    [*] --> rejected: invalid (422)
    queued --> running
    running --> succeeded
    running --> failed
    note right of queued
        Run ended early (--no-wait, interruption):
        the next run asks for the status again
        instead of sending the records again.
    end note
    succeeded --> [*]: skipped by the next run
    failed --> [*]: sent again by the next run
    rejected --> [*]: sent again by the next run
```

Submissions are recognised by their records as read from the input files.
If you change records, the changed submissions are sent again.

`--no-wait` only submits and exits. Run the command again later, without
`--no-wait`, to collect the results.

When the API reports a submission as failed after it had already registered
some of its records, those PIDs are in the journal. The next run sends the
submission again; the records that already have a PID are updated, the rest
are created.

## Options

| Option | Default | Meaning |
|---|---|---|
| `-j`, `--journal FILE` | required | PID journal, read before and extended after each submission |
| `--state FILE` | `JOURNAL.state.json` | Submissions and their tokens |
| `--max-records N` | 2000 | Records per submission |
| `--max-bytes N` | 10485760 | Bytes per submission |
| `--max-in-flight N` | 4 | Submissions waiting at the API at the same time |
| `--poll-interval S` | 5 | Seconds between status requests |
| `--no-wait` | off | Submit and exit |
| `--dry-run DIR` | off | Write the submissions to `DIR`, send nothing |

The limits of the API are 2000 records and 10 MiB per submission, 100
waiting submissions and 500 MiB per institution. Lower `--max-records` if
you want smaller submissions; higher values are rejected by the API.

## How the API handles a submission

For reference, the endpoints `submit` uses:

| Request | Answer |
|---|---|
| `POST /rest/v1/submissions` with a JSON list of records | `202` with a `token`; `422` with diagnostics if a record is invalid; `409` if the queue of your institution is full; `413` if the body is too large; `401` for wrong credentials |
| `GET /rest/v1/submissions/{token}` | `status`: `queued`, `running`, `succeeded` or `failed`, with counts of completed and failed operations |
| `GET /rest/v1/submissions/{token}/journal?after=N` | One page of journal entries (`action`, `pid`, `local_id`, `record_type`, `outcome`, error code and message) and `next_after` |

All three use HTTP Basic authentication with the handle and its password.
