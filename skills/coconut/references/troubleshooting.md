# Find why Coconut does not work

Start with `coconut status`, by the full path of the command (`references/cli.md`). Read the `Service` and `Relay` lines. Then use the section for the first line that is not healthy. **Coconut > Settings…** in Coconut.app shows the same state.

## The service

The `Service` line shows the state and the install folder, for example `Service: running (/Users/name/Coconut)`.

| State | Meaning | What to do |
|---|---|---|
| `running` | The service answers its health check. | Nothing. |
| `starting` | The process runs, but the health check does not answer yet. | Wait. A start can take minutes on a large database. Then read `error.log`. |
| `stopped` | No service process runs. | See "The service is stopped". |
| `not installed` | The install folder has no Coconut. | Run the setup: send the install command without a code, or choose **Set Up Coconut** in **Coconut > Settings…**. |

### The service is stopped

The service runs as a login item of Coconut.app.

1. Make sure that Coconut.app runs: `open -g /Applications/Coconut.app`.
2. If Settings shows **Allow Coconut in Login Items…**, the person must allow Coconut in **System Settings → General → Login Items**. You cannot do this for the person.
3. Make sure that **Start at Login** is on in Settings. When it is off, the service does not run.
4. Read `error.log` and `service.log`.

## The relay

The iPhone reaches the Mac only through the relay. The relay sidecar keeps an outgoing connection, so the Mac needs no VPN and no open port.

| State | Meaning |
|---|---|
| `connected` | The iPhone can reach the Mac. |
| `connecting`, `starting` | The sidecar connects now. Wait a minute. |
| `offline` | The sidecar cannot reach the relay. Check the internet connection of the Mac. |
| `stopped` | The sidecar does not run. Make sure that Coconut.app runs and that **Start at Login** is on. |
| `not installed` | This Mac has no relay route. The setup is not complete. Run the setup again. |

When the iPhone showed "Relay unreachable", find out why the connection ended:

1. Run `coconut status`. The `Last relay disconnect` line shows the time and the cause of the last end of a connected relay socket, and the count of reconnects since the sidecar started.
2. Read `.runtime/host/tunnel/events.log`, and `events.log.1` for older events. Each line is one JSON event with a UTC time. Find the `disconnected` lines near the time of the problem. `cause` is `relay_closed`, `network_error`, `ping_timeout`, `wake`, `network_changed`, or `invalid_url`. `channel_close` lines with `by: mac` show a failed phone session, and `backend_unreachable` lines show that the sidecar could not reach the service.

Read `tunnel.log` and `tunnel-error.log` for more details.

## Notification previews

A notification shows "Open Coconut to read this update." when the iPhone cannot decrypt its preview. The iPhone app reports the last preview result when it connects. `coconut status` then shows one `Notification previews (<iPhone>)` line for each iPhone:

| Line | Meaning |
|---|---|
| `working (last preview <time>)` | The notification extension decrypted a preview at that time. |
| `failing since <time>: <reason>` | Each notification after that time showed the fallback text. |
| `failing since <time>: the app: <reason>` | The app could not save the keys of the previews. |
| `no report from the notification extension yet` | The app saved its keys, but the extension has not run for an encrypted notification. If the Mac sent notifications after that, iOS did not start the extension. |

A reason such as `keychain read -34018` means that the build has the wrong keychain group. Install a new build. The service log has the same lines. An iPhone app or a Mac from before this report shows no line.

## An update failed

`coconut status` shows the error on the `Last update error` line. A failed update restores the earlier source, so Coconut keeps running.

- "A managed source file changed": somebody edited a file in the install folder. Tell the person. Do not edit or delete files there.
- For other errors, run `coconut update` once more. If it fails again, report the error to the person.

## Logs and data

All Coconut data is in the install folder (default `~/Coconut`). Read the files with `read_file`.

| Path in the install folder | Content |
|---|---|
| `.runtime/host/logs/service.log` | The output of the service. |
| `.runtime/host/logs/error.log` | The errors of the service. |
| `.runtime/host/logs/install-source.log`, `install-source.log.1` | The full output of each source install, with the traceback of a failure. |
| `.runtime/host/logs/tunnel.log`, `tunnel-error.log` | The relay sidecar. |
| `.runtime/host/tunnel/events.log`, `events.log.1` | The connection events of the relay sidecar, as JSON lines. |
| `.runtime/host/tunnel/status.json` | The state of the relay sidecar, with the last disconnect and its cause. |
| `.runtime/host/coconut.sqlite3` | The Coconut database: agents, conversations, and tasks. |
| `.runtime/host/bots/<agent ID>` | Coconut's own files of one agent: its workspace, its browser and its temporary files. Its `SOUL.md`, `config.yaml` and memory are in the folder of its project (`~/.hermes/profiles/<name>`). |
| `skills/coconut` | This skill. |

**Open Logs** in Settings opens the logs folder.
