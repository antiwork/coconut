// The `coconut` tool in Coconut.app/Contents/Helpers. The login items run `service` and `sidecar`. A person or a
// agent runs `pair`, `status`, `agent` and `team`. On a team-only Mac (InstallMode), each command for a phone or
// for the harness prints one line and exits with 1 (TeamOnlyRefusal). A word that is not a command, an unknown flag or a
// wrong number of arguments prints one line and exits with 64.
import CoconutKit
import Foundation

/// One command of the tool: its forms and what it does, one example, and the words that it takes. `flags` nil means
/// that the command reads its own words (agent, team).
struct Command {
    let name: String
    let text: String
    let example: String
    var flags: Set<String>? = []
    var arguments: ClosedRange<Int> = 0...0
    /// Only the app and its login items run it. The help lists it under "For the app only".
    var appOnly = false
}

let commands = [
    Command(name: "status", text: """
          status [--json]
                    Print the version, the update settings, the last update check and error, and the state of the
                    service, the relay and the harness. On a Mac that runs Coconut for a team only: the mode, the service and
                    each team. --json prints the service state as JSON.
        """, example: "coconut status --json", flags: ["--json"]),
    Command(name: "update", text: """
          update [--wait] [--json]
                    Check for a newer Coconut.app now, and install it. Prints the result and returns when the install
                    starts: the service updates after its running agent work finishes, also the turn that ran this
                    command. Run coconut status later to see the end. --wait waits for the end (not inside an agent
                    turn). --json prints only the result as JSON: outcome, version, before and message.
        """, example: "coconut update", flags: ["--wait", "--json"]),
    Command(name: "settings", text: """
          settings [--json]
                    Print the update settings.
          settings automatic-updates on|off [--json]
                    Turn automatic updates on or off. When on, Coconut.app checks every hour and installs.
          settings team-phones on|off
                    On a Mac that runs Coconut for a team only: let the phones of the members of its teams pair
                    with coconut pair <code> <member>, or stop them. The service starts again, and with the phones on
                    it runs the relay sidecar. The command waits for that, and exits with 1 when it fails.
        """, example: "coconut settings automatic-updates on", flags: ["--json"], arguments: 0...2),
    Command(name: "harness", text: """
          harness [--json]
                    Print the harness that runs the chats of every agent, and the choices.
          harness <name> [--json]
                    Move every agent to mote, claude-code or codex. The next turn of each chat runs there. Works
                    while the service runs or is stopped.
        """, example: "coconut harness mote", flags: ["--json"], arguments: 0...1),
    Command(name: "pair", text: """
          pair      Print a one-time iPhone setup link. Not on a Mac that runs Coconut for a team only.
          pair <code>
                    Pair the iPhone that shows this code. The harness runs this from the iPhone's message.
          pair <code> <member> [<team>] [--of <member ID>]
                    On a Mac that runs Coconut for a team only, with the phones of the members on: pair the phone
                    that shows this code for this member of a team. <team> names the team when the Mac has more than
                    one. The member then writes to the agents of this Mac in a private chat. A new name makes a
                    new member. For one more phone of a member, give its member ID (coconut phones) as <member>.
                    --of with the member ID of a member of the team with a Mac links a new member to that person:
                    the phone also shows and answers the cards of the agents for that member.
        """, example: "coconut pair <the code on the iPhone>", arguments: 0...3),
    Command(name: "phones", text: """
          phones [--json]
                    On a Mac that runs Coconut for a team only: print each phone member of its teams, with the
                    member ID and the ID of each phone.
          phones remove <phone ID or member ID> [--json]
                    Remove one phone, or a member with all of its phones. The phone says at once that it is no
                    longer paired, also after team-phones goes off and on. The chat of a removed member stays.
        """, example: "coconut phones remove <member ID>", flags: ["--json"], arguments: 0...2),
    Command(name: "agent", text: """
          agent [--json]
                    Print the agents of this Mac: the name, the ID, the state (active or deleted) and the folder.
          agent delete <name or ID> [--confirm <name>] [--json]
                    Delete the agent as Delete in the app does: its folder, its chats and its pages stay, its routines
                    stop and its work waits. Without --confirm, print what the delete does and the command that does
                    it, and change nothing. The name after --confirm must be the exact name of the agent. When two
                    agents have the same name, give the ID. The Coconut agent and the projects stay.
          agent restore <name or ID> [--json]
                    Bring back a deleted agent. Restore in the app does the same.
        """, example: "coconut agent delete Research", flags: nil),
    Command(name: "usage", text: """
          usage record --agent <name or ID> --harness <name> --model <ID> [--provider <name>] --input <N>
                    --output <N> --cache-read <N> --cache-write <N> [--reasoning <N>] --started <Unix seconds>
                    --ended <Unix seconds> --run <ID of the run> [--session <text>] [--json]
                    Record the usage of one run that Coconut did not start, for example a helper mote that a script
                    of the agent starts, so the Spend page counts it under the agent. The same --run a second time
                    changes nothing.
          usage record --agent <name or ID> --from-mote-session <session .jsonl> [--json]
                    Read the model, the tokens and the times from a mote session and its .usage file. The run is the
                    name of the session file and its number of calls, so after a resume only the new calls count. An
                    option given beside it replaces what the file says.
          usage read [--days <N>]
                    Print the spend of the agents of this Mac for the last N days (1 to 42, 7 when not given) as
                    JSON: the total, each agent, model, harness and starter. An agent that Coconut does not run
                    reads it outside a turn for a Spend page.
        """, example: "coconut usage record --agent Care --from-mote-session \"$MOTE_HOME/sessions/<session>.jsonl\"",
            flags: nil),
    Command(name: "page", text: """
          page save --home <agent folder> --key <key> --title <title> [--format markdown|html] [--summary <text>]
                    [--audience team] --file <path or -> [--json]
                    For an agent that Coconut does not run: save a page of the Library for the agent of this agent
                    folder. --file - reads the content from standard input. The same key replaces the page. A save
                    that changes nothing writes nothing. On a Mac that runs Coconut for a team only, give --audience
                    team. On a Mac with a person, give no --audience: only the person shares a page.
          page read --home <agent folder> [--key <key>]
                    Print the page of the key, with its content and its audience, as JSON. Without --key, print the
                    list of the pages. Not on a Mac that runs Coconut for a team only.
          page delete --home <agent folder> --key <key> [--json]
                    Delete the page of the key with all its versions. A key with no page changes nothing.
        """, example: "coconut page save --home \"$HOME/agents/care\" --key spend --title Spend --file spend.md",
            flags: nil),
    Command(name: "team", text: """
          team [--json]
                    Print the teams of this Mac: the name, the state, the admin, the members, the agents and the sync
                    error. --json prints the answer of the service as JSON.
          team join [--name <text>]
                    Join a team with the invite link on standard input. The link is a secret: pipe it to the command.
                    --name is the name of this Mac in the member list.
          team new-agent <name> [--home <path>]
                    On a Mac that runs Coconut for a team only: declare an agent for the agent folder that it stands for.
                    Without --home, the service takes its own agent folder.
          team add-agent <agent> [--team <name or ID>]
                    Add an agent of this Mac to the team. <agent> is the ID or the name of the agent. --team is necessary
                    when this Mac is in more than one team.
          team remove-agent <agent> [--team <name or ID>]
                    Remove an agent of this Mac from the team.
          team leave [--confirm <name of the team>] [--team <name or ID>]
                    Leave the team, and delete its copy and its keys on this Mac. Without --confirm, print what a leave
                    does and the command for each team, and change nothing. The name after --confirm chooses the team.
                    --team <ID> is necessary only when two teams of this Mac have the same name.
          team connect-chat <agent> [--confirm]
                    On a Mac that runs Coconut for a team only: let the agent answer each member of its teams who names it
                    in the team chat. Without --confirm, print each change in the agent folder of the agent and change
                    nothing. With --confirm, make the changes. Then restart the agent runner of the agent yourself.
          team disconnect-chat <agent>
                    Take away what connect-chat added. Then restart the agent runner of the agent yourself.
        """, example: "printf '%s\\n' '<the invite link>' | coconut team join", flags: nil),
    Command(name: "confine", text: """
          confine [--member <member ID>] [--store <folder>]... [--own <path>]... [--read-only <path>]...
                  -- <command> [<argument>]...
                    Run the command of one agent run in a macOS sandbox. The run cannot directly read Coconut's data
                    folder or a --store folder, and cannot change a --read-only path, Coconut or its Python. With
                    --member, it reads and writes the private folder of that member. --own allows a path in a store
                    again: a folder when it ends with /, else a prefix of file names. The run has no bridge. It is not
                    a guard against code that a run leaves for later (docs/install-and-update.md). Nothing runs when
                    the sandbox does not start.
        """, example: "coconut confine --member <member ID> --store <home>/sessions --store <home>/spill "
            + "--own <home>/sessions/<session>. --own <home>/spill/<session>/ -- <command>", flags: nil),
    Command(name: "version", text: """
          version [--json]
                    Print the version of Coconut.app. --json prints the version and the build.
        """, example: "coconut version", flags: ["--json"]),
    Command(name: "help", text: """
          help [<command>]
                    Print this list, or the forms of one command. coconut <command> --help does the same.
        """, example: "coconut help team", arguments: 0...1),
    Command(name: "install-source", text: """
          install-source [--if-needed] [--set-up]
                    Install the Coconut source that this app carries. --if-needed skips an install that is current.
                    The app runs this after each update. --set-up also adds the coconut skill to the harness (full install
                    only).
        """, example: "coconut install-source --if-needed", flags: ["--if-needed", "--set-up"], appOnly: true),
    Command(name: "migrate", text: """
          migrate   Stop the service of the earlier LaunchAgents and move them aside, so the app's login items run it.
                    It opens Coconut.app and waits up to one minute for the service of its login items.
        """, example: "coconut migrate", appOnly: true),
    Command(name: "service", text: """
          service   Run the Coconut service. The login item uses this command.
        """, example: "coconut service", appOnly: true),
    Command(name: "sidecar", text: """
          sidecar   Run the relay sidecar. The login item uses this command.
        """, example: "coconut sidecar", appOnly: true),
]

let usage = """
    Usage: coconut <command>. Run coconut help <command> to see one command.

    \(commands.filter { !$0.appOnly }.map(\.text).joined(separator: "\n"))

    For the app only:
    \(commands.filter(\.appOnly).map(\.text).joined(separator: "\n"))

    Coconut.app has no window. Coconut.app --set-up sets up Coconut without a click. The install script opens the
    app with it. Coconut.app --set-up --team-only sets up a Mac with no person for a team only: Coconut keeps
    its teams and the pages of its agents, and touches nothing of the harness until coconut team connect-chat --confirm.
    Coconut.app --remove removes a team-only install. See docs/install-and-update.md, "A Mac without a person".
    """

func fail(_ message: String, code: Int32 = 1) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(code)
}

/// The number of one-letter changes from one word to the other (Levenshtein), for the nearest command.
func distance(_ one: String, _ other: String) -> Int {
    let other = Array(other)
    var row = Array(0...other.count)
    for (index, letter) in one.enumerated() {
        var next = [index + 1]
        for (column, match) in other.enumerated() {
            next.append(min(row[column + 1] + 1, next[column] + 1, row[column] + (letter == match ? 0 : 1)))
        }
        row = next
    }
    return row[other.count]
}

/// One line for a word that is not a command, with the nearest command when one is near.
func unknownCommand(_ word: String) -> Never {
    let near = commands.map(\.name).min { distance(word, $0) < distance(word, $1) }
    let hint = near.flatMap { distance(word, $0) <= max(2, $0.count / 3) ? " Did you mean \($0)?" : nil } ?? ""
    fail("coconut: \(TeamTool.shellWord(word)) is not a command.\(hint) Run coconut help.", code: 64)
}

/// The flags and the arguments of a command. An unknown flag or a wrong number of arguments prints one line and exits
/// with 64, so a typo such as --wiat never runs the command without its flag.
func check(_ command: Command, _ words: [String]) -> (flags: Set<String>, arguments: [String]) {
    guard let allowed = command.flags else { return ([], words) }
    var flags = Set<String>(), arguments: [String] = []
    for word in words {
        if word.hasPrefix("-") {
            guard allowed.contains(word), flags.insert(word).inserted else {
                fail("coconut \(command.name): \(TeamTool.shellWord(word)) is not an option here. Run coconut help "
                     + "\(command.name).", code: 64)
            }
        } else {
            arguments.append(word)
        }
    }
    guard command.arguments.contains(arguments.count) else {
        fail("coconut \(command.name): too \(arguments.count > command.arguments.upperBound ? "many" : "few") arguments. "
             + "Run coconut help \(command.name).", code: 64)
    }
    return (flags, arguments)
}

/// Print a value as JSON. A value that cannot be written prints one line, not a crash.
func printJSON<Value: Encodable>(_ value: Value) {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
    do {
        print(String(decoding: try encoder.encode(value), as: UTF8.self))
    } catch {
        fail("Coconut could not write the answer as JSON: \(error.localizedDescription)")
    }
}

/// The full path of this tool, for a command that it prints, and its folder: Contents/Helpers in the bundle.
let executable = URL(fileURLWithPath: Bundle.main.executablePath ?? CommandLine.arguments[0]).resolvingSymlinksInPath().path
let helpers = URL(fileURLWithPath: executable).deletingLastPathComponent()
let install = Install.standard()
var mode = InstallMode.standard()

/// Before a step that can reach the harness (the service, an install), the store of the install decides too. When its data
/// folder has the mark of a team-only service, the command runs in team-only mode, also if the preference is lost. The
/// tool writes the preference again, except for a command that COCONUT_INSTALL_DIR points at another folder.
func takeModeFromFolder() {
    guard mode == .full, TeamFolderMark.isTeamOnly(install: install) else { return }
    mode = .team
    if (ProcessInfo.processInfo.environment["COCONUT_INSTALL_DIR"] ?? "").isEmpty {
        AppPreferences().set(InstallMode.team.preferenceValue, forKey: InstallMode.preferenceKey)
    }
}

/// Wait, then exit. launchd starts a login item again after each exit, also after a clean one: the service exits
/// with 0 when a bot asks for a restart. The wait keeps a login item that cannot start from a restart every few seconds.
func waitAndExit(_ message: String) -> Never {
    print(message)
    fflush(stdout)
    sleep(300)
    exit(0)
}

/// Replace this process with the program. The output goes to the log files of the service, as with the old LaunchAgents.
func run(_ launch: Launch) -> Never {
    for (log, descriptor) in [(launch.standardOutput, STDOUT_FILENO), (launch.standardError, STDERR_FILENO)] {
        guard let log else { continue }
        let path = log.path
        do {
            try FileManager.default.createDirectory(at: log.deletingLastPathComponent(), withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
        } catch {
            fail("Coconut could not create its log folder: \(error.localizedDescription)")
        }
        let file = open(path, O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard file >= 0, dup2(file, descriptor) >= 0 else { fail("Coconut could not open \(path).") }
        close(file)
    }
    guard chdir(launch.directory.path) == 0 else { fail("Coconut could not open \(launch.directory.path).") }
    let arguments = launch.arguments.map { strdup($0) } + [nil]
    let environment = launch.environment.map { strdup("\($0.key)=\($0.value)") } + [nil]
    execve(launch.executable.path, arguments, environment)
    fail("Coconut could not start \(launch.executable.path): \(String(cString: strerror(errno)))")
}

/// The version and the build of the app around this tool, read again each time: Sparkle can replace the app while the
/// tool runs.
func appInfo() -> (version: String, build: String) {
    // The tool lives in Contents/Helpers. Its app's Info.plist is in Contents.
    let info = NSDictionary(contentsOf: helpers.deletingLastPathComponent().appendingPathComponent("Info.plist"))
    return (info?["CFBundleShortVersionString"] as? String ?? "unknown", info?["CFBundleVersion"] as? String ?? "unknown")
}

func appVersion() -> String {
    let info = appInfo()
    return "\(info.version) (\(info.build))"
}

/// What `coconut update --json` prints: the outcome (up_to_date, installing, installed, failed, no_answer or timeout),
/// the version, the version before the check, and the message of a failure.
struct UpdateReport: Encodable {
    var outcome: String
    var version: String?
    var before: String
    var message: String?
}

/// Start the app around this tool in the background, or do nothing when it runs. The tool lives in Contents/Helpers of
/// the app, so it opens that app, also one that Launch Services does not know.
func openApp() {
    let open = Process()
    open.executableURL = URL(fileURLWithPath: "/usr/bin/open")
    open.arguments = ["-g", helpers.deletingLastPathComponent().deletingLastPathComponent().path]
    open.standardError = FileHandle.nullDevice
    try? open.run()
    open.waitUntilExit()
}

/// `coconut update`: ask the app to check now, wait for its result, and wait for the new version to serve. A failure
/// goes to standard error. With `json`, only the result is printed, as one JSON object on standard output.
func checkForUpdates(wait: Bool, json: Bool) -> Int32 {
    let preferences = UpdatePreferences()
    let start = Date()
    let before = appVersion()
    func finish(_ outcome: String, _ code: Int32, version: String? = nil, message: String? = nil, line: String) -> Int32 {
        if json {
            printJSON(UpdateReport(outcome: outcome, version: version, before: before, message: message))
        } else if code == 0 {
            print(line)
        } else {
            FileHandle.standardError.write(Data((line + "\n").utf8))
        }
        return code
    }
    preferences.requestCheck(at: start)
    DistributedNotificationCenter.default().postNotificationName(.init(UpdatePreferences.checkRequested), object: nil,
                                                                 userInfo: nil, deliverImmediately: true)
    // A running app gets the notification. A stopped app reads the request when `open` starts it.
    openApp()
    if !json {
        print("Checking for updates.")
        fflush(stdout)
    }
    guard let result = waitForResult(preferences, after: start, seconds: 300) else {
        return finish("no_answer", 1, line: "Coconut.app did not answer within five minutes. Run "
                      + "pkill -x Coconut, then coconut update again.")
    }
    switch result.outcome {
    case .upToDate:
        return finish("up_to_date", 0, version: before, line: "Coconut.app \(before) is up to date.")
    case .failed:
        return finish("failed", 1, message: result.message,
                      line: "The update check failed: \(result.message ?? "unknown error")")
    case .installed:
        return finish("installed", 0, version: result.version ?? before,
                      line: "Coconut.app \(result.version ?? before) is installed.")
    case .installing:
        // A bot turn that waits here would wait for itself: the service update waits for all running turns. So the
        // command returns now, unless a person asks to wait.
        let line = "Installing Coconut \(result.version ?? "") now. The app restarts. The service updates after its "
            + "running agent work finishes."
        guard wait else {
            return finish("installing", 0, version: result.version, line: line + "\nRun coconut status later. \"Last "
                          + "update result\" says \"installed\" when the service runs the new version.")
        }
        if !json {
            print(line)
            fflush(stdout)
        }
    }
    let deadline = Date().addingTimeInterval(1800)
    while Date() < deadline {
        sleep(5)
        guard let latest = preferences.lastResult, latest.time > result.time else { continue }
        switch latest.outcome {
        case .installed:
            return finish("installed", 0, version: latest.version ?? appVersion(),
                          line: "Coconut.app \(latest.version ?? appVersion()) runs, and the service has its source.")
        case .failed:
            return finish("failed", 1, message: latest.message,
                          line: "The update failed: \(latest.message ?? "unknown error")")
        case .upToDate, .installing:
            continue
        }
    }
    return finish("timeout", 1, line: "The update did not finish within 30 minutes. Run coconut status to see the last error.")
}

func waitForResult(_ preferences: UpdatePreferences, after start: Date, seconds: TimeInterval) -> UpdateResult? {
    let deadline = Date().addingTimeInterval(seconds)
    while Date() < deadline {
        if let result = preferences.lastResult, result.time >= start {
            return result
        }
        sleep(1)
    }
    return nil
}

func readStatus() -> Status {
    let semaphore = DispatchSemaphore(value: 0)
    var healthy = false
    // Detached: this top-level code runs on the main thread, which waits below.
    Task.detached {
        healthy = await StatusReader.checkHealth(url: mode.healthURL)
        semaphore.signal()
    }
    semaphore.wait()
    return StatusReader(install: install).read(healthy: healthy)
}

/// The teams of a team-only service (`GET /v1/team/status`).
func readTeamStatus() -> Result<TeamServiceStatus, TeamFailure> {
    let semaphore = DispatchSemaphore(value: 0)
    var result = Result<TeamServiceStatus, TeamFailure>.failure(.noAnswer)
    // Detached: this top-level code runs on the main thread, which waits below.
    Task.detached {
        result = await TeamServiceStatus.read(install: install)
        semaphore.signal()
    }
    semaphore.wait()
    return result
}

/// Send a new setup to the rendezvous box of the iPhone's code, then wait until that iPhone pairs. The lines are plain
/// progress for an agent that runs the command.
func pairPhone(code: PairingCode, launch: Launch) -> Never {
    let process = Process()
    process.executableURL = launch.executable
    process.arguments = Array(launch.arguments.dropFirst())
    process.environment = launch.environment
    process.currentDirectoryURL = launch.directory
    let output = Pipe()
    process.standardOutput = output
    do {
        try process.run()
    } catch {
        fail("Coconut could not start Python: \(error.localizedDescription)")
    }
    let setup = output.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    guard process.terminationStatus == 0,
          let fields = try? JSONSerialization.jsonObject(with: setup) as? [String: Any],
          let relay = (fields["relay"] as? String).flatMap(URL.init(string:)),
          let expires = fields["expires"] as? Double,
          let secret = fields["secret"] as? String else { exit(1) }
    print("Sending the setup to the iPhone.")
    fflush(stdout)
    let semaphore = DispatchSemaphore(value: 0)
    var failure: Error?
    // Detached: this top-level code runs on the main thread, which waits below.
    Task.detached {
        do { try await Rendezvous.send(relay: relay, code: code, setup: setup) } catch { failure = error }
        semaphore.signal()
    }
    semaphore.wait()
    if let failure { fail("\(failure)") }
    print("Waiting for the iPhone to pair.")
    fflush(stdout)
    // The service marks this setup's secret when its iPhone pairs. The service refuses the secret after the expiry, so a
    // few seconds more cover a pairing request that started just before it.
    while Date().timeIntervalSince1970 < expires + 5 {
        if pairingSecretUsed(install: install, secret: secret) == true {
            print("The iPhone is paired with this Mac.")
            exit(0)
        }
        sleep(1)
    }
    fail("The iPhone did not pair before the code expired. Make a new code on the iPhone, then try again.")
}

/// `coconut settings team-phones on|off` on a team-only Mac: the phones of the members of its teams
/// (backend/coconut/team_phones.py). On registers a relay route once (scripts/tunnel.py route), then writes the file of
/// the setting (TeamPhones). Off removes the file. The service reads the setting only when it starts, so the command
/// starts it again with launchd and waits until the new process serves the setting: its process.json says `phones`,
/// and with the phones on its relay sidecar child runs (backend/coconut/team_phone_relay.py). A failure exits with 1.
/// The login item must run the service of this installation (COCONUT_INSTALL_DIR), else nothing changes.
func setTeamPhones(_ on: Bool) -> Never {
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    takeModeFromFolder()
    guard mode == .team else { fail("coconut settings team-phones works only on a Mac that runs Coconut for a team only.") }
    let file = TeamPhones.file(install: install)
    let record = install.data.appendingPathComponent("process.json")
    let status = install.tunnel.appendingPathComponent("status.json")
    let running = pid(in: record).flatMap { alive($0) ? $0 : nil }
    let job = serviceJob()
    if let job, job != running {
        fail("The login item \(Agent.service.rawValue) runs the service of another installation of Coconut (process "
             + "\(job)). Coconut changed nothing.")
    }
    if job == nil, let running {
        fail("The service of this installation runs outside its login item (process \(running)). Stop it, then try "
             + "again. Coconut changed nothing.")
    }
    // The running service serves the setting already: a restart would only stop the turns of the agents. With the
    // phones on, that needs the relay route and a live sidecar of this data folder (its tunnel/status.json), as below.
    let served = jsonObject(at: record)?["phones"] as? Bool == on && FileManager.default.fileExists(atPath: file.path) == on
    if job != nil, served, !on || install.hasRelayRoute() && pid(in: status).map(alive) == true {
        print("The phones of the members are already \(on ? "on" : "off"). Coconut did not start the service again.")
        exit(0)
    }
    if on {
        var environment = commandEnvironment(loginPath: nil)
        guard let python = PythonLocator(environment: environment, mode: mode).locate() else { fail(noPython) }
        // tunnel.py uses the sidecar of this bundle, as in an update (Launch.update), and compiles no sidecar. It can
        // still build another helper, such as the helper of the notifications.
        environment["COCONUT_SIDECAR"] = helpers.appendingPathComponent("tunnel-sidecar").path
        let script = install.root.appendingPathComponent("scripts/tunnel.py").path
        guard wait(python, [script, "route", "--data-dir", install.data.path], environment: environment) == 0 else {
            fail("Coconut could not register a relay route. Check the network, then try again.")
        }
        guard FileManager.default.createFile(atPath: file.path, contents: Data(),
                                             attributes: [.posixPermissions: 0o600]) else {
            fail("Coconut could not write \(file.path).")
        }
    } else if FileManager.default.fileExists(atPath: file.path) {
        do {
            try FileManager.default.removeItem(at: file)
        } catch {
            fail("Coconut could not remove \(file.path): \(error.localizedDescription)")
        }
    }
    print("The phones of the members are \(on ? "on" : "off").")
    guard let job else {
        print("The service does not run now. It reads the setting when it starts.")
        exit(0)
    }
    guard drain(record: record) else {
        fail("The turns of the agents did not end, so Coconut did not start the service again. The setting takes "
             + "effect at the next start of the service. Run the command again later.")
    }
    let oldSidecar = pid(in: status).flatMap { alive($0) ? $0 : nil }
    let started = Date()
    // A team-only service stops its relay sidecar on SIGTERM (server.py), and launchd starts the service again.
    guard wait(URL(fileURLWithPath: "/bin/launchctl"),
               ["kickstart", "-k", "gui/\(getuid())/\(Agent.service.rawValue)"], quiet: true) == 0 else {
        fail("launchctl did not start the service again, so the running service (process \(job)) serves the phones as "
             + "before. Run the command again.")
    }
    let logs = install.logs.path
    var problem = "The service did not start again in 30 seconds. Look in \(logs)/error.log."
    for _ in 0..<30 {
        sleep(1)
        guard let now = serviceJob(), now != job, pid(in: record) == now,
              let served = jsonObject(at: record)?["phones"] as? Bool else { continue }
        guard served == on else {
            problem = "The service started again, but it \(on ? "does not serve" : "still serves") the phones."
            continue
        }
        if on {
            let state = jsonObject(at: status)
            guard let sidecar = pid(in: status), sidecar != oldSidecar, alive(sidecar),
                  let updated = (state?["updated"] as? String).flatMap({ ISO8601DateFormatter().date(from: $0) }),
                  updated >= started.addingTimeInterval(-1) else {
                problem = "The service started again, but its relay sidecar does not run. Look in \(logs)/service.log "
                    + "and \(logs)/tunnel-error.log."
                continue
            }
            print("Coconut started the service again. Its relay sidecar runs (\(state?["state"] as? String ?? "starting")).")
            print("Pair the phone of a member with coconut pair <code> <member> [<team>].")
        } else {
            if let oldSidecar, alive(oldSidecar) {
                problem = "The service started again, but the relay sidecar \(oldSidecar) still runs."
                continue
            }
            print("Coconut started the service again. It serves no phone, and no relay sidecar runs.")
        }
        exit(0)
    }
    fail(problem)
}

/// Before a restart, ask the service to let its running turns end, as an update does (scripts/host.py
/// drain_for_update), and wait until it says that none runs, at most `seconds`. Return whether it said so. A service
/// that does not say `drain` restarts at once, so it gives true. The request ends by itself, so a command that stops
/// early never leaves the service paused, and a drain that does not end takes its request back at once.
func drain(record: URL, seconds: Int = 600) -> Bool {
    guard jsonObject(at: record)?["drain"] as? Bool == true else { return true }
    let request = install.data.appendingPathComponent("drain-request")
    let drained = install.data.appendingPathComponent("drained")
    try? FileManager.default.removeItem(at: drained)
    let until = Date().timeIntervalSince1970 + Double(seconds + 60)
    guard (try? Data(String(until).utf8).write(to: request, options: .atomic)) != nil else { return false }
    print("Coconut waits until the running turns of the agents end.")
    var waited = 0
    while waited < seconds, !FileManager.default.fileExists(atPath: drained.path) {
        sleep(1)
        waited += 1
    }
    if FileManager.default.fileExists(atPath: drained.path) { return true }
    try? FileManager.default.removeItem(at: request)
    return false
}

/// The process ID of the login item of the service, or nil while it does not run.
func serviceJob() -> Int32? {
    let process = Process()
    let output = Pipe()
    process.executableURL = URL(fileURLWithPath: "/bin/launchctl")
    process.arguments = ["print", "gui/\(getuid())/\(Agent.service.rawValue)"]
    process.standardOutput = output
    process.standardError = FileHandle.nullDevice
    guard (try? process.run()) != nil else { return nil }
    let text = String(decoding: output.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
    process.waitUntilExit()
    guard process.terminationStatus == 0 else { return nil }
    return text.split(separator: "\n").lazy.compactMap { line -> Int32? in
        let parts = line.split(separator: "=").map { $0.trimmingCharacters(in: .whitespaces) }
        return parts.count == 2 && parts[0] == "pid" ? Int32(parts[1]) : nil
    }.first
}

func jsonObject(at url: URL) -> [String: Any]? {
    guard let data = try? Data(contentsOf: url) else { return nil }
    return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
}

/// The `pid` of a JSON file of a process: process.json of the service, status.json of the sidecar.
func pid(in url: URL) -> Int32? { (jsonObject(at: url)?["pid"] as? NSNumber)?.int32Value }

func alive(_ pid: Int32) -> Bool { pid > 0 && (kill(pid, 0) == 0 || errno == EPERM) }

/// Run a program, wait for it, and return its exit status, or -1 when it did not start. Its output goes to the terminal,
/// or nowhere when `quiet`.
func wait(_ executable: URL, _ arguments: [String], environment: [String: String]? = nil, quiet: Bool = false) -> Int32 {
    let process = Process()
    process.executableURL = executable
    process.arguments = arguments
    if let environment { process.environment = environment }
    if quiet {
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
    }
    do {
        try process.run()
    } catch {
        return -1
    }
    process.waitUntilExit()
    return process.terminationStatus
}

/// The invite link from standard input. A terminal does not show it.
@Sendable func readInviteLink() -> String? {
    guard isatty(STDIN_FILENO) == 1 else {
        return String(decoding: FileHandle.standardInput.readDataToEndOfFile(), as: UTF8.self)
    }
    var buffer = [CChar](repeating: 0, count: 8192)
    guard readpassphrase("Invite link: ", &buffer, buffer.count, RPP_REQUIRE_TTY) != nil else { return nil }
    defer { memset_s(&buffer, buffer.count, 0, buffer.count) }
    return String(cString: buffer)
}

/// Run a command of the service and print its output: status 0 to standard output, any other to standard error.
func serve(_ work: @escaping @Sendable () async -> TeamOutput) -> Never {
    let semaphore = DispatchSemaphore(value: 0)
    var output = TeamOutput(lines: [])
    // Detached: this top-level code runs on the main thread, which waits below.
    Task.detached {
        output = await work()
        semaphore.signal()
    }
    semaphore.wait()
    guard output.status == 0 else { fail(output.lines.joined(separator: "\n"), code: output.status) }
    output.lines.forEach { print($0) }
    exit(0)
}

/// `coconut team`: see TeamTool in CoconutKit.
func team(_ arguments: [String]) -> Never {
    let command: TeamCommand
    do {
        command = try TeamCommand.parse(arguments)
    } catch let failure as TeamFailure {
        fail(failure.lines.joined(separator: "\n"), code: failure.status)
    } catch {
        fail(TeamFailure.usage.lines.joined(separator: "\n"), code: 64)
    }
    if let arguments = command.chatArguments {
        // The change of an agent folder runs in Python (scripts/team_chat.py). It refuses on a Mac with a person.
        guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
        takeModeFromFolder()
        let environment = commandEnvironment(loginPath: LoginEnvironment.loginPath())
        guard let python = PythonLocator(environment: environment, mode: mode).locate() else { fail(noPython) }
        run(.teamChat(install: install, python: python, environment: environment, arguments: arguments))
    }
    let tool = TeamTool(transport: BridgeTransport(install: install, timeout: command.timeout), readLink: readInviteLink)
    serve { await tool.run(command) }
}

/// `coconut agent`: see AgentTool in CoconutKit.
func agent(_ arguments: [String]) -> Never {
    let command: AgentCommand
    do {
        command = try AgentCommand.parse(arguments)
    } catch {
        fail(AgentCommand.usage, code: 64)
    }
    // A delete waits for the lock of the service, which a busy Mac holds for some seconds at a time.
    let tool = AgentTool(transport: BridgeTransport(install: install, timeout: 60), tool: executable)
    serve { await tool.run(command) }
}

/// The environment of a command that starts Python. A team-only Mac takes no saved agent settings.
func commandEnvironment(loginPath: String?) -> [String: String] {
    LoginEnvironment.make(base: ProcessInfo.processInfo.environment, loginPath: loginPath,
                          saved: mode == .team ? [:] : LoginEnvironment.savedSettings())
}

/// What the tool says when it finds no Python. A team-only Mac takes no Python of the harness.
var noPython: String { PythonLocator.missingLine(mode: mode) }

let words = Array(CommandLine.arguments.dropFirst())
let name = words.first ?? ""
var rest = Array(words.dropFirst())
// `--of <member ID>` of `pair` is the one option with a value: the member with a Mac that a new phone is linked to.
var linkedTo: [String] = []
if name == "pair", let index = rest.firstIndex(of: "--of") {
    guard index + 1 < rest.count else { fail("coconut pair: give a member ID after --of.", code: 64) }
    linkedTo = ["--of", rest[index + 1]]
    rest.removeSubrange(index...index + 1)
}
if ["", "-h", "--help"].contains(name) {
    print(usage)
    exit(0)
}
guard let command = commands.first(where: { $0.name == name }) else { unknownCommand(name) }
// The words after -- belong to the command that `confine` runs.
if rest.prefix(while: { $0 != "--" }).contains(where: { $0 == "--help" || $0 == "-h" }) {
    print("Usage:\n\(command.text)\n\nExample: \(command.example)")
    exit(0)
}
let (flags, arguments) = check(command, rest)
// The rule of a team-only Mac for `pair` needs the mode of the folder, also without COCONUT_MODE.
if name == "pair" {
    takeModeFromFolder()
}
if let line = TeamOnlyRefusal.line(words, mode: mode, phones: TeamPhones.isOn(install: install)) {
    fail(line)
}
switch name {
case "help":
    guard let wanted = arguments.first else {
        print(usage)
        exit(0)
    }
    guard let command = commands.first(where: { $0.name == wanted }) else { unknownCommand(wanted) }
    print("Usage:\n\(command.text)\n\nExample: \(command.example)")
case "service":
    // An update replaces the source now. launchd started this tool again after the update stopped the service.
    while install.isHeld() {
        sleep(2)
    }
    guard install.isInstalled() else { waitAndExit("Coconut is not installed in \(install.root.path).") }
    takeModeFromFolder()
    let environment = commandEnvironment(loginPath: LoginEnvironment.loginPath())
    guard let python = PythonLocator(environment: environment, mode: mode).locate() else { waitAndExit(noPython) }
    run(.service(install: install, python: python, environment: environment,
                 teamHelper: helpers.appendingPathComponent("team-helper"), mode: mode,
                 sidecar: helpers.appendingPathComponent("tunnel-sidecar")))
case "sidecar":
    guard install.hasRelayRoute() else { waitAndExit("This Mac has no relay route yet. Pair an iPhone first.") }
    run(.sidecar(install: install, binary: helpers.appendingPathComponent("tunnel-sidecar"),
                 environment: ProcessInfo.processInfo.environment))
case "pair":
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    // A member name pairs the phone of a member of a team, only on a team-only Mac (TeamOnlyRefusal for the phones).
    guard arguments.count < 2 || mode == .team else {
        fail("coconut pair: a member name works only on a Mac that runs Coconut for a team only.", code: 64)
    }
    let environment = commandEnvironment(loginPath: nil)
    guard let python = PythonLocator(environment: environment, mode: mode).locate() else {
        fail("Coconut found no Python 3.11 or later.")
    }
    guard let word = arguments.first else { run(.pairingLink(install: install, python: python, environment: environment)) }
    guard let code = PairingCode(word) else {
        fail("This is not a Coconut pairing code. Copy the message from the iPhone again.")
    }
    guard linkedTo.isEmpty || arguments.count >= 2 else {
        fail("coconut pair: --of works only with a member.", code: 64)
    }
    pairPhone(code: code, launch: .pairingSetup(install: install, python: python, environment: environment,
                                                member: linkedTo + Array(arguments.dropFirst())))
case "install-source":
    let resources = helpers.deletingLastPathComponent().appendingPathComponent("Resources")
    guard let source = BundledSource(resources: resources) else { fail("This app has no Coconut source.") }
    guard let directory = install.relativePath() else {
        fail("The install folder \(install.root.path) must be inside your home folder.")
    }
    if install.isCheckout() {
        print("\(install.root.path) is a Git checkout. Update its source with git pull.")
        exit(flags.contains("--if-needed") ? 0 : 1)
    }
    if flags.contains("--if-needed") && !source.isNewer(than: install) {
        print("Coconut is up to date.")
        exit(0)
    }
    takeModeFromFolder()
    if let line = TeamOnlyRefusal.line(words, mode: mode) { fail(line) }
    let environment = commandEnvironment(loginPath: LoginEnvironment.loginPath())
    guard let python = PythonLocator(environment: environment, mode: mode).locate() else { fail(noPython) }
    let launch = Launch.update(install: install, source: source, directory: directory, python: python,
                               sidecar: helpers.appendingPathComponent("tunnel-sidecar"),
                               teamHelper: helpers.appendingPathComponent("team-helper"), environment: environment,
                               setUp: flags.contains("--set-up"), mode: mode)
    let process = Process()
    process.executableURL = launch.executable
    process.arguments = Array(launch.arguments.dropFirst())
    process.environment = launch.environment
    process.currentDirectoryURL = launch.directory
    do {
        process.standardInput = try FileHandle(forReadingFrom: source.package)
        try process.run()
    } catch {
        fail("Coconut could not start its update: \(error.localizedDescription)")
    }
    process.waitUntilExit()
    exit(process.terminationStatus)
case "migrate":
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    let environment = LoginEnvironment.make(base: ProcessInfo.processInfo.environment, loginPath: nil)
    guard let python = PythonLocator(environment: environment).locate() else {
        fail("Coconut found no Python 3.11 or later.")
    }
    // Only the running app registers the login items that replace the earlier LaunchAgents.
    openApp()
    let migrate = Launch.migrate(install: install, python: python, environment: environment)
    let process = Process()
    process.executableURL = migrate.executable
    process.arguments = Array(migrate.arguments.dropFirst())
    process.environment = migrate.environment
    process.currentDirectoryURL = migrate.directory
    do { try process.run() } catch { fail("Coconut could not start Python: \(error.localizedDescription)") }
    process.waitUntilExit()
    guard process.terminationStatus == 0 else { exit(process.terminationStatus) }
    print("Waiting for the login items of Coconut.app to start the service.")
    for _ in 0..<30 where readStatus().service != .running { sleep(2) }
    guard readStatus().service == .running else {
        fail("The service did not start within one minute. If Coconut waits for approval, allow it in System Settings "
             + "> General > Login Items. Then run: coconut status")
    }
    print("The service runs from the login items of Coconut.app.")
case "status" where mode == .team:
    let status = readStatus()
    // A stopped service has no listener to ask.
    let team = status.service == .stopped || status.service == .notInstalled ? .failure(.noAnswer) : readTeamStatus()
    if flags.contains("--json") {
        do {
            print(try TeamOnlyReport(status: status, team: team).json())
        } catch {
            fail("Coconut could not write the answer as JSON: \(error.localizedDescription)")
        }
    } else {
        StatusText.teamLines(version: appVersion(), preferences: UpdatePreferences(), status: status, team: team)
            .forEach { print($0) }
    }
case "status":
    if flags.contains("--json") {
        printJSON(readStatus())
    } else {
        StatusText.lines(version: appVersion(), preferences: UpdatePreferences(), status: readStatus()).forEach { print($0) }
    }
case "update":
    exit(checkForUpdates(wait: flags.contains("--wait"), json: flags.contains("--json")))
case "team":
    team(rest)
case "agent":
    agent(rest)
case "usage":
    let run: UsageRun
    do {
        run = try UsageRun.parse(rest)
    } catch let failure as TeamFailure {
        fail(failure.lines.joined(separator: "\n"), code: failure.status)
    } catch {
        fail(UsageRun.usage, code: 64)
    }
    let tool = AgentTool(transport: BridgeTransport(install: install, timeout: 60), tool: executable)
    serve { await tool.record(run) }
case "page":
    let run: PageRun
    do {
        run = try PageRun.parse(rest)
    } catch {
        fail(PageRun.usage, code: 64)
    }
    let tool = AgentTool(transport: BridgeTransport(install: install, timeout: 60), tool: executable)
    serve { await tool.page(run) }
case "settings":
    let preferences = UpdatePreferences()
    switch (arguments.first, arguments.dropFirst().first) {
    case (nil, nil):
        break
    case ("automatic-updates"?, let value?) where value == "on" || value == "off":
        preferences.setAutomaticUpdates(value == "on")
    case ("team-phones"?, let value?) where value == "on" || value == "off":
        setTeamPhones(value == "on")
    default:
        fail("coconut settings: the form is coconut settings automatic-updates on|off, or team-phones on|off. Run "
             + "coconut help settings.", code: 64)
    }
    DistributedNotificationCenter.default().postNotificationName(.init(UpdatePreferences.settingsChanged), object: nil,
                                                                 userInfo: nil, deliverImmediately: true)
    if flags.contains("--json") {
        printJSON(["automatic_updates": preferences.automaticUpdates])
    } else {
        print("Automatic updates: \(preferences.automaticUpdates ? "on" : "off")")
    }
case "harness":
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    takeModeFromFolder()
    if let line = TeamOnlyRefusal.line(words, mode: mode) { fail(line) }
    // The login PATH and the saved agent settings, as for the service, so the check of a harness finds its command.
    let environment = commandEnvironment(loginPath: LoginEnvironment.loginPath())
    guard let python = PythonLocator(environment: environment, mode: mode).locate() else { fail(noPython) }
    run(.harness(install: install, python: python, environment: environment, arguments: rest))
case "phones":
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    takeModeFromFolder()
    guard mode == .team else { fail("coconut phones works only on a Mac that runs Coconut for a team only.") }
    guard arguments.isEmpty || (arguments.count == 2 && arguments[0] == "remove") else {
        fail("coconut phones: the form is coconut phones, or coconut phones remove <ID>.", code: 64)
    }
    let environment = commandEnvironment(loginPath: nil)
    guard let python = PythonLocator(environment: environment, mode: mode).locate() else { fail(noPython) }
    run(.phones(install: install, python: python, environment: environment,
                arguments: arguments + (flags.contains("--json") ? ["--json"] : [])))
case "confine":
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    takeModeFromFolder()
    guard let python = PythonLocator(environment: commandEnvironment(loginPath: nil), mode: mode).locate() else {
        fail(noPython)
    }
    // The run keeps the environment of its starter, not the login environment of the service.
    run(.confine(install: install, python: python, environment: ProcessInfo.processInfo.environment,
                 bundle: helpers.deletingLastPathComponent().deletingLastPathComponent(), arguments: rest))
case "version":
    let info = appInfo()
    if flags.contains("--json") {
        printJSON(["version": info.version, "build": info.build])
    } else {
        print(appVersion())
    }
default:
    unknownCommand(name)
}
