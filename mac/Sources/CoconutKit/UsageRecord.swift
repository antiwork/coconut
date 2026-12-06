import CryptoKit
import Foundation

/// `coconut usage record`: the usage of one run that Coconut did not start, for example a helper `mote` that a script
/// of an agent starts. The service keeps it as a turn of the agent (backend/coconut/usage.py, record_outside_run), so
/// the Spend page counts it. It is a bridge: when Coconut starts helpers through its runner, the runner records them,
/// and this command goes.
///
/// `coconut usage read [--days N]` prints the spend of this Mac as JSON (usage.py, usage_summary), for an agent that a
/// harness outside Coconut runs. Such an agent has no coconut_read_usage tool.
public struct UsageRun: Equatable, Sendable {
    public var agent = ""
    /// The days of `coconut usage read`, or nil for `coconut usage record`.
    public var days: Int?
    /// The most days of `coconut usage read`: USAGE_DAYS // 2 of backend/coconut/team_usage.py.
    public static let maxDays = 42
    public var fields: [String: String] = [:]
    public var json = false

    public static let usage = "This is not a form of coconut usage. Run coconut help usage."
    /// Each option and the field of the service that it fills. The numbers are whole token counts or Unix seconds.
    static let options = ["--harness": "harness", "--model": "model", "--provider": "provider", "--run": "run",
                          "--session": "session", "--input": "input_tokens", "--output": "output_tokens",
                          "--cache-read": "cache_read_tokens", "--cache-write": "cache_write_tokens",
                          "--reasoning": "reasoning_tokens", "--started": "started_at", "--ended": "ended_at"]

    /// Read the arguments after `usage`.
    public static func parse(_ arguments: [String]) throws -> UsageRun {
        if arguments.first == "read" {
            let days = arguments.count == 1 ? 7
                : arguments.count == 3 && arguments[1] == "--days" ? Int(arguments[2]) : nil
            guard let days, (1...maxDays).contains(days) else { throw TeamFailure(lines: [usage], status: 64) }
            return UsageRun(days: days)
        }
        guard arguments.first == "record" else { throw TeamFailure(lines: [usage], status: 64) }
        var run = UsageRun(), session: String?, index = 1
        while index < arguments.count {
            let option = arguments[index]
            index += 1
            if option == "--json" && !run.json {
                run.json = true
                continue
            }
            guard index < arguments.count, option == "--agent" || option == "--from-mote-session"
                    || options[option].map({ run.fields[$0] == nil }) == true else {
                throw TeamFailure(lines: [usage], status: 64)
            }
            let value = arguments[index]
            index += 1
            if option == "--agent" { run.agent = value } else if option == "--from-mote-session" { session = value }
            else { run.fields[options[option]!] = value }
        }
        guard !run.agent.isEmpty else { throw TeamFailure(lines: [usage], status: 64) }
        if let session { try run.read(moteSession: session) }
        return run
    }

    /// The model, the tokens and the times of a mote session: its first line names the model, and each line of the
    /// `.usage` file beside it is one model call ({in, out, read, write, secs}), as `mote usage` counts them. A line that
    /// is not whole yet does not count. The run ends at the last call, and starts the model time of all calls before
    /// that, but not before the session file was made: a resume days later counts on its own day. The model is that of
    /// the first line, so give --model for a resume on another model. An option given on the command line stays.
    ///
    /// A script can resume a session, and mote then adds calls to the same files. So the numbers are the counters of
    /// the whole session (`total`): the service counts what they added since the last row of the session. The run is
    /// the session and its number of calls, so the same import twice changes nothing and a resume is a new run. Both
    /// keys start with a short hash of the sessions folder, so two mote homes never share a session.
    mutating func read(moteSession path: String) throws {
        let file = URL(fileURLWithPath: path)
        let calls = file.deletingPathExtension().appendingPathExtension("usage")
        guard let text = try? String(contentsOf: file, encoding: .utf8),
              let head = text.split(separator: "\n").first.flatMap({ try? JSONSerialization.jsonObject(with: Data($0.utf8)) })
                as? [String: Any],
              let lines = try? String(contentsOf: calls, encoding: .utf8),
              let made = (try? file.resourceValues(forKeys: [.creationDateKey]))?.creationDate,
              let last = (try? calls.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
        else {
            throw TeamFailure("This is not a mote session with a .usage file beside it: \(path)")
        }
        let home = SHA256.hash(data: Data(file.deletingLastPathComponent().resolvingSymlinksInPath().path.utf8))
        let session = home.prefix(6).map { String(format: "%02x", $0) }.joined() + "/"
            + file.deletingPathExtension().lastPathComponent
        var sums: [String: Int] = [:], seconds = 0.0
        let entries = lines.split(separator: "\n").compactMap {
            (try? JSONSerialization.jsonObject(with: Data($0.utf8))) as? [String: Any]
        }
        for call in entries {
            seconds += call["secs"] as? Double ?? 0
            for (key, field) in ["in": "input_tokens", "out": "output_tokens", "read": "cache_read_tokens",
                                 "write": "cache_write_tokens"] {
                sums[field, default: 0] += call[key] as? Int ?? 0
            }
        }
        let found = sums.mapValues(String.init).merging([
            "harness": "mote", "model": head["model"] as? String ?? "", "provider": head["provider"] as? String ?? "",
            "run": "\(session):\(entries.count)", "total": "true", "session": session,
            "started_at": String(Int(max(made.timeIntervalSince1970, last.timeIntervalSince1970 - seconds))),
            "ended_at": String(Int(last.timeIntervalSince1970)),
        ]) { first, _ in first }
        fields.merge(found) { given, _ in given }
    }

    /// The body of the request: each number as a number. A value that is not one prints one line.
    func body() throws -> [String: Any] {
        let missing = [("--run", "run"), ("--harness", "harness"), ("--model", "model"), ("--started", "started_at"),
                       ("--ended", "ended_at")].filter { (fields[$0.1] ?? "").isEmpty }.map(\.0)
        guard missing.isEmpty else {
            throw TeamFailure(lines: ["coconut usage record needs " + missing.joined(separator: ", ")
                                      + ", or --from-mote-session. Run coconut help usage."], status: 64)
        }
        var body: [String: Any] = [:]
        for (field, value) in fields {
            if field == "total" {
                body[field] = value == "true"
            } else if field.hasSuffix("_tokens") {
                guard let number = Int(value), number >= 0 else {
                    throw TeamFailure(lines: ["coconut usage: \(TeamTool.shellWord(value)) is not a token count. Give a "
                                              + "whole number, 0 or more."], status: 64)
                }
                body[field] = number
            } else if field.hasSuffix("_at") {
                guard let number = Double(value), number > 0 else {
                    throw TeamFailure(lines: ["coconut usage: \(TeamTool.shellWord(value)) is not a time in Unix seconds."],
                                      status: 64)
                }
                body[field] = number
            } else {
                body[field] = value
            }
        }
        return body
    }
}

extension AgentTool {
    public func record(_ run: UsageRun) async -> TeamOutput {
        do {
            if let days = run.days {
                let answer = try JSONSerialization.jsonObject(with: try await call("GET", "/v1/agents/usage?days=\(days)"))
                let text = try JSONSerialization.data(withJSONObject: answer,
                                                      options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
                return TeamOutput(lines: [String(decoding: text, as: UTF8.self)])
            }
            let body = try run.body()
            // The service finds the agent by name or ID: a team-only Mac has no list of the agents of a person. A
            // service before this change reads the name as an ID, so a refusal falls back to the list, once.
            let path = { "/v1/agents/\(TeamTool(transport: transport).path($0))/usage" }
            let data: Data
            do {
                data = try await call("POST", path(run.agent), body)
            } catch let failure as TeamFailure where failure.lines == ["Agent was not found."] {
                // The answer of an older service for an ID that it does not know. A new service never gives this text.
                let agents = try await list()
                let agent = try find(run.agent, in: agents, verb: "coconut usage record --agent")
                guard agent.id != run.agent else { throw failure }
                data = try await call("POST", path(agent.id), body)
            }
            let answer = (try JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
            if run.json {
                let text = try JSONSerialization.data(withJSONObject: answer, options: [.prettyPrinted, .sortedKeys])
                return TeamOutput(lines: [String(decoding: text, as: UTF8.self)])
            }
            let name = TeamTool.shellWord(run.fields["run"] ?? "")
            let agent = answer["name"] as? String ?? run.agent
            return TeamOutput(lines: [answer["recorded"] as? Bool == true
                ? "Recorded the run \(name) of the agent \(agent)."
                : "The run \(name) is recorded already. Nothing changed."])
        } catch let failure as TeamFailure {
            return TeamOutput(lines: failure.lines, status: failure.status)
        } catch {
            return TeamOutput(lines: ["The Coconut service gave an answer that this tool cannot read. Run coconut update, "
                                      + "then try again."], status: 1)
        }
    }
}
