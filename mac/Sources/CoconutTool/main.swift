// The `coconut` tool in Coconut.app/Contents/Helpers. The login item runs `service`. A person or an agent runs `pair`,
// `status` and `team`. A word that is not a command, an unknown flag or a wrong number of arguments prints one line and
// exits with 64.
import CoconutKit
import Foundation

/// One command of the tool: its forms and what it does, one example, and the words that it takes. `flags` nil means
/// that the command reads its own words (team, usage, page, confine).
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
                    service, the relay, the agents and each team. --json prints the service state as JSON.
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
                    Let the phones of the members of the teams of this Mac pair with coconut pair <code> <member>,
                    or stop them. The service starts again, and with the phones on it runs the relay sidecar. The
                    command waits for that, and exits with 1 when it fails.
        """, example: "coconut settings automatic-updates on", flags: ["--json"], arguments: 0...2),
    Command(name: "pair", text: """
          pair <code> <member> [<team>] [--of <member ID>] [--another]
                    With the phones of the members on: pair the phone that shows this code for this member of a
                    team. <team> names the team when the Mac has more than one. The member then writes to the agents
                    of this Mac in a private chat. A new name makes a new member. For one more device of a member, a
                    second phone or a tablet, add --another: the device shares the chat of that member. Or give the
                    member ID (coconut phones) as <member>. --of with the member ID of a member of the team with a
                    Mac links a new member to that person: the phone is that person in the list of the space, in
                    place of a second member.
        """, example: "coconut pair <the code on the phone> <member>", arguments: 2...3),
    Command(name: "pair-link", text: """
          pair-link <member> [<team>] [--of <member ID>] [--another] [--json]
                    With the phones of the members on: make a one-time pairing link for a phone of this member,
                    and show it as a QR code. The camera of the phone reads the code and opens Coconut, which
                    pairs. Prints the link, the code, the path of a PNG of the code and the expiry, then waits
                    until the phone pairs. The link works once, for ten minutes: give it only to that member.
                    <member>, <team>, --of and --another are as in pair. --json prints the link, the PNG path and
                    the expiry as JSON and does not wait.
        """, example: "coconut pair-link <member>", flags: ["--json"], arguments: 1...2),
    Command(name: "phones", text: """
          phones [--json]
                    Print each phone member of the teams of this Mac, with the member ID and the ID of each phone.
          phones remove <phone ID or member ID> [--json]
                    Remove one phone, or a member with all of its phones. The phone says at once that it is no
                    longer paired, also after team-phones goes off and on. The chat of a removed member stays.
        """, example: "coconut phones remove <member ID>", flags: ["--json"], arguments: 0...2),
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
                    --audience team --file <path or -> [--json]
                    For an agent that Coconut does not run: save a page of the Library for the agent of this agent
                    folder. --file - reads the content from standard input. The same key replaces the page. A save
                    that changes nothing writes nothing. The service needs --audience team.
          page read --home <agent folder> [--key <key>]
                    Print the page of the key, with its content and its audience, as JSON. Without --key, print the
                    list of the pages. The service of today refuses it outside a turn.
          page delete --home <agent folder> --key <key> [--json]
                    Delete the page of the key with all its versions. A key with no page changes nothing.
        """, example: "coconut page save --home \"$HOME/agents/care\" --key spend --title Spend --audience team --file spend.md",
            flags: nil),
    Command(name: "team", text: """
          team [--json]
                    Print the teams of this Mac: the name, the state, the admin, the members, the agents and the sync
                    error. --json prints the answer of the service as JSON.
          team create <name> [--member-name <text>]
                    Make a space. This Mac is its admin. --member-name is your name in the member list.
          team join [--name <text>]
                    Join a team with the invite link on standard input. The link is a secret: pipe it to the command.
                    --name is the name of this Mac in the member list.
          team new-agent <name> [--home <path>]
                    Declare an agent for the agent folder that it stands for. Without --home, the service takes its
                    own agent folder.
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
                    Let the agent answer each member of its teams who names it in the team chat. Without --confirm, print each change in the agent folder of the agent and change
                    nothing. With --confirm, make the changes. Then restart the agent runner of the agent yourself.
          team disconnect-chat <agent>
                    Take away what connect-chat added. Then restart the agent runner of the agent yourself.
        """, example: "printf '%s\\n' '<the invite link>' | coconut team join", flags: nil),
    Command(name: "setup", text: """
          setup [--json] [--github]
                    Print where the set-up of this Mac stands, one fact on each line: Python, the install, the
                    service, the space, the agent, its chat, the phones, the paired phones and Claude Code. On a
                    Mac with an agent, then the end of the set-up: the agent folder, the skills, the model, GitHub
                    and the guide that does them. A line that needs an action says what to run. The last line
                    names the next step: install, space, joining, phone or none. --json prints the same facts as
                    JSON: "key" says only whether the key of the model is there. --github also asks gh who is signed in. When the service does not answer,
                    the space and the agent are "unknown", the next step is unknown, and the command exits with 1.
          setup space [--you <your name>] [--space <name>] [--agent <name>] [--folder <path>]
                    Make a space of your own, declare its agent for its folder, add the agent to the space and
                    connect its chat, as the setup window of Coconut.app does. Without an option, the names are the
                    name of your account, "<first name>'s space" and "Coconut", and the folder is
                    ~/Coconut Spaces/<space>. A second run is safe: it uses again only an active space with this
                    name that this Mac made, and only the agent of this folder. It never changes a space of
                    another person, and it leaves the chat of an agent that was there as it is.
        """, example: "coconut setup space --you \"Ada Lovelace\"", flags: nil),
    Command(name: "skills", text: """
          skills list [--folder <agent folder>] [--json]
                    Print each skill that this Coconut ships, and whether the agent folder has it.
          skills install [--folder <agent folder>] [--json]
                    Copy the skills that this Coconut ships into <agent folder>/skills. A skill that is not there
                    is copied. A copy that nobody changed is updated. A copy that a person changed is kept. A
                    second run changes nothing. Without --folder, the folder is that of the agent of this Mac.
        """, example: "coconut skills install", flags: nil),
    Command(name: "agent", text: """
          agent status [--json]
                    Print the harness that runs the agents of this Mac, and for each harness whether it is on this
                    Mac and signed in.
          agent folder
                    Write the starter file that says who the agent is into the folder of the agent of this Mac,
                    when that file is not there. It never changes a file that is there.
          agent key [--stdin]
                    Keep the key of a model for the harness, in a file that only you can read. In a terminal, the
                    command asks for the key and does not show it. --stdin reads it from standard input: pipe it,
                    and never give a key as an argument. No output has the key.
          agent key --remove
                    Remove that key.
          agent use <harness>|off
                    Choose the harness that runs the agents of this Mac, or turn the runner off. When the login
                    item runs the service, the command waits for the running turns and starts the service again.
          agent use <harness> --take-over, agent key --stdin --take-over
                    On a Mac where a program of your own answers for an agent, use and key change nothing and
                    say so. --take-over hands that agent to the runner of Coconut: stop your program first.
        """, example: "pbpaste | coconut agent key --stdin", flags: nil),
    Command(name: "github", text: """
          github status [--folder <agent folder>] [--json]
                    Print whether gh is on this Mac, the account that it is signed in as, and the repository of
                    the work of the space. Coconut signs nobody in: run gh auth login yourself.
          github use <owner>/<name> [--folder <agent folder>]
                    Write the repository of the work of the space into github.json of the agent folder, where
                    the agent reads it. --folder can name only the folder of the agent of this Mac.
        """, example: "coconut github use ada/engine", flags: nil),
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
          install-source [--if-needed]
                    Install the Coconut source that this app carries. --if-needed skips an install that is current.
                    The app runs this after each update.
        """, example: "coconut install-source --if-needed", flags: ["--if-needed"], appOnly: true),
    Command(name: "service", text: """
          service   Run the Coconut service. The login item uses this command.
        """, example: "coconut service", appOnly: true),
]

let usage = """
    Usage: coconut <command>. Run coconut help <command> to see one command.

    \(commands.filter { !$0.appOnly }.map(\.text).joined(separator: "\n"))

    For the app only:
    \(commands.filter(\.appOnly).map(\.text).joined(separator: "\n"))

    Coconut.app has one window, for the set-up: open the app to see it. Coconut.app --set-up sets up Coconut without
    a click. The install script opens the app with it. Coconut keeps the teams of this Mac and the pages of its
    agents, and touches nothing of the harness until coconut team connect-chat --confirm or coconut setup space.
    Coconut.app --remove removes the install. See docs/install-and-update.md.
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
        healthy = await StatusReader.checkHealth(url: StatusReader.healthURL(install: install))
        semaphore.signal()
    }
    semaphore.wait()
    return StatusReader(install: install).read(healthy: healthy)
}

/// The teams of the service (`GET /v1/team/status`).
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

/// What `coconut pair-link --json` prints.
struct PairLinkReport: Encodable {
    let link: String
    let png: String?
    let expires: Int
}

/// Make a pairing link, show it as a QR code, and wait until a phone pairs with it. The camera of the phone opens
/// Coconut with the link. The lines are plain progress for an agent that runs the command.
func pairLink(launch: Launch, json: Bool) -> Never {
    let made: PairLink
    do {
        made = try PairLink.make(launch: launch)
    } catch PairLink.Failure.start(let message) {
        fail("Coconut could not start Python: \(message)")
    } catch {
        // Python printed the reason.
        exit(1)
    }
    let link = made.link, expires = made.expires
    let code = made.code
    // The PNG is for a chat or a page that shows pictures. Only this user reads it: the link in it pairs a phone.
    let png = made.savePNG(code)
    if json {
        printJSON(PairLinkReport(link: link, png: png, expires: Int(expires)))
        exit(0)
    }
    if let code {
        print(code.terminal())
        print("Point the camera of the phone at the code. It opens Coconut, which pairs.")
    }
    print("Link: \(link)")
    if let png { print("PNG of the code: \(png)") }
    let minutes = max(1, Int((expires - Date().timeIntervalSince1970) / 60))
    print("The link works once, for \(minutes) minutes. Waiting for the phone to pair.")
    fflush(stdout)
    while !made.isOver() {
        if made.isUsed(install: install) {
            print("The phone is paired with this Mac.")
            exit(0)
        }
        sleep(1)
    }
    fail("No phone paired before the link expired. Run coconut pair-link again.")
}

/// Send a new setup to the rendezvous box of the iPhone's code, then wait until that iPhone pairs. The lines are plain
/// progress for an agent that runs the command.
func pairPhone(code: PairingCode, launch: Launch) -> Never {
    // Before Python writes the ticket of the phone: a preview pairs only over a route on a relay on this Mac.
    if PreviewRequest.isMarked(install) { previewRelay(PreviewRequest.storedRelay(install)) }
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
    previewRelay(relay.absoluteString)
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

/// `coconut settings team-phones on|off`: see TeamPhones.set in CoconutKit. A failure exits with 1.
func setTeamPhones(_ on: Bool) -> Never {
    do {
        try TeamPhones.set(on, install: install, helpers: helpers) { print($0) }
    } catch {
        fail("\(error)")
    }
    exit(0)
}

/// The rule of PreviewRequest.checkRelay, before a command contacts a relay. A failure exits with 1.
func previewRelay(_ relay: String?) {
    do {
        try PreviewRequest.checkRelay(install: install, relay: relay)
    } catch {
        fail((error as? TeamFailure)?.lines.first ?? PreviewRequest.relayRefusal)
    }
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
        // The change of an agent folder runs in Python (scripts/team_chat.py).
        guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
        let environment = commandEnvironment(loginPath: LoginEnvironment.loginPath())
        guard let python = PythonLocator(environment: environment).locate() else { fail(noPython) }
        run(.teamChat(install: install, python: python, environment: environment, arguments: arguments))
    }
    if case .create(_, _, let relay) = command { previewRelay(relay) }
    if case .join = command, PreviewRequest.isMarked(install) {
        // The link names its relay, and the tool cannot hold it to this Mac.
        fail("This folder is a preview. A preview does not join a space with an invite link.")
    }
    let tool = TeamTool(transport: BridgeTransport(install: install, timeout: command.timeout), readLink: readInviteLink)
    serve { await tool.run(command) }
}

/// The environment of a command that starts Python.
/// The variables of a preview (COCONUT_PREVIEW and the two ports) stay only for a folder that a preview made.
func commandEnvironment(loginPath: String?) -> [String: String] {
    let base = ProcessInfo.processInfo.environment
    return PreviewRequest.environment(LoginEnvironment.make(base: base, loginPath: loginPath), base: base, install: install)
}

/// What the tool says when it finds no Python.
let noPython = PythonLocator.missingLine

/// Read the set-up of this Mac. `account` asks gh who is signed in, which asks GitHub.
func readSetup(account: Bool) -> SetupStatus {
    let python = PythonLocator(environment: commandEnvironment(loginPath: nil)).locate()
    let loginPath = LoginEnvironment.loginPath()
    let claude = ClaudeCode.locate(loginPath: loginPath)
    let environment = commandEnvironment(loginPath: loginPath)
    let github = account ? GitHubFacts.account(loginPath: loginPath, environment: environment) : GitHubFacts()
    let semaphore = DispatchSemaphore(value: 0)
    var status: SetupStatus?
    // Detached: this top-level code runs on the main thread, which waits below.
    Task.detached {
        status = await SetupStatus.read(install: install, python: python, claudeCode: claude, github: github,
                                        environment: environment)
        semaphore.signal()
    }
    semaphore.wait()
    guard let status else { fail("Coconut could not read the set-up.") }
    return status
}

/// The words of `skills`, `agent` and `github`. A wrong word prints the forms of the command and exits with 64.
func finishWords(_ command: Command, _ words: [String], options: Set<String> = [], flags: Set<String> = []) -> FinishWords {
    do {
        return try FinishWords.parse(words, options: options, flags: flags,
                                     usage: "This is not a form of coconut \(command.name). Run coconut help \(command.name).")
    } catch let failure as TeamFailure {
        fail(failure.lines.joined(separator: "\n"), code: failure.status)
    } catch {
        fail("Run coconut help \(command.name).", code: 64)
    }
}

/// The agent folder of a command: `--folder`, else the folder of the agent of this Mac, which the service names.
func agentFolder(_ option: String?, canGive: Bool = true) -> URL {
    if let option {
        return URL(fileURLWithPath: NSString(string: option).expandingTildeInPath).standardizedFileURL
    }
    let status = readSetup(account: false)
    if let unread = status.unread {
        fail("Coconut could not read the agent of this Mac: \(unread)" + (canGive ? " Give --folder." : ""))
    }
    guard let folder = status.agentFolder else {
        fail("This Mac has no agent yet. Run coconut setup space first"
             + (canGive ? ", or give --folder <agent folder>." : "."))
    }
    return URL(fileURLWithPath: folder, isDirectory: true)
}

/// Run a command of the runner in Python, in place of this tool.
func runner(_ arguments: [String]) -> Never {
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    let environment = commandEnvironment(loginPath: LoginEnvironment.loginPath())
    guard let python = PythonLocator(environment: environment).locate() else { fail(noPython) }
    run(.runner(install: install, python: python, environment: environment, arguments: arguments))
}

let words = Array(CommandLine.arguments.dropFirst())
let name = words.first ?? ""
var rest = Array(words.dropFirst())
// `--of <member ID>` of `pair` and `pair-link` is the one option with a value: the member with a Mac that a new phone is linked to.
var linkedTo: [String] = []
if ["pair", "pair-link"].contains(name), let index = rest.firstIndex(of: "--of") {
    guard index + 1 < rest.count else { fail("coconut \(name): give a member ID after --of.", code: 64) }
    linkedTo = ["--of", rest[index + 1]]
    rest.removeSubrange(index...index + 1)
}
// `--another` of `pair` and `pair-link`: one more device of a member who pairs a phone of this Mac already.
var another: [String] = []
if ["pair", "pair-link"].contains(name), let index = rest.firstIndex(of: "--another") {
    another = ["--another"]
    rest.remove(at: index)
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
    let environment = commandEnvironment(loginPath: LoginEnvironment.loginPath())
    guard let python = PythonLocator(environment: environment).locate() else { waitAndExit(noPython) }
    run(.service(install: install, python: python, environment: environment,
                 teamHelper: helpers.appendingPathComponent("team-helper"),
                 sidecar: helpers.appendingPathComponent("tunnel-sidecar")))
case "pair":
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    guard TeamPhones.isOn(install: install) else {
        fail("The phones of the members are off on this Mac. Run coconut settings team-phones on.")
    }
    let environment = commandEnvironment(loginPath: nil)
    guard let python = PythonLocator(environment: environment).locate() else { fail(noPython) }
    guard let code = PairingCode(arguments[0]) else {
        fail("This is not a Coconut pairing code. Copy the message from the phone again.")
    }
    pairPhone(code: code, launch: .pairingSetup(install: install, python: python, environment: environment,
                                                member: linkedTo + Array(arguments.dropFirst()) + another))
case "pair-link":
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    guard TeamPhones.isOn(install: install) else {
        fail("The phones of the members are off on this Mac. Run coconut settings team-phones on.")
    }
    let environment = commandEnvironment(loginPath: nil)
    guard let python = PythonLocator(environment: environment).locate() else { fail(noPython) }
    pairLink(launch: .pairingSetup(install: install, python: python, environment: environment,
                                   member: linkedTo + arguments + another, link: true),
             json: flags.contains("--json"))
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
    let environment = commandEnvironment(loginPath: LoginEnvironment.loginPath())
    guard let python = PythonLocator(environment: environment).locate() else { fail(noPython) }
    let launch = Launch.update(install: install, source: source, directory: directory, python: python,
                               sidecar: helpers.appendingPathComponent("tunnel-sidecar"),
                               teamHelper: helpers.appendingPathComponent("team-helper"), environment: environment)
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
case "status":
    let status = readStatus()
    // A stopped service has no listener to ask.
    let team = status.service == .stopped || status.service == .notInstalled ? .failure(.noAnswer) : readTeamStatus()
    if flags.contains("--json") {
        do {
            print(try StatusReport(status: status, team: team).json())
        } catch {
            fail("Coconut could not write the answer as JSON: \(error.localizedDescription)")
        }
    } else {
        StatusText.lines(version: appVersion(), preferences: UpdatePreferences(), status: status, team: team)
            .forEach { print($0) }
    }
case "setup":
    let command: SetupCommand
    do {
        command = try SetupCommand.parse(rest)
    } catch let failure as TeamFailure {
        fail(failure.lines.joined(separator: "\n"), code: failure.status)
    } catch {
        fail(SetupCommand.usage, code: 64)
    }
    switch command {
    case .show(let json, let github):
        let status = readSetup(account: github)
        if json {
            printJSON(status)
        } else {
            status.lines(app: helpers.deletingLastPathComponent().deletingLastPathComponent().path).forEach { print($0) }
        }
        if let unread = status.unread {
            // Not "no space": the service did not say. An agent must not start a set-up on this answer.
            fail("Coconut could not read the space and the agent: \(unread)")
        }
    case .space(let you, let space, let agent, let folder, let relay):
        var names = SpaceSetup.Names.suggested(fullName: NSFullUserName())
        if let you { names.you = you }
        if let space {
            names.space = space
            names.folder = SpaceSetup.Names.folder(space: space)
        }
        if let agent { names.agent = agent }
        if let folder {
            names.folder = URL(fileURLWithPath: NSString(string: folder).expandingTildeInPath).standardizedFileURL.path
        }
        previewRelay(relay)
        let transport = BridgeTransport(install: install, timeout: 180)
        let chosen = names
        serve {
            do {
                return TeamOutput(lines: try await SpaceSetup.run(chosen, transport: transport, relay: relay).lines)
            } catch let failure as TeamFailure {
                return TeamOutput(lines: failure.lines, status: failure.status)
            } catch {
                return TeamOutput(lines: ["The Coconut service gave an answer that this tool cannot read. Run coconut "
                                          + "update, then try again."], status: 1)
            }
        }
    }
case "skills":
    let words = finishWords(command, rest, options: ["--folder"], flags: ["--json"])
    guard words.positional == ["list"] || words.positional == ["install"] else {
        fail("coconut skills: the forms are coconut skills list and coconut skills install.", code: 64)
    }
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    let folder = agentFolder(words.options["--folder"])
    let items: [Skills.Item]
    if words.positional == ["list"] {
        items = Skills.list(install: install, folder: folder)
    } else {
        do {
            items = try Skills.install(install: install, folder: folder)
        } catch let failure as TeamFailure {
            fail(failure.lines.joined(separator: "\n"), code: failure.status)
        } catch {
            fail("Coconut could not copy the skills.")
        }
    }
    if words.flags.contains("--json") {
        printJSON(items)
    } else {
        items.forEach { print(Skills.line($0, folder: folder)) }
        if items.isEmpty { print("This Coconut ships no skill.") }
    }
case "agent":
    let words = finishWords(command, rest, flags: ["--json", "--stdin", "--remove", "--take-over"])
    let takeOver = words.flags.contains("--take-over") ? ["--take-over"] : []
    switch (words.positional.first, words.positional.count) {
    case ("folder"?, 1) where words.flags.isEmpty:
        do {
            let made = try AgentFolder.prepare(status: readSetup(account: false), install: install)
            print(made.made ? "Coconut wrote \(made.file.path). It says who the agent is, and it is yours to change."
                  : "\(made.file.path) is there already. Coconut left it as it is.")
        } catch let failure as TeamFailure {
            fail(failure.lines.joined(separator: "\n"), code: failure.status)
        } catch {
            fail("Coconut could not write the file.")
        }
    case ("status"?, 1) where words.flags.isSubset(of: ["--json"]):
        runner(["status"] + words.flags.sorted())
    case ("key"?, 1) where words.flags == ["--remove"]:
        runner(["key", "--remove"])
    case ("key"?, 1) where words.flags.isSubset(of: ["--stdin", "--take-over"]):
        // A key never comes as an argument. Without --stdin, only a terminal gives it, and it does not show.
        guard words.flags.contains("--stdin") || isatty(STDIN_FILENO) == 1 else {
            fail("coconut agent key: pipe the key with --stdin, or run the command in a terminal.", code: 64)
        }
        runner(["key"] + takeOver)
    case ("use"?, 2) where words.flags.isSubset(of: ["--take-over"]):
        guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
        let environment = commandEnvironment(loginPath: LoginEnvironment.loginPath())
        guard let python = PythonLocator(environment: environment).locate() else { fail(noPython) }
        let launch = Launch.runner(install: install, python: python, environment: environment,
                                   arguments: ["use", words.positional[1]] + takeOver)
        let status = ProcessFiles.wait(launch.executable, Array(launch.arguments.dropFirst()), environment: launch.environment,
                                       directory: launch.directory)
        guard status == 0 else { exit(status == 2 ? 64 : 1) }
        let harness = words.positional[1] == "off" ? nil : words.positional[1]
        exit(RunnerFacts.restart(install: install, harness: harness) { print($0) } ? 0 : 1)
    default:
        fail("This is not a form of coconut agent. Run coconut help agent.", code: 64)
    }
case "github":
    let words = finishWords(command, rest, options: ["--folder"], flags: ["--json"])
    switch (words.positional.first, words.positional.count) {
    case ("status"?, 1):
        let loginPath = LoginEnvironment.loginPath()
        var facts = GitHubFacts.account(loginPath: loginPath, environment: commandEnvironment(loginPath: loginPath))
        // Without --folder and without an agent, the other two lines still print.
        let folder = words.options["--folder"].map { agentFolder($0) }
            ?? readSetup(account: false).agentFolder.map { URL(fileURLWithPath: $0, isDirectory: true) }
        facts.repository = folder.flatMap { GitHubFacts.repository(folder: $0) }
        if words.flags.contains("--json") {
            printJSON(facts)
        } else {
            facts.lines().forEach { print($0) }
        }
    case ("use"?, 2) where words.flags.isEmpty:
        // The file goes only into the folder of the agent of this Mac: --folder can name that folder, and no other.
        let folder = agentFolder(nil, canGive: false)
        if let given = words.options["--folder"],
           agentFolder(given).resolvingSymlinksInPath().path != folder.resolvingSymlinksInPath().path {
            fail("\(agentFolder(given).path) is not the folder of the agent of this Mac (\(folder.path)). Nothing changed.")
        }
        do {
            try GitHubFacts.use(words.positional[1], folder: folder)
        } catch let failure as TeamFailure {
            fail(failure.lines.joined(separator: "\n"), code: failure.status)
        } catch {
            fail("Coconut could not write the repository.")
        }
        print("The repository of the work of the space is \(words.positional[1]). It is in "
              + "\(GitHubFacts.file(folder: folder).path), where the agent reads it.")
    default:
        fail("This is not a form of coconut github. Run coconut help github.", code: 64)
    }
case "update":
    exit(checkForUpdates(wait: flags.contains("--wait"), json: flags.contains("--json")))
case "team":
    team(rest)
case "usage":
    let run: UsageRun
    do {
        run = try UsageRun.parse(rest)
    } catch let failure as TeamFailure {
        fail(failure.lines.joined(separator: "\n"), code: failure.status)
    } catch {
        fail(UsageRun.usage, code: 64)
    }
    let tool = AgentTool(transport: BridgeTransport(install: install, timeout: 60))
    serve { await tool.record(run) }
case "page":
    let run: PageRun
    do {
        run = try PageRun.parse(rest)
    } catch {
        fail(PageRun.usage, code: 64)
    }
    let tool = AgentTool(transport: BridgeTransport(install: install, timeout: 60))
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
case "phones":
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    guard arguments.isEmpty || (arguments.count == 2 && arguments[0] == "remove") else {
        fail("coconut phones: the form is coconut phones, or coconut phones remove <ID>.", code: 64)
    }
    let environment = commandEnvironment(loginPath: nil)
    guard let python = PythonLocator(environment: environment).locate() else { fail(noPython) }
    run(.phones(install: install, python: python, environment: environment,
                arguments: arguments + (flags.contains("--json") ? ["--json"] : [])))
case "confine":
    guard install.isInstalled() else { fail("Coconut is not installed in \(install.root.path).") }
    guard let python = PythonLocator(environment: commandEnvironment(loginPath: nil)).locate() else { fail(noPython) }
    // The run keeps the environment of its starter, not the login environment of the service.
    run(.confine(install: install, python: python,
                 environment: PreviewRequest.stripped(ProcessInfo.processInfo.environment),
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
